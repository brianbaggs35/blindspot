"""Getting a Let's Encrypt certificate with acme.sh, proved through a DNS provider's API.

acme.sh is run as a program with an argument list (no shell) and a bare environment that holds only
the chosen provider's keys. What it prints is read line by line to show progress, with the keys
scrubbed. A job is either a check against Let's Encrypt's staging service (nothing is installed, no
rate limit is used), a first certificate, or a renewal. A certificate is installed by writing
`fullchain.pem` and `privkey.pem` to `<data>/certs/acme/`, where the container's certificate
watcher (docker/s6/certsync) picks it up and reloads nginx.
"""

import asyncio
import contextlib
import json
import os
import re
import secrets
import signal
from collections import deque
from collections.abc import Coroutine
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import structlog
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from app.config import Settings
from app.db.base import utc_now
from app.errors import AppError
from app.redact import redact
from app.setup.providers import BY_ID, Provider, missing, secrets_of

log = structlog.get_logger()

Kind = Literal["verify", "issue", "renew"]
Status = Literal["running", "succeeded", "failed"]
StepState = Literal["waiting", "running", "done", "failed"]

# What acme.sh prints, in the order it prints it, and the step each line belongs to. A line that
# matches none is still kept in the log. The patterns are tested on output recorded from acme.sh.
# The names acme.sh's output is installed under, and certsync and nginx read.
FULLCHAIN = "fullchain.pem"
PRIVATE_KEY = "privkey.pem"
_BASE64_LINE = re.compile(r"[A-Za-z0-9+/=]{40,}")
_TIMESTAMP = re.compile(r"^\[[^\]]*\]\s*")
STEPS: tuple[tuple[str, str, re.Pattern[str] | None], ...] = (
    ("keys", "Checking the DNS provider's keys", None),
    (
        "account",
        "Registering with Let's Encrypt",
        re.compile(r"Using CA|Registering account|Registered|Create account key"),
    ),
    (
        "order",
        "Asking for the certificate",
        re.compile(
            r"Single domain=|Getting domain auth token|Creating domain key|Create new order"
        ),
    ),
    (
        "record",
        "Adding the DNS record",
        re.compile(
            r"Adding TXT value|Adding txt value|TXT record has been created|txt record is added"
        ),
    ),
    (
        "wait",
        "Waiting for the DNS record to appear",
        re.compile(
            r"Let's check each DNS record|Sleeping for|Sleep \d+|Checking .* for _acme-challenge"
        ),
    ),
    (
        "verify",
        "Letting Let's Encrypt check the record",
        re.compile(r"Verification finished|Verifying:|Pending|processing"),
    ),
    ("sign", "Signing the certificate", re.compile(r"Cert success|Downloading cert|Got signed")),
    (
        "cleanup",
        "Removing the DNS record",
        re.compile(r"Removing DNS records|Removing txt|Removed"),
    ),
)
INSTALL_STEP = ("install", "Installing the certificate")
LOG_LINES = 300
MAX_JOBS = 20
RENEW_WHEN_DAYS_LEFT = 30


@dataclass
class Step:
    """One line of the progress list."""

    id: str
    label: str
    state: StepState = "waiting"


