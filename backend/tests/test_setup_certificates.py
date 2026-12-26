"""The wizard's HTTPS step and the certificate API, run against a stand-in for acme.sh
(tests/fakes/acme.sh) that prints what the real one prints and installs a self-signed
certificate."""

import asyncio
import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient
from httpx2 import Response
from tests.conftest import (
    GOOD_PASSWORD,
    SAME_SITE,
    accept_terms,
    add_account,
    another_browser,
    app_of,
    setup_code,
)

from app.config import Settings, get_settings
from app.db.migrate import upgrade
from app.db.models import AppSetting
from app.db.session import Database
from app.setup import acme, renewal
from app.setup.acme import (
    Installed,
    JobBoard,
    Run,
    acme_paths,
    check_certificate,
    installed,
    new_job,
    start_job,
)
from app.setup.providers import BY_ID, PROVIDERS, missing, present, secrets_of, valid_host
from app.setup.renewal import (
    RENEWAL_KEY,
    Renewal,
    due_at,
    read_renewal,
    renew_if_due,
    renewal_loop,
    save_renewal,
)

FAKE = Path(__file__).parent / "fakes" / "acme.sh"
GOOD_KEY = "okay-secret-key"
HOST = "blindspot.example.com"


@pytest.fixture
def acme_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """The app pointed at the stand-in, a data folder of its own and IONOS keys."""
    monkeypatch.setenv("BLINDSPOT_ACME_BIN", str(FAKE))
    monkeypatch.setenv("BLINDSPOT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("IONOS_PREFIX", "prefix-value")
    monkeypatch.setenv("IONOS_SECRET", GOOD_KEY)
    get_settings.cache_clear()
    return tmp_path


@pytest.fixture
def migrated(database_url: str) -> str:
    upgrade(database_url)
    return database_url


def settings_for(**changes: object) -> Settings:
    return get_settings().model_copy(update=changes)


def finished(
    client: TestClient, url: str, headers: dict[str, str] | None = None
) -> dict[str, object]:
    """Poll a job until it ends. A `setup:<code>:<id>` url is asked the way the wizard asks."""
    deadline = time.monotonic() + 30
    while True:
        if url.startswith("setup:"):
            _, code, job_id = url.split(":")
            body = client.post(
                "/api/setup/tls/status", json={"setup_code": code, "job_id": job_id}
            ).json()
        else:
            body = client.get(url, headers=headers).json()
        if body["status"] != "running" or time.monotonic() > deadline:
            return body  # type: ignore[no-any-return]
        time.sleep(0.05)


def verify_body(code: str, **changes: str) -> dict[str, str]:
    return {
        "setup_code": code,
        "host": HOST,
        "provider": "ionos",
        "email": "me@example.com",
    } | changes


# ---- the providers ----


@pytest.mark.parametrize(
    ("host", "valid"),
    [
        ("blindspot.example.com", True),
        ("a.b", True),
        ("localhost", False),
        ("*.example.com", False),
        ("192.168.0.1", False),
        ("Example.com", False),
        ("-bad.example.com", False),
        ("bad-.example.com", False),
        ("exa mple.com", False),
        ("a." + "b" * 64 + ".com", False),
        ("a" * 250 + ".com", False),
        ("example..com", False),
    ],
)
def test_which_names_a_certificate_can_be_made_for(host: str, valid: bool) -> None:
    assert valid_host(host) is valid


def test_providers_are_unique_and_name_their_plugin_and_keys() -> None:
    assert len({provider.id for provider in PROVIDERS}) == len(PROVIDERS)
    assert BY_ID["ionos"].plugin == "dns_ionos"
    for provider in PROVIDERS:
        assert provider.plugin.startswith("dns_")
        assert any(variable.required for variable in provider.variables)


def test_the_keys_are_read_from_the_environment_and_never_shown() -> None:
    ionos = BY_ID["ionos"]
    environment = {"IONOS_PREFIX": " ", "IONOS_SECRET": "s3cret-value", "OTHER": "x"}
    assert present(ionos, environment) == {"IONOS_PREFIX": False, "IONOS_SECRET": True}
    assert missing(ionos, environment) == ["IONOS_PREFIX"]
    assert secrets_of(ionos, environment) == {"IONOS_SECRET": "s3cret-value"}
    assert missing(BY_ID["cloudflare"], {"CF_Token": "t"}) == []


# ---- the setup wizard's routes ----


def test_the_wizard_checks_the_code_and_lists_the_providers(
    api: TestClient, acme_env: Path
) -> None:
    wrong = api.post("/api/setup/check", json={"setup_code": "BLND-NOPE"})
    assert (wrong.status_code, wrong.json()["code"]) == (403, "setup_code_invalid")

    right = api.post("/api/setup/check", json={"setup_code": setup_code(api)})
    assert right.status_code == 200, right.text
    body = right.json()
    assert body["available"] is True
    assert body["https_port"] == 443
    ionos = next(one for one in body["providers"] if one["id"] == "ionos")
    assert ionos["ready"] is True
    assert {variable["name"]: variable["set"] for variable in ionos["variables"]} == {
        "IONOS_PREFIX": True,
        "IONOS_SECRET": True,
    }
    assert "prefix-value" not in right.text
    assert GOOD_KEY not in right.text
    assert next(one for one in body["providers"] if one["id"] == "cloudflare")["ready"] is False


def test_the_wizard_suggests_the_first_host_name_and_says_when_acme_is_missing(
    api: TestClient, acme_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BLINDSPOT_HOSTNAMES", "localhost, Blindspot.Example.com ,10.0.0.5")
    monkeypatch.setenv("BLINDSPOT_ACME_BIN", "no-such-acme")
    monkeypatch.setenv("BLINDSPOT_PUBLIC_HTTPS_PORT", "8443")
    get_settings.cache_clear()
    body = api.post("/api/setup/check", json={"setup_code": setup_code(api)}).json()
    assert body["host"] == "blindspot.example.com"
    assert body["https_port"] == 8443
    assert body["available"] is False


def test_wrong_codes_are_counted_and_then_refused(
    api: TestClient, acme_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BLINDSPOT_THROTTLE_FAILURES", "3")
    get_settings.cache_clear()
    api.app.state.limiter.limit = 3  # type: ignore[attr-defined]
    for _ in range(3):
        api.post("/api/setup/check", json={"setup_code": "BLND-NOPE"})
    refused = api.post("/api/setup/check", json={"setup_code": setup_code(api)})
    assert refused.status_code == 429
    assert "Retry-After" in refused.headers


def test_the_wizard_is_gone_once_the_first_administrator_exists(
    api: TestClient, acme_env: Path
) -> None:
    code = setup_code(api)
    done = api.post(
        "/api/auth/setup",
        json={"setup_code": code, "username": "admin", "password": GOOD_PASSWORD},
    )
    assert done.status_code == 200
    again = another_browser_without_login(api)
    for answer in (
        again.post("/api/setup/check", json={"setup_code": code}),
        again.post("/api/setup/tls/verify", json=verify_body(code)),
        again.post("/api/setup/tls/status", json={"setup_code": code, "job_id": "anything"}),
    ):
        assert answer.status_code == 404, answer.text
        assert answer.json()["code"] == "setup_closed"


def another_browser_without_login(client: TestClient) -> TestClient:
    return TestClient(
        app_of(client),
        base_url="https://testserver",
        raise_server_exceptions=False,
        headers=SAME_SITE,
    )


def test_a_check_of_the_keys_runs_shows_its_steps_and_installs_nothing(
    api: TestClient, acme_env: Path
) -> None:
    code = setup_code(api)
    started = api.post("/api/setup/tls/verify", json=verify_body(code))
    assert started.status_code == 202, started.text
    job = started.json()
    assert job["kind"] == "verify"
    assert [step["id"] for step in job["steps"]][:2] == ["keys", "account"]
    assert "install" not in [step["id"] for step in job["steps"]]

    done = finished(api, f"setup:{code}:{job['id']}")
    assert done["status"] == "succeeded", done
    assert done["percent"] == 100
    assert all(step["state"] == "done" for step in done["steps"])  # type: ignore[attr-defined]
    log = "\n".join(done["log"])  # type: ignore[arg-type]
    assert "Adding TXT value" in log
    assert GOOD_KEY not in log
    assert "[redacted]" in log
    assert "BEGIN CERTIFICATE" not in log
    assert not acme_paths(get_settings()).fullchain.exists()
    assert not acme_paths(get_settings()).record.exists()


def test_a_failed_check_says_what_acme_said(
    api: TestClient, acme_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("IONOS_SECRET", "fail-secret-key")
    code = setup_code(api)
    job = api.post("/api/setup/tls/verify", json=verify_body(code)).json()
    done = finished(api, f"setup:{code}:{job['id']}")
    assert done["status"] == "failed"
    assert "Error add txt" in str(done["error"])
    assert "fail-secret-key" not in json.dumps(done)
    assert any(step["state"] == "failed" for step in done["steps"])  # type: ignore[attr-defined]


def test_a_check_without_the_keys_says_which_are_missing(
    api: TestClient, acme_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("IONOS_PREFIX")
    code = setup_code(api)
    job = api.post("/api/setup/tls/verify", json=verify_body(code)).json()
    done = finished(api, f"setup:{code}:{job['id']}")
    assert done["status"] == "failed"
    assert "IONOS_PREFIX" in str(done["error"])


@pytest.mark.parametrize(
    ("changes", "status", "code"),
    [
        ({"host": "localhost"}, 422, "host_invalid"),
        ({"host": "*.example.com"}, 422, "host_invalid"),
        ({"provider": "nobody"}, 422, "provider_unknown"),
        ({"email": "not-an-address"}, 422, "validation_failed"),
    ],
)
def test_a_check_of_a_wrong_target_is_refused(
    api: TestClient, acme_env: Path, changes: dict[str, str], status: int, code: str
) -> None:
    answer = api.post("/api/setup/tls/verify", json=verify_body(setup_code(api), **changes))
    assert answer.status_code == status, answer.text
    assert answer.json()["code"] == code


def test_a_check_is_refused_when_acme_is_not_installed(
    api: TestClient, acme_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BLINDSPOT_ACME_BIN", "no-such-acme")
    get_settings.cache_clear()
    answer = api.post("/api/setup/tls/verify", json=verify_body(setup_code(api)))
    assert (answer.status_code, answer.json()["code"]) == (409, "acme_missing")


def test_only_one_job_runs_at_a_time_and_a_check_needs_the_code_to_be_followed(
    api: TestClient, acme_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("IONOS_SECRET", "slow-secret-key")
    code = setup_code(api)
    job = api.post("/api/setup/tls/verify", json=verify_body(code)).json()
    busy = api.post("/api/setup/tls/verify", json=verify_body(code))
    assert (busy.status_code, busy.json()["code"]) == (409, "busy")

    def status(given: str, job_id: str = job["id"]) -> Response:
        return api.post("/api/setup/tls/status", json={"setup_code": given, "job_id": job_id})

    assert status("BLND-WRONG").status_code == 403
    assert status(code, "unknown").status_code == 404
    assert status(code).json()["status"] == "running"


# ---- the certificate API after setup ----


@pytest.fixture
def admin_with_email(api: TestClient) -> TestClient:
    answer = api.post(
        "/api/auth/setup",
        json={
            "setup_code": setup_code(api),
            "username": "admin",
            "password": GOOD_PASSWORD,
            "email": "Admin@Example.com",
        },
    )
    assert answer.status_code == 200, answer.text
    assert answer.json()["email"] == "admin@example.com"
    accept_terms(api)
    return api


def test_an_administrator_gets_a_certificate_installed(
    admin_with_email: TestClient, acme_env: Path
) -> None:
    client = admin_with_email
    before = client.get("/api/certificates").json()
    assert before["installed"] is None

    started = client.post("/api/certificates/issue", json={"host": HOST, "provider": "ionos"})
    assert started.status_code == 202, started.text
    job = started.json()
    assert job["kind"] == "issue"
    assert job["steps"][-1]["id"] == "install"

    done = finished(client, f"/api/certificates/jobs/{job['id']}")
    assert done["status"] == "succeeded", done
    paths = acme_paths(get_settings())
    assert paths.fullchain.is_file()
    assert paths.key.is_file()
    assert not (paths.incoming / "fullchain.pem").exists()

    after = client.get("/api/certificates").json()["installed"]
    assert after["host"] == HOST
    assert after["provider"] == "ionos"
    assert after["email"] == "admin@example.com"
    assert 85 <= after["days_left"] <= 90

    events = client.get("/api/audit").json()
    assert "certificate.issue" in json.dumps(events)


def test_a_viewer_cannot_get_or_follow_certificates(
    admin_with_email: TestClient, acme_env: Path
) -> None:
    add_account(admin_with_email, "vera", "viewer")
    viewer = another_browser(admin_with_email, "vera")
    accept_terms(viewer)
    assert viewer.get("/api/certificates").status_code == 403
    assert (
        viewer.post("/api/certificates/issue", json={"host": HOST, "provider": "ionos"}).status_code
        == 403
    )
    assert viewer.get("/api/certificates/jobs/x").status_code == 403
    assert viewer.post("/api/certificates/renew").status_code == 403
    change = {"automatic": False, "days_before": 30}
    assert viewer.put("/api/certificates/renewal", json=change).status_code == 403


def test_issuing_needs_an_email_from_somewhere(api: TestClient, acme_env: Path) -> None:
    answer = api.post(
        "/api/auth/setup",
        json={"setup_code": setup_code(api), "username": "admin", "password": GOOD_PASSWORD},
    )
    assert answer.json()["email"] is None
    accept_terms(api)
    refused = api.post("/api/certificates/issue", json={"host": HOST, "provider": "ionos"})
    assert (refused.status_code, refused.json()["code"]) == (422, "email_needed")
    given = api.post(
        "/api/certificates/issue",
        json={"host": HOST, "provider": "ionos", "email": "ops@example.com"},
    )
    assert given.status_code == 202


def test_a_certificate_for_another_name_is_not_installed(
    admin_with_email: TestClient, acme_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("IONOS_SECRET", "otherhost-secret")
    job = admin_with_email.post(
        "/api/certificates/issue", json={"host": HOST, "provider": "ionos"}
    ).json()
    done = finished(admin_with_email, f"/api/certificates/jobs/{job['id']}")
    assert done["status"] == "failed"
    assert "not for this host name" in str(done["error"])
    assert not acme_paths(get_settings()).fullchain.exists()


def test_unknown_jobs_and_jobs_of_the_other_scope_are_not_found(
    admin_with_email: TestClient, acme_env: Path
) -> None:
    assert admin_with_email.get("/api/certificates/jobs/nothing").status_code == 404
    board: JobBoard = app_of(admin_with_email).state.acme_jobs
    job = new_job("verify", HOST, BY_ID["ionos"], "setup")
    board.add(job)
    assert admin_with_email.get(f"/api/certificates/jobs/{job.id}").status_code == 404


def issue_and_wait(client: TestClient) -> None:
    job = client.post("/api/certificates/issue", json={"host": HOST, "provider": "ionos"}).json()
    done = finished(client, f"/api/certificates/jobs/{job['id']}")
    assert done["status"] == "succeeded", done


def test_the_page_says_how_the_certificate_is_renewed_and_follows_the_last_job(
    admin_with_email: TestClient, acme_env: Path
) -> None:
    client = admin_with_email
    before = client.get("/api/certificates").json()
    assert before["renewal"] == {
        "automatic": True,
        "days_before": 30,
        "next_at": None,
        "min_days": 1,
        "max_days": 60,
    }
    assert before["job"] is None
    assert before["own_certificate"] is False

    issue_and_wait(client)
    after = client.get("/api/certificates").json()
    assert after["job"]["kind"] == "issue"
    ends = datetime.fromisoformat(after["installed"]["expires_at"])
    assert datetime.fromisoformat(after["renewal"]["next_at"]) == ends - timedelta(days=30)


def test_your_own_certificate_is_pointed_out(
    admin_with_email: TestClient, acme_env: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    own = tmp_path / "own"
    own.mkdir()
    monkeypatch.setenv("BLINDSPOT_OWN_CERTS_DIR", str(own))
    get_settings.cache_clear()
    (own / "fullchain.pem").write_text("chain")
    assert admin_with_email.get("/api/certificates").json()["own_certificate"] is False
    (own / "privkey.pem").write_text("key")
    assert admin_with_email.get("/api/certificates").json()["own_certificate"] is True


def test_an_administrator_changes_the_renewal(admin_with_email: TestClient, acme_env: Path) -> None:
    client = admin_with_email
    changed = client.put("/api/certificates/renewal", json={"automatic": False, "days_before": 14})
    assert changed.status_code == 200, changed.text
    assert changed.json()["next_at"] is None
    kept = client.get("/api/certificates").json()["renewal"]
    assert (kept["automatic"], kept["days_before"]) == (False, 14)
    assert "certificate.renewal" in json.dumps(client.get("/api/audit").json())


@pytest.mark.parametrize("days", [0, 61, "soon"])
def test_a_renewal_out_of_range_is_refused(
    admin_with_email: TestClient, acme_env: Path, days: object
) -> None:
    answer = admin_with_email.put(
        "/api/certificates/renewal", json={"automatic": True, "days_before": days}
    )
    assert answer.status_code == 422


def test_an_administrator_renews_the_installed_certificate(
    admin_with_email: TestClient, acme_env: Path
) -> None:
    client = admin_with_email
    nothing = client.post("/api/certificates/renew")
    assert (nothing.status_code, nothing.json()["code"]) == (409, "nothing_installed")

    issue_and_wait(client)
    started = client.post("/api/certificates/renew")
    assert started.status_code == 202, started.text
    assert started.json()["kind"] == "renew"
    done = finished(client, f"/api/certificates/jobs/{started.json()['id']}")
    assert done["status"] == "succeeded", done
    assert "certificate.renew" in json.dumps(client.get("/api/audit").json())


# ---- jobs, steps and the board ----


def test_a_job_moves_along_its_steps_as_acme_speaks_and_hides_what_it_must() -> None:
    job = new_job("issue", HOST, BY_ID["ionos"], "admin")
    assert job.percent == 0
    job.start("keys")
    for line in (
        "[Sat Nov 29 16:00:00 UTC 2026] Using CA: https://acme-v02.api.letsencrypt.org/directory",
        "Single domain='blindspot.example.com'",
        "The api key is hunter2-key",
        "Adding TXT value: abc for domain: _acme-challenge.blindspot.example.com",
        "-----BEGIN CERTIFICATE-----",
        "MIIDazCCAlOgAwIBAgIUQ0lXeXprcGZ0dG9qQkpGSFhNYjZSTkVQVnhzPQ==",
        "",
        "Checking blindspot.example.com for _acme-challenge.blindspot.example.com",
        "Single domain='again'",
    ):
        job.feed(line, ["hunter2-key"])
    states = {step.id: step.state for step in job.steps}
    assert states["keys"] == states["account"] == states["order"] == states["record"] == "done"
    assert states["wait"] == "running"
    assert states["install"] == "waiting"
    assert 0 < job.percent < 100
    log = "\n".join(job.log)
    assert "hunter2-key" not in log
    assert "[redacted]" in log
    assert "MIID" not in log
    assert "BEGIN" not in log
    assert job.log[0].startswith("Using CA")


def test_a_failed_job_marks_its_running_step_and_a_finished_one_everything() -> None:
    job = new_job("verify", HOST, BY_ID["ionos"], "setup")
    job.start("record")
    job.finish("boom")
    assert (job.status, job.error) == ("failed", "boom")
    assert next(step for step in job.steps if step.id == "record").state == "failed"
    assert job.percent < 100
    ok = new_job("verify", HOST, BY_ID["ionos"], "setup")
    ok.finish(None)
    assert ok.percent == 100
    assert {step.state for step in ok.steps} == {"done"}


def test_the_board_keeps_the_last_jobs_and_never_drops_a_running_one() -> None:
    board = JobBoard()
    running = new_job("verify", HOST, BY_ID["ionos"], "setup")
    board.add(running)
    for _ in range(acme.MAX_JOBS + 5):
        done = new_job("verify", HOST, BY_ID["ionos"], "setup")
        done.finish(None)
        board.add(done)
    assert len(board.jobs) == acme.MAX_JOBS
    assert board.running() is running
    assert board.get(running.id, "setup") is running
    assert board.get(running.id, "admin") is None
    only_running = JobBoard()
    for _ in range(acme.MAX_JOBS + 1):
        only_running.add(new_job("verify", HOST, BY_ID["ionos"], "setup"))
    assert len(only_running.jobs) == acme.MAX_JOBS + 1


# ---- running acme.sh ----


async def test_a_run_that_takes_too_long_is_stopped(
    acme_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("IONOS_SECRET", "slow-secret-key")
    job = new_job("verify", HOST, BY_ID["ionos"], "setup")
    await acme.run_job(settings_for(acme_timeout_seconds=1), job, "me@example.com")
    assert job.status == "failed"
    assert "did not answer in time" in str(job.error)


async def test_a_run_that_is_cancelled_ends_the_job_and_its_process(
    acme_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("IONOS_SECRET", "slow-secret-key")
    job = new_job("verify", HOST, BY_ID["ionos"], "setup")
    task = asyncio.ensure_future(acme.run_job(get_settings(), job, "me@example.com"))
    await asyncio.sleep(0.5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert job.status == "failed"
    assert "stopping" in str(job.error)


async def test_a_program_that_cannot_be_started_fails_the_job(
    acme_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def refuse(*_: object, **__: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", refuse)
    job = new_job("verify", HOST, BY_ID["ionos"], "setup")
    await acme.run_job(get_settings(), job, "me@example.com")
    assert job.status == "failed"
    assert "Permission denied" in str(job.error)


def test_acme_gets_its_own_folder_and_only_the_providers_keys(
    acme_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BLINDSPOT_SECRET_KEY", "must-not-reach-acme-0123456789abcdef")
    monkeypatch.setenv("CF_Token", "cloudflare-token")
    job = new_job("issue", HOST, BY_ID["ionos"], "admin")
    run = Run(get_settings(), job, "me@example.com")
    assert set(run.env) == {"PATH", "HOME", "LE_WORKING_DIR", "IONOS_PREFIX", "IONOS_SECRET"}
    assert run.home == acme_env / "acme" / "production"
    command = run.issue_command()
    assert command[1:4] == ["--issue", "--dns", "dns_ionos"]
    assert "letsencrypt" in command
    assert "letsencrypt_test" not in command
    assert "--force" in command
    check = Run(get_settings(), new_job("verify", HOST, BY_ID["ionos"], "setup"), "me@example.com")
    assert check.home == acme_env / "acme" / "staging"
    assert "letsencrypt_test" in check.issue_command()
    renewal = Run(get_settings(), new_job("renew", HOST, BY_ID["ionos"], "admin"), "me@example.com")
    assert renewal.issue_command()[1] == "--renew"
    assert "--dns" not in renewal.issue_command()


def make_certificate(
    directory: Path, name: str, *, days: int = 60, other_key: bool = False
) -> tuple[Path, Path]:
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=90))
        .not_valid_after(now + timedelta(days=days))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
        .sign(key, hashes.SHA256())
    )
    written = ec.generate_private_key(ec.SECP256R1()) if other_key else key
    chain, private = directory / "fullchain.pem", directory / "privkey.pem"
    chain.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    private.write_bytes(
        written.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return chain, private


def test_a_certificate_is_checked_against_its_host_its_key_and_its_dates(tmp_path: Path) -> None:
    chain, key = make_certificate(tmp_path, HOST)
    assert check_certificate(HOST, chain, key).subject is not None
    with pytest.raises(ValueError, match="not for this host name"):
        check_certificate("other.example.com", chain, key)
    mismatched = tmp_path / "other"
    mismatched.mkdir()
    chain, key = make_certificate(mismatched, HOST, other_key=True)
    with pytest.raises(ValueError, match="does not belong"):
        check_certificate(HOST, chain, key)
    expired = tmp_path / "expired"
    expired.mkdir()
    chain, key = make_certificate(expired, HOST, days=-1)
    with pytest.raises(ValueError, match="expired"):
        check_certificate(HOST, chain, key)


# ---- what is installed, and renewal ----


def write_record(
    settings: Settings, *, days_left: int, provider: str = "ionos", host: str = HOST
) -> None:
    paths = acme_paths(settings)
    paths.certs.mkdir(parents=True, exist_ok=True)
    expires = datetime.now(UTC) + timedelta(days=days_left, minutes=5)
    paths.record.write_text(
        json.dumps(
            {
                "host": host,
                "provider": provider,
                "email": "me@example.com",
                "issued_at": (expires - timedelta(days=90)).isoformat(),
                "expires_at": expires.isoformat(),
            }
        )
    )


def test_what_is_installed_comes_from_the_record_and_a_bad_record_is_nothing(
    acme_env: Path,
) -> None:
    settings = get_settings()
    assert installed(settings) is None
    write_record(settings, days_left=40)
    found = installed(settings)
    assert found is not None
    assert (found.host, found.days_left) == (HOST, 40)
    acme_paths(settings).record.write_text("not json")
    assert installed(settings) is None
    acme_paths(settings).record.write_text('{"host": 1}')
    assert installed(settings) is None


async def test_a_certificate_with_30_days_or_less_is_renewed(acme_env: Path) -> None:
    settings, board, by_default = get_settings(), JobBoard(), Renewal()
    assert renew_if_due(board, settings, by_default) is None  # nothing installed
    write_record(settings, days_left=45)
    assert renew_if_due(board, settings, by_default) is None  # not due
    write_record(settings, days_left=29, provider="gone")
    assert renew_if_due(board, settings, by_default) is None  # a provider no longer offered
    write_record(settings, days_left=29)
    job = renew_if_due(board, settings, by_default)
    assert job is not None
    assert (job.kind, job.host, job.scope) == ("renew", HOST, "admin")
    assert renew_if_due(board, settings, by_default) is None  # one is running already
    await board.stop()


async def test_the_administrators_choice_decides_when_and_whether(acme_env: Path) -> None:
    settings, board = get_settings(), JobBoard()
    write_record(settings, days_left=45)
    assert renew_if_due(board, settings, Renewal(automatic=False, days_before=60)) is None
    assert renew_if_due(board, settings, Renewal(days_before=44)) is None
    assert renew_if_due(board, settings, Renewal(days_before=46)) is not None
    await board.stop()


def installed_for(*, lifetime: int) -> Installed:
    issued = datetime(2026, 1, 1, tzinfo=UTC)
    return Installed(HOST, "ionos", "me@example.com", issued, issued + timedelta(days=lifetime))


def test_a_long_wait_never_renews_a_short_certificate_over_and_over() -> None:
    ninety, short = installed_for(lifetime=90), installed_for(lifetime=45)
    assert due_at(ninety, Renewal(days_before=30)) == ninety.expires_at - timedelta(days=30)
    assert due_at(short, Renewal(days_before=60)) == short.issued_at + timedelta(days=15)


@pytest.mark.parametrize(
    "stored",
    [
        "off",
        {"automatic": "no", "days_before": 10},
        {"automatic": False},
        {"automatic": False, "days_before": 0},
        {"automatic": False, "days_before": 61},
    ],
)
async def test_a_choice_that_cannot_be_read_counts_as_the_default(
    migrated: str, stored: object
) -> None:
    database = Database(migrated)
    try:
        async with database.sessions.begin() as session:
            assert await read_renewal(session) == Renewal()
            session.add(AppSetting(key=RENEWAL_KEY, value=stored))
            await session.flush()
            assert await read_renewal(session) == Renewal()
            await save_renewal(session, Renewal(automatic=False, days_before=10))
            session.expire_all()
            assert await read_renewal(session) == Renewal(automatic=False, days_before=10)
    finally:
        await database.close()


async def test_the_renewal_loop_checks_again_and_survives_a_failure(
    migrated: str, acme_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[Renewal] = []

    def check(_board: JobBoard, _settings: Settings, chosen: Renewal) -> None:
        calls.append(chosen)
        if len(calls) == 1:
            raise RuntimeError("one bad check")

    monkeypatch.setattr(renewal, "renew_if_due", check)
    database = Database(migrated)
    task = asyncio.ensure_future(
        renewal_loop(JobBoard(), get_settings(), database, every_seconds=0.01, first_delay=0)
    )
    for _ in range(100):
        if len(calls) >= 2:
            break
        await asyncio.sleep(0.02)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await database.close()
    assert calls[:2] == [Renewal(), Renewal()]


async def test_start_job_refuses_a_second_run_and_stop_cancels_the_first(
    acme_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("IONOS_SECRET", "slow-secret-key")
    board, settings = JobBoard(), get_settings()
    job = start_job(
        board,
        settings,
        kind="verify",
        host=HOST,
        provider_id="ionos",
        email="a@b.co",
        scope="setup",
    )
    await asyncio.sleep(0.3)
    with pytest.raises(Exception, match="already running"):
        start_job(
            board,
            settings,
            kind="verify",
            host=HOST,
            provider_id="ionos",
            email="a@b.co",
            scope="setup",
        )
    await board.stop()
    assert job.status == "failed"


def test_a_job_that_fails_before_any_step_runs_just_ends() -> None:
    job = new_job("verify", HOST, BY_ID["ionos"], "setup")
    job.finish("early")
    assert job.status == "failed"
    assert {step.state for step in job.steps} == {"waiting"}


def test_a_certificate_that_cannot_be_copied_out_is_not_installed(
    admin_with_email: TestClient, acme_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("IONOS_SECRET", "installfail-secret")
    job = admin_with_email.post(
        "/api/certificates/issue", json={"host": HOST, "provider": "ionos"}
    ).json()
    done = finished(admin_with_email, f"/api/certificates/jobs/{job['id']}")
    assert done["status"] == "failed"
    assert "Error installing" in str(done["error"])
    assert not acme_paths(get_settings()).record.exists()


def test_a_certificate_that_cannot_be_saved_says_that_it_was_issued(
    admin_with_email: TestClient, acme_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def refuse(_: Run) -> str | None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Run, "install", refuse)
    job = admin_with_email.post(
        "/api/certificates/issue", json={"host": HOST, "provider": "ionos"}
    ).json()
    done = finished(admin_with_email, f"/api/certificates/jobs/{job['id']}")
    assert done["error"] == "The certificate was issued but could not be saved: Permission denied."
