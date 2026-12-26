"""The setup wizard's help with HTTPS, and the certificate page's API.

Before the first administrator exists, three routes answer to the setup code (the one printed in
the log) and to nothing else: check the code and list the DNS providers, start a check of one
provider's keys against Let's Encrypt's staging service, and follow it. From the moment the first
administrator is made they answer 404 for good. After that the same work (a first certificate, a
renewal) is done by administrators through `/api/certificates`.
"""

import shutil
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.auth import audit
from app.auth.deps import PUBLIC, Admin
from app.auth.ratelimit import FailureLimiter
from app.auth.schemas import Email
from app.auth.service import count_users
from app.auth.setup_code import SetupGate
from app.config import Settings, get_settings
from app.db.session import SessionDep
from app.errors import AppError, problem
from app.setup.acme import FULLCHAIN, PRIVATE_KEY, Job, JobBoard, installed, start_job
from app.setup.providers import BY_ID, PROVIDERS, missing, present, valid_host
from app.setup.renewal import (
    MAX_DAYS_BEFORE,
    MIN_DAYS_BEFORE,
    Renewal,
    due_at,
    read_renewal,
    save_renewal,
    start_renewal,
)

setup_router = APIRouter(prefix="/api/setup", tags=["setup"])
router = APIRouter(prefix="/api/certificates", tags=["certificates"])


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VariableOut(BaseModel):
    name: str
    label: str
    required: bool
    set: bool


class ProviderOut(BaseModel):
    id: str
    label: str
    where: str
    variables: list[VariableOut]
    ready: bool


class OptionsOut(BaseModel):
    """What the HTTPS step of the wizard needs."""

    providers: list[ProviderOut]
    host: str
    https_port: int
    available: bool


class StepOut(BaseModel):
    id: str
    label: str
    state: str


class JobOut(BaseModel):
    """A certificate job as the progress bar shows it."""

    id: str
    kind: str
    host: str
    provider: str
    status: str
    percent: int
    steps: list[StepOut]
    log: list[str]
    error: str | None


class InstalledOut(BaseModel):
    host: str
    provider: str
    email: str
    issued_at: str
    expires_at: str
    days_left: int


class RenewalOut(BaseModel):
    """Whether the certificate renews by itself, how early, and when that is next."""

    automatic: bool
    days_before: int
    next_at: str | None
    min_days: int
    max_days: int


class CertificatesOut(OptionsOut):
    installed: InstalledOut | None
    renewal: RenewalOut
    # Your own certificate is in the certs folder, so it is served whatever is made here.
    own_certificate: bool
    # The certificate job started last, so a page opened again can carry on following it.
    job: JobOut | None


class CodeIn(Strict):
    setup_code: Annotated[str, Field(min_length=1, max_length=64)]


class VerifyIn(CodeIn):
    host: Annotated[str, Field(min_length=3, max_length=253)]
    provider: Annotated[str, Field(min_length=1, max_length=32)]
    email: Email


class StatusIn(CodeIn):
    job_id: Annotated[str, Field(min_length=1, max_length=64)]


class IssueIn(Strict):
    host: Annotated[str, Field(min_length=3, max_length=253)]
    provider: Annotated[str, Field(min_length=1, max_length=32)]
    email: Email | None = None


class RenewalIn(Strict):
    automatic: bool
    days_before: Annotated[int, Field(ge=MIN_DAYS_BEFORE, le=MAX_DAYS_BEFORE)]


def _board(request: Request) -> JobBoard:
    return cast("JobBoard", request.app.state.acme_jobs)


def options(settings: Settings) -> OptionsOut:
    """The providers (with which of their variables are set), the host name browsers use and
    whether acme.sh is here to be run."""
    names = [name.strip() for name in settings.hostnames.split(",") if name.strip()]
    suggested = next((name.casefold() for name in names if valid_host(name.casefold())), "")
    return OptionsOut(
        providers=[
            ProviderOut(
                id=provider.id,
                label=provider.label,
                where=provider.where,
                variables=[
                    VariableOut(
                        name=variable.name,
                        label=variable.label,
                        required=variable.required,
                        set=present(provider)[variable.name],
                    )
                    for variable in provider.variables
                ],
                ready=not missing(provider),
            )
            for provider in PROVIDERS
        ],
        host=suggested,
        https_port=settings.public_https_port,
        available=shutil.which(settings.acme_bin) is not None,
    )