@dataclass
class Job:
    """One run of the certificate work, as the wizard shows it."""

    id: str
    kind: Kind
    host: str
    provider: str
    scope: Literal["setup", "admin"]
    steps: list[Step]
    status: Status = "running"
    error: str | None = None
    created_at: datetime = field(default_factory=utc_now)
    finished_at: datetime | None = None
    log: deque[str] = field(default_factory=lambda: deque(maxlen=LOG_LINES))

    @property
    def percent(self) -> int:
        """How far along, by steps done (a step that is running counts for half)."""
        if self.status == "succeeded":
            return 100
        score = sum(
            1.0 if s.state == "done" else 0.5 if s.state == "running" else 0 for s in self.steps
        )
        return min(99, int(100 * score / len(self.steps)))

    def start(self, step_id: str) -> None:
        """Move to this step: every step before it is done, and it is running."""
        reached = False
        for step in self.steps:
            if step.id == step_id:
                reached = True
                step.state = "running"
            elif not reached and step.state != "failed":
                step.state = "done"

    def finish(self, error: str | None) -> None:
        """End the job: all steps done, or the running one failed."""
        self.finished_at = utc_now()
        if error is None:
            self.status = "succeeded"
            for step in self.steps:
                step.state = "done"
            return
        self.status, self.error = "failed", error
        for step in self.steps:
            if step.state == "running":
                step.state = "failed"
                break

    def feed(self, line: str, secrets_to_hide: list[str]) -> None:
        """Take one line of acme.sh's output: keep it (scrubbed) and move the steps along."""
        text = _TIMESTAMP.sub("", line.rstrip())
        for value in secrets_to_hide:
            text = text.replace(value, "[redacted]")
        text = redact(text)
        if not text or text.startswith("-----") or _BASE64_LINE.fullmatch(text):
            return  # blank, or a line of a PEM block: certificates are not the progress
        self.log.append(text)
        ids = [step.id for step in self.steps]
        current = next((s.id for s in self.steps if s.state == "running"), None)
        for step_id, _, pattern in STEPS:
            if pattern is not None and step_id in ids and pattern.search(text):
                if current is None or ids.index(step_id) > ids.index(current):
                    self.start(step_id)
                break


class JobBoard:
    """The jobs of this process: at most one runs at a time, and the last few are kept."""

    def __init__(self) -> None:
        self.jobs: dict[str, Job] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    def running(self) -> Job | None:
        """The job that is running, if any."""
        return next((job for job in self.jobs.values() if job.status == "running"), None)

    def add(self, job: Job) -> None:
        """Keep a new job, forgetting the oldest finished ones."""
        self.jobs[job.id] = job
        while len(self.jobs) > MAX_JOBS:
            oldest = next((j for j in self.jobs.values() if j.status != "running"), None)
            if oldest is None:
                break
            del self.jobs[oldest.id]

    def get(self, job_id: str, scope: Literal["setup", "admin"]) -> Job | None:
        """A job by id, only when it belongs to this part of the app."""
        job = self.jobs.get(job_id)
        return job if job is not None and job.scope == scope else None

    def launch(self, coroutine: Coroutine[Any, Any, None]) -> None:
        """Run a job in the background, keeping a reference so it is not collected half way."""
        task = asyncio.ensure_future(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def stop(self) -> None:
        """Cancel whatever is running (when the app stops)."""
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)


@dataclass(frozen=True)
class AcmePaths:
    """The folders under the data directory that the certificate work uses."""

    data: Path

    def home(self, *, staging: bool) -> Path:
        """acme.sh's own folder: its account key and its record of each certificate. Staging
        and production never share one, because they are different accounts."""
        return self.data / "acme" / ("staging" if staging else "production")

    @property
    def certs(self) -> Path:
        """Where the installed certificate and its key are, and what is known about them."""
        return self.data / "certs" / "acme"

    @property
    def incoming(self) -> Path:
        """Where acme.sh writes a new certificate before it is checked and moved into place."""
        return self.certs / "incoming"

    @property
    def fullchain(self) -> Path:
        return self.certs / FULLCHAIN

    @property
    def key(self) -> Path:
        return self.certs / PRIVATE_KEY

    @property
    def record(self) -> Path:
        return self.certs / "current.json"


def acme_paths(settings: Settings) -> AcmePaths:
    """Where acme.sh keeps its state and where the certificate goes."""
    return AcmePaths(settings.data_dir)


def new_job(kind: Kind, host: str, provider: Provider, scope: Literal["setup", "admin"]) -> Job:
    """A job with the steps its kind goes through."""
    steps = [
        Step(step_id, label) for step_id, label, _ in STEPS if step_id != "sign" or kind != "verify"
    ]
    if kind != "verify":
        steps.append(Step(*INSTALL_STEP))
    return Job(secrets.token_urlsafe(12), kind, host, provider.id, scope, steps)


def _failure(job: Job, code: int | None) -> str:
    """A plain sentence for a failed run, with acme.sh's own last words when it said any."""
    if code is None:
        return "Let's Encrypt did not answer in time, so the run was stopped."
    last = next(
        (
            line
            for line in reversed(job.log)
            if "error" in line.casefold() or "fail" in line.casefold()
        ),
        None,
    )
    return f"acme.sh stopped with an error (exit code {code})." + (
        f" It said: {last}" if last else ""
    )


