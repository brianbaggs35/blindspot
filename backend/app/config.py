"""Settings, read from the environment (variables start with BLINDSPOT_)."""

import tomllib
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

# PostgreSQL over the unix socket the container creates: no host, no port and no password,
# because the server trusts the operating system user (peer authentication).
SOCKET_DATABASE_URL = URL.create(
    "postgresql+psycopg",
    username="blindspot",
    database="blindspot",
    query={"host": "/run/postgresql"},
).render_as_string()

# The project file is beside the app's folder, in the source tree and in the image alike.
PROJECT_FILE = Path(__file__).resolve().parents[1] / "pyproject.toml"


def project_version() -> str:
    """The version of the code that is running."""
    return str(tomllib.loads(PROJECT_FILE.read_text(encoding="utf-8"))["project"]["version"])


class Settings(BaseSettings):
    """Everything the app can be told from outside. Secrets never have a default here."""

    model_config = SettingsConfigDict(
        env_prefix="BLINDSPOT_",
        extra="ignore",
        # compose passes variables it was not given as empty text, which means not set.
        env_ignore_empty=True,
    )

    environment: str = Field(default="production", pattern="^(production|development|test)$")
    # What this build calls itself. A release is stamped with it; an image built from source
    # says the version of its own code.
    release: str = Field(default_factory=project_version)
    log_level: str = Field(default="INFO", pattern="^(DEBUG|INFO|WARNING|ERROR|CRITICAL)$")
    # Where the app keeps what must survive a restart (the container mounts a volume here).
    data_dir: Path = Path("/data")
    # The app secret key, which seals every credential before it is stored. Give it as a value
    # or as the path of a file (a Docker secret is one); with neither, a key is generated into
    # `<data_dir>/secrets/secret.key` the first time. See docs/how-to/secrets.md.
    secret_key: SecretStr | None = None
    secret_key_file: Path | None = None
    # While rotating, the key the data is sealed with now.
    previous_secret_key: SecretStr | None = None
    database_url: str = Field(default_factory=lambda: SOCKET_DATABASE_URL)
    # A first-run setup code you choose, instead of the random one printed in the log: for
    # provisioning and automated tests. It only works until the first administrator exists.
    setup_code: SecretStr | None = Field(default=None, min_length=16, max_length=64)
    # Sessions: signed out after this long without a request, and at the latest after the total.
    session_idle_minutes: int = Field(default=60, ge=1, le=1440)
    session_total_hours: int = Field(default=12, ge=1, le=720)
    # The session cookie is only sent over https. Turn this off only for development over http.
    cookie_secure: bool = True
    # An account locks for `lockout_minutes` after this many wrong passwords in a row.
    lockout_attempts: int = Field(default=5, ge=3, le=50)
    lockout_minutes: int = Field(default=15, ge=1, le=1440)
    # Hours between downloads of the CISA KEV list and the EPSS scores; 0 turns them off.
    cve_refresh_hours: int = Field(default=24, ge=0, le=168)
    # An address that fails this many times in `throttle_window_minutes` waits for the window.
    throttle_failures: int = Field(default=10, ge=3, le=1000)
    throttle_window_minutes: int = Field(default=5, ge=1, le=60)
    # How browsers reach the app, which passkeys are tied to (see docs/how-to/accounts.md). The
    # container reads the same two variables to make its certificate and its redirect.
    hostnames: str = ""
    public_https_port: int = Field(default=443, ge=1, le=65535)
    # The whole origin, when the two above are not enough (for example behind another proxy).
    public_origin: str | None = None
    # The ACME client (acme.sh) that the setup wizard and the certificate page run, and how long a
    # run may take (DNS can be slow to update). Tests and development point this at a stand-in.
    acme_bin: str = "acme.sh"
    acme_timeout_seconds: int = Field(default=900, ge=10, le=7200)
    # Where the container looks for your own certificate (docker/tls.sh), which wins over any
    # other. The certificate page only looks whether one is there.
    own_certs_dir: Path = Path("/certs")
    # The unix socket of the tool launcher (app.tools.runner.launcher), which runs tools as an
    # unprivileged user. Empty outside the container: then there is no local runner.
    tools_socket: str = ""
    # Where tools that download a database keep it from one run to the next (BLI-70): a folder the
    # tools' account owns. Empty: each run starts with nothing.
    tool_cache_dir: str = ""
    # Where Docker is: `unix:///var/run/docker.sock` (a socket mounted into the container) or
    # `tcp://socket-proxy:2375` (a restricted socket proxy). Empty: Docker is not connected.
    docker_host: str = ""
    # The lock file of the images tools may run in (by digest), and whether an image that is
    # missing is pulled the first time a tool needs it.
    docker_lock_file: Path = Path(__file__).parent / "tools" / "images.lock.json"
    docker_pull_missing: bool = True
    # The browser the built-in browser tool runs (the image's Chromium). Empty: Playwright's own.
    browser_path: str = ""
    passkey_challenge_minutes: int = Field(default=5, ge=1, le=60)
    passkey_failures: int = Field(default=10, ge=3, le=1000)


def passkey_origin(settings: Settings) -> str:
    """The origin passkeys are made for and checked against: `https://host[:port]`. The first
    name in BLINDSPOT_HOSTNAMES is the one passkeys belong to; without any it is `localhost`."""
    if settings.public_origin:
        return settings.public_origin.rstrip("/")
    names = [name.strip() for name in settings.hostnames.split(",") if name.strip()]
    host = names[0] if names else "localhost"
    if ":" in host:  # an IPv6 address
        host = f"[{host}]"
    port = "" if settings.public_https_port == 443 else f":{settings.public_https_port}"
    return f"https://{host}{port}"


def passkey_rp_id(settings: Settings) -> str:
    """The relying party id: the host name of the origin."""
    return urlsplit(passkey_origin(settings)).hostname or "localhost"


@lru_cache
def get_settings() -> Settings:
    """The settings, read once."""
    return Settings()