def job_out(job: Job) -> JobOut:
    """A job for the browser."""
    return JobOut(
        id=job.id,
        kind=job.kind,
        host=job.host,
        provider=job.provider,
        status=job.status,
        percent=job.percent,
        steps=[StepOut(id=step.id, label=step.label, state=step.state) for step in job.steps],
        log=list(job.log),
        error=job.error,
    )


def _check_target(settings: Settings, host: str, provider: str) -> str:
    """The host name in the form a certificate uses, once it, the provider and acme.sh are all
    known to be usable."""
    name = host.strip().casefold()
    if not valid_host(name):
        raise AppError(
            422,
            "host_invalid",
            "Use the full host name, like blindspot.example.com",
            "A certificate can only be made for a name, not an address or a wildcard.",
        )
    if provider not in BY_ID:
        raise AppError(422, "provider_unknown", "Choose one of the listed DNS providers")
    if shutil.which(settings.acme_bin) is None:
        raise AppError(
            409,
            "acme_missing",
            "The certificate tool is not part of this installation",
            "It is in the container image; a development run has to supply one.",
        )
    return name


async def _refuse(request: Request, session: SessionDep, code: str) -> JSONResponse | None:
    """Why a wizard call cannot go ahead (setup is done, too many wrong codes, a wrong code), or
    None when it can."""
    if await count_users(session) > 0:
        return problem(request, 404, "setup_closed", "Setup has already been done")
    limiter = cast("FailureLimiter", request.app.state.limiter)
    address = audit.client_address(request) or "unknown"
    if wait := limiter.blocked_for(address):
        response = problem(
            request, 429, "too_many_attempts", "Too many attempts. Try again in a few minutes."
        )
        response.headers["Retry-After"] = str(int(wait) + 1)
        return response
    gate = cast("SetupGate", request.app.state.setup_gate)
    gate.open()
    if not gate.accepts(code):
        limiter.record_failure(address)
        audit.record(session, request, "auth.setup", actor="setup", outcome="failure")
        return problem(request, 403, "setup_code_invalid", "That setup code is not right")
    return None


@setup_router.post("/check", dependencies=[Depends(PUBLIC)], response_model=OptionsOut)
async def check(body: CodeIn, request: Request, session: SessionDep) -> OptionsOut | JSONResponse:
    """Whether the setup code is right, and what the HTTPS step can offer."""
    if refusal := await _refuse(request, session, body.setup_code):
        return refusal
    return options(get_settings())


@setup_router.post(
    "/tls/verify", status_code=202, dependencies=[Depends(PUBLIC)], response_model=JobOut
)
async def verify(body: VerifyIn, request: Request, session: SessionDep) -> JobOut | JSONResponse:
    """Try the provider's keys against Let's Encrypt's staging service: a real run that adds and
    removes the DNS record but installs nothing and uses none of the real limits."""
    if refusal := await _refuse(request, session, body.setup_code):
        return refusal
    settings = get_settings()
    host = _check_target(settings, body.host, body.provider)
    job = start_job(
        _board(request),
        settings,
        kind="verify",
        host=host,
        provider_id=body.provider,
        email=body.email,
        scope="setup",
    )
    return job_out(job)


@setup_router.post("/tls/status", dependencies=[Depends(PUBLIC)], response_model=JobOut)
async def verify_progress(
    body: StatusIn, request: Request, session: SessionDep
) -> JobOut | JSONResponse:
    """How the check is going."""
    if refusal := await _refuse(request, session, body.setup_code):
        return refusal
    job = _board(request).get(body.job_id, "setup")
    if job is None:
        raise AppError(404, "job_unknown", "That check is not known")
    return job_out(job)