def _public_der(key: Any) -> bytes:
    """A public key in a form that can be compared."""
    return key.public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )


def check_certificate(host: str, fullchain: Path, key: Path) -> x509.Certificate:
    """The certificate in this file, once it is checked to name the host and to match the key.
    Raises ValueError saying which check failed."""
    certificate = x509.load_pem_x509_certificate(fullchain.read_bytes())
    private = serialization.load_pem_private_key(key.read_bytes(), password=None)
    if _public_der(certificate.public_key()) != _public_der(private.public_key()):
        raise ValueError("The key does not belong to the certificate.")
    names = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName)
    if host not in names.value.get_values_for_type(x509.DNSName):
        raise ValueError("The certificate is not for this host name.")
    if certificate.not_valid_after_utc <= datetime.now(UTC):
        raise ValueError("The certificate has already expired.")
    return certificate


class Run:
    """One job's work: the program, its environment and what to do with what it makes."""

    def __init__(self, settings: Settings, job: Job, email: str) -> None:
        self.settings = settings
        self.job = job
        self.email = email
        self.provider = BY_ID[job.provider]
        self.paths = acme_paths(settings)
        self.home = self.paths.home(staging=job.kind == "verify")
        found = secrets_of(self.provider)
        # Longest first, so a value that holds another is hidden whole.
        self.hidden = sorted(
            {value for value in found.values() if len(value) >= 4}, key=len, reverse=True
        )
        self.env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(self.home),
            "LE_WORKING_DIR": str(self.home),
            **found,
        }

    def issue_command(self) -> list[str]:
        """The command line: for a check, Let's Encrypt's staging service, else the real one.
        `--force` because the app decides when a certificate is due, and acme.sh would skip one
        that is not."""
        job = self.job
        server = "letsencrypt_test" if job.kind == "verify" else "letsencrypt"
        common = [
            "--home",
            str(self.home),
            "--server",
            server,
            "--accountemail",
            self.email,
            "--force",
        ]
        if job.kind == "renew":
            return [self.settings.acme_bin, "--renew", "-d", job.host, *common]
        return [
            self.settings.acme_bin,
            "--issue",
            "--dns",
            self.provider.plugin,
            "-d",
            job.host,
            *common,
        ]

    def install_command(self) -> list[str]:
        """Write the new certificate and key to the folder where they are checked."""
        incoming = self.paths.incoming
        return [
            self.settings.acme_bin,
            "--install-cert",
            "-d",
            self.job.host,
            "--home",
            str(self.home),
            "--fullchain-file",
            str(incoming / FULLCHAIN),
            "--key-file",
            str(incoming / PRIVATE_KEY),
        ]

    async def execute(self, argv: list[str]) -> int | None:
        """Run one command to its end, or stop it and its children after the time allowed.
        Returns its exit code, or None when it was stopped."""
        process = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=self.env,
            start_new_session=True,
        )
        try:
            await asyncio.wait_for(self._read(process), self.settings.acme_timeout_seconds)
        except (TimeoutError, asyncio.CancelledError) as stopped:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            await process.wait()
            if isinstance(stopped, asyncio.CancelledError):
                raise
            return None
        return await process.wait()

    async def _read(self, process: asyncio.subprocess.Process) -> None:
        """Take the program's output a line at a time until it ends."""
        if process.stdout is None:  # pragma: no cover  # it is piped when started
            return
        async for raw in process.stdout:
            self.job.feed(raw.decode("utf-8", errors="replace"), self.hidden)

    async def install(self) -> str | None:
        """Have acme.sh copy the new certificate out, check it, and move it into place. Returns
        what went wrong, or None."""
        self.paths.incoming.mkdir(parents=True, exist_ok=True, mode=0o700)
        code = await self.execute(self.install_command())
        if code != 0:
            return _failure(self.job, code)
        incoming = self.paths.incoming
        try:
            certificate = await asyncio.to_thread(
                check_certificate,
                self.job.host,
                incoming / FULLCHAIN,
                incoming / PRIVATE_KEY,
            )
        except (ValueError, OSError, x509.ExtensionNotFound) as problem:
            return f"The certificate was not installed. {problem}"
        # The key goes first, so a watcher that sees the certificate always finds its key.
        os.replace(incoming / PRIVATE_KEY, self.paths.key)
        os.replace(incoming / FULLCHAIN, self.paths.fullchain)
        self.paths.record.write_text(
            json.dumps(
                {
                    "host": self.job.host,
                    "provider": self.provider.id,
                    "email": self.email,
                    "issued_at": utc_now().isoformat(),
                    "expires_at": certificate.not_valid_after_utc.isoformat(),
                }
            )
        )
        return None

    async def go(self) -> str | None:
        """Check the keys, run acme.sh and install what it made. Returns what went wrong."""
        self.job.start("keys")
        if absent := missing(self.provider):
            return f"These are not set in the container's environment: {', '.join(absent)}."
        self.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.job.start("account")
        code = await self.execute(self.issue_command())
        if code != 0:
            return _failure(self.job, code)
        if self.job.kind != "verify":
            self.job.start("install")
            try:
                return await self.install()
            except OSError as problem:
                log.warning("certificate_not_saved", error=str(problem))
                why = problem.strerror or "unknown error"
                return f"The certificate was issued but could not be saved: {why}."
        return None


async def run_job(settings: Settings, job: Job, email: str) -> None:
    """Do a job from start to end. Never raises: whatever goes wrong is on the job."""
    try:
        job.finish(await Run(settings, job, email).go())
    except asyncio.CancelledError:
        job.finish("The app was stopping.")
        raise
    except OSError as problem:
        log.warning("acme_failed", error=str(problem))
        job.finish(f"acme.sh could not be run: {problem.strerror or 'unknown error'}.")


def start_job(
    board: JobBoard,
    settings: Settings,
    *,
    kind: Kind,
    host: str,
    provider_id: str,
    email: str,
    scope: Literal["setup", "admin"],
) -> Job:
    """Begin a job in the background, unless one is running already."""
    if board.running() is not None:
        raise AppError(
            409, "busy", "A certificate job is already running", "Wait for it to finish."
        )
    provider = BY_ID[provider_id]
    job = new_job(kind, host, provider, scope)
    board.add(job)
    board.launch(run_job(settings, job, email))
    return job


@dataclass(frozen=True)
class Installed:
    """What is known about the certificate the app installed."""

    host: str
    provider: str
    email: str
    issued_at: datetime
    expires_at: datetime

    @property
    def days_left(self) -> int:
        return (self.expires_at - utc_now()).days


def installed(settings: Settings) -> Installed | None:
    """The certificate the app installed, or None when it never did."""
    paths = acme_paths(settings)
    try:
        data = json.loads(paths.record.read_text())
        return Installed(
            host=data["host"],
            provider=data["provider"],
            email=data["email"],
            issued_at=datetime.fromisoformat(data["issued_at"]),
            expires_at=datetime.fromisoformat(data["expires_at"]),
        )
    except OSError, ValueError, KeyError, TypeError:
        return None


def renew_if_due(board: JobBoard, settings: Settings) -> Job | None:
    """Renew the installed certificate when it has 30 days or less left. Returns the job, or None
    when nothing was due (or it could not be started)."""
    current = installed(settings)
    if current is None or current.days_left > RENEW_WHEN_DAYS_LEFT or current.provider not in BY_ID:
        return None
    try:
        return start_job(
            board,
            settings,
            kind="renew",
            host=current.host,
            provider_id=current.provider,
            email=current.email,
            scope="admin",
        )
    except AppError:
        return None  # another job is running; the next check tries again


async def renewal_loop(
    board: JobBoard, settings: Settings, every_seconds: float = 12 * 3600
) -> None:
    """Check twice a day whether the certificate is due. Ends only when cancelled."""
    while True:
        await asyncio.sleep(every_seconds)
        try:
            renew_if_due(board, settings)
        except Exception:  # the loop must outlive one bad check
            log.exception("renewal_check_failed")