def _installed_out(settings: Settings) -> InstalledOut | None:
    found = installed(settings)
    if found is None:
        return None
    return InstalledOut(
        host=found.host,
        provider=found.provider,
        email=found.email,
        issued_at=found.issued_at.isoformat(),
        expires_at=found.expires_at.isoformat(),
        days_left=found.days_left,
    )


def _renewal_out(settings: Settings, renewal: Renewal) -> RenewalOut:
    current = installed(settings)
    next_at = due_at(current, renewal) if current and renewal.automatic else None
    return RenewalOut(
        automatic=renewal.automatic,
        days_before=renewal.days_before,
        next_at=next_at.isoformat() if next_at else None,
        min_days=MIN_DAYS_BEFORE,
        max_days=MAX_DAYS_BEFORE,
    )


def _has_own_certificate(settings: Settings) -> bool:
    folder = settings.own_certs_dir
    return (folder / FULLCHAIN).is_file() and (folder / PRIVATE_KEY).is_file()


@router.get("")
async def certificates(request: Request, _: Admin, session: SessionDep) -> CertificatesOut:
    """The certificate the app installed, if any, how it is renewed and what a new one can use."""
    settings = get_settings()
    latest = _board(request).latest("admin")
    return CertificatesOut(
        **options(settings).model_dump(),
        installed=_installed_out(settings),
        renewal=_renewal_out(settings, await read_renewal(session)),
        own_certificate=_has_own_certificate(settings),
        job=job_out(latest) if latest else None,
    )


@router.put("/renewal")
async def change_renewal(
    body: RenewalIn, request: Request, who: Admin, session: SessionDep
) -> RenewalOut:
    """Switch renewing by itself on or off, and say how many days before the end it happens."""
    renewal = Renewal(body.automatic, body.days_before)
    await save_renewal(session, renewal)
    audit.record(
        session,
        request,
        "certificate.renewal",
        actor=who.user,
        detail={"automatic": renewal.automatic, "days_before": renewal.days_before},
    )
    return _renewal_out(get_settings(), renewal)


@router.post("/renew", status_code=202)
async def renew(request: Request, who: Admin, session: SessionDep) -> JobOut:
    """Renew the installed certificate now, however long it still lasts."""
    settings = get_settings()
    current = installed(settings)
    if current is None:
        raise AppError(
            409,
            "nothing_installed",
            "There is no certificate to renew",
            "Issue one first.",
        )
    _check_target(settings, current.host, current.provider)
    job = start_renewal(_board(request), settings, current)
    audit.record(
        session,
        request,
        "certificate.renew",
        actor=who.user,
        target=("certificate", current.host),
        detail={"host": current.host, "provider": current.provider},
    )
    return job_out(job)


@router.post("/issue", status_code=202)
async def issue(body: IssueIn, request: Request, who: Admin, session: SessionDep) -> JobOut:
    """Get a Let's Encrypt certificate for this host name and install it. The email defaults to
    the administrator's own."""
    settings = get_settings()
    host = _check_target(settings, body.host, body.provider)
    email = body.email or who.user.email
    if not email:
        raise AppError(
            422,
            "email_needed",
            "Let's Encrypt needs an email address",
            "Add yours to your account.",
        )
    job = start_job(
        _board(request),
        settings,
        kind="issue",
        host=host,
        provider_id=body.provider,
        email=email,
        scope="admin",
    )
    audit.record(
        session,
        request,
        "certificate.issue",
        actor=who.user,
        target=("certificate", host),
        detail={"host": host, "provider": body.provider},
    )
    return job_out(job)


@router.get("/jobs/{job_id}")
async def job(job_id: str, request: Request, _: Admin) -> JobOut:
    """How an issue or renewal is going."""
    found = _board(request).get(job_id, "admin")
    if found is None:
        raise AppError(404, "job_unknown", "That job is not known")
    return job_out(found)
