"""b.params (discovery): hidden parameters and hidden paths, found by comparing answers.

A parameter the page does not show can still change what it does (`debug`, `admin`, `id`).
The tool asks for the page with a batch of candidate names, each with its own marker value, and
looks for a change in the answer or a marker repeated in the body. A batch that changes is split in
halves until one name is left, and that name is asked about alone to be sure. Paths are asked one by
one and compared with what a made-up path returns, so a site that answers 200 to everything does not
make every path look real.

Every request is counted. It stops at `max_requests` and says it did.
"""

from collections.abc import Mapping
from typing import Final
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.tools.analyzers.fetch import Fetched, Fetcher, FetchError
from app.tools.parsers.base import Collector, clip
from app.tools.parsers.schema import Confidence, HttpResponse, Issue, Severity, ToolResult

MAX_REQUESTS: Final = 300
BATCH: Final = 20
# Answers vary a little (a clock, a token): a change is only a change past this.
LENGTH_SLACK: Final = 0.02
MIN_SLACK: Final = 24

PARAMETERS: Final = [
    "id",
    "user",
    "uid",
    "username",
    "name",
    "email",
    "q",
    "query",
    "search",
    "s",
    "keyword",
    "key",
    "token",
    "api_key",
    "apikey",
    "access_token",
    "session",
    "sid",
    "debug",
    "test",
    "admin",
    "role",
    "roles",
    "is_admin",
    "isadmin",
    "superuser",
    "privilege",
    "user_id",
    "userid",
    "account",
    "account_id",
    "order",
    "order_id",
    "item",
    "item_id",
    "product",
    "product_id",
    "cat",
    "category",
    "type",
    "kind",
    "page",
    "p",
    "limit",
    "offset",
    "per_page",
    "size",
    "sort",
    "sortby",
    "order_by",
    "dir",
    "direction",
    "filter",
    "fields",
    "format",
    "callback",
    "jsonp",
    "redirect",
    "redirect_uri",
    "redirect_url",
    "return",
    "return_url",
    "returnto",
    "next",
    "url",
    "uri",
    "link",
    "goto",
    "dest",
    "destination",
    "target",
    "file",
    "filename",
    "path",
    "folder",
    "dir_name",
    "template",
    "tpl",
    "view",
    "layout",
    "theme",
    "lang",
    "language",
    "locale",
    "country",
    "currency",
    "version",
    "v",
    "ver",
    "preview",
    "draft",
    "mode",
    "action",
    "cmd",
    "command",
    "exec",
    "include",
    "load",
    "module",
    "plugin",
    "config",
    "setting",
    "settings",
    "source",
    "src",
    "ref",
    "referer",
    "origin",
    "host",
    "domain",
    "proxy",
    "forward",
    "continue",
    "state",
    "code",
    "error",
    "message",
    "msg",
    "text",
    "content",
    "body",
    "data",
    "json",
    "xml",
    "html",
    "download",
    "export",
    "import",
    "upload",
    "delete",
    "remove",
    "update",
    "edit",
    "new",
    "create",
    "reset",
    "password",
    "passwd",
    "pwd",
    "secret",
    "hash",
    "sig",
    "signature",
    "nonce",
    "csrf",
    "csrf_token",
    "_token",
    "verbose",
    "trace",
    "log",
    "level",
    "output",
    "show",
    "hidden",
    "internal",
    "beta",
    "feature",
    "flags",
    "env",
    "environment",
    "stage",
]
PATHS: Final = [
    ".git/HEAD",
    ".git/config",
    ".env",
    ".env.local",
    ".env.production",
    ".svn/entries",
    ".hg/hgrc",
    ".DS_Store",
    ".htaccess",
    ".htpasswd",
    ".well-known/security.txt",
    "robots.txt",
    "sitemap.xml",
    "crossdomain.xml",
    "admin",
    "admin/",
    "administrator",
    "login",
    "signin",
    "dashboard",
    "console",
    "manage",
    "manager",
    "panel",
    "cpanel",
    "api",
    "api/v1",
    "api/v2",
    "api/docs",
    "api/swagger.json",
    "swagger",
    "swagger.json",
    "swagger-ui",
    "openapi.json",
    "openapi.yaml",
    "graphql",
    "graphiql",
    "v1",
    "v2",
    "docs",
    "redoc",
    "actuator",
    "actuator/health",
    "actuator/env",
    "actuator/heapdump",
    "metrics",
    "health",
    "healthz",
    "status",
    "server-status",
    "server-info",
    "debug",
    "trace",
    "phpinfo.php",
    "info.php",
    "test.php",
    "backup",
    "backup.zip",
    "backup.sql",
    "db.sql",
    "dump.sql",
    "database.sql",
    "site.zip",
    "www.zip",
    "web.zip",
    "old",
    "bak",
    "temp",
    "tmp",
    "uploads",
    "upload",
    "files",
    "static",
    "assets",
    "config",
    "config.json",
    "config.yml",
    "config.php",
    "web.config",
    "appsettings.json",
    "package.json",
    "composer.json",
    "composer.lock",
    "yarn.lock",
    "Gemfile",
    "requirements.txt",
    "Dockerfile",
    "docker-compose.yml",
    ".dockerignore",
    "wp-admin",
    "wp-login.php",
    "wp-config.php.bak",
    "xmlrpc.php",
    "readme.html",
    "README.md",
    "CHANGELOG.md",
    "LICENSE",
    "phpmyadmin",
    "pma",
    "adminer.php",
    "solr",
    "jenkins",
    "jolokia",
    ".aws/credentials",
    "id_rsa",
    ".ssh/id_rsa",
]
# Paths that give secrets or the source away when they answer at all.
SENSITIVE: Final = frozenset(
    [
        ".git/HEAD",
        ".git/config",
        ".env",
        ".env.local",
        ".env.production",
        ".svn/entries",
        ".hg/hgrc",
        ".htpasswd",
        "backup.zip",
        "backup.sql",
        "db.sql",
        "dump.sql",
        "database.sql",
        "site.zip",
        "www.zip",
        "web.zip",
        "wp-config.php.bak",
        "config.php",
        "appsettings.json",
        "actuator/env",
        "actuator/heapdump",
        ".aws/credentials",
        "id_rsa",
        ".ssh/id_rsa",
        "phpinfo.php",
        "info.php",
    ]
)


class Budget:
    """How many requests are left."""

    def __init__(self, limit: int) -> None:
        self.left = limit

    def take(self) -> bool:
        if self.left <= 0:
            return False
        self.left -= 1
        return True


def differs(base: Fetched, other: Fetched) -> bool:
    """Whether two answers are different pages, ignoring small changes of length."""
    if base.status != other.status:
        return True
    slack = max(MIN_SLACK, int(len(base.body) * LENGTH_SLACK))
    return abs(len(base.body) - len(other.body)) > slack


def with_query(url: str, extra: Mapping[str, str]) -> str:
    """The address with more query parameters."""
    parts = urlsplit(url)
    query = [*parse_qsl(parts.query, keep_blank_values=True), *extra.items()]
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", urlencode(query), ""))


def marker(index: int) -> str:
    return f"bsm{index:03d}x"


class Finder:
    """Finds the names of one batch that the page answers to."""

    def __init__(self, url: str, base: Fetched, fetcher: Fetcher, budget: Budget) -> None:
        self.url = url
        self.base = base
        self.fetcher = fetcher
        self.budget = budget
        self.found: list[tuple[str, str]] = []
        self.warnings: list[str] = []

    async def ask(self, names: list[str]) -> str | None:
        """How the page answers a batch: `reflected`, `changed`, `stop` or None (no difference)."""
        if not self.budget.take():
            return "stop"
        extra = {name: marker(i) for i, name in enumerate(names)}
        try:
            response = await self.fetcher.get(with_query(self.url, extra))
        except FetchError as error:
            self.warnings.append(clip(str(error)) or "A request failed.")
            return None
        text = response.text()
        if any(marker(i) in text and marker(i) not in self.base.text() for i in range(len(names))):
            return "reflected"
        return "changed" if differs(self.base, response) else None

    async def search(self, names: list[str]) -> bool:
        """Split a batch that answers until single names are left. False when out of requests."""
        outcome = await self.ask(names)
        if outcome == "stop":
            return False
        if outcome is None:
            return True
        if len(names) == 1:
            self.found.append((names[0], outcome))
            return True
        middle = len(names) // 2
        return await self.search(names[:middle]) and await self.search(names[middle:])


def _issue(url: str, name: str, how: str) -> Issue:
    reflected = how == "reflected"
    return Issue(
        title=f"The page answers to a parameter that is not in it: {name}",
        severity=Severity.LOW if reflected else Severity.INFO,
        confidence=Confidence.FIRM,
        target=url[:4000],
        detail=(
            f"Adding `{name}` to the address "
            + (
                "is repeated in the answer, so it is an input to test for script and injection."
                if reflected
                else "changes the answer, so the page reads it. Test it."
            )
        ),
        reference="params:hidden-parameter",
        tags=["parameter-discovery", how],
    )


async def find_parameters(url: str, fetcher: Fetcher, budget: Budget) -> ToolResult:
    """Candidate parameter names against one address."""
    found = Collector()
    try:
        base = await fetcher.get(with_query(url, {"bsnoise": "1"}))
        again = await fetcher.get(with_query(url, {"bsnoise": "2"}))
    except FetchError as error:
        found.warn(str(error))
        return ToolResult(tool="b.params", parser="builtin", warnings=found.warnings)
    budget.take()
    budget.take()
    if differs(base, again):
        found.warn("The page changes by itself, so changes cannot be told from noise.")
        return ToolResult(tool="b.params", parser="builtin", warnings=found.warnings)
    finder = Finder(url, base, fetcher, budget)
    names = list(dict.fromkeys(PARAMETERS))
    complete = True
    for start in range(0, len(names), BATCH):
        if not await finder.search(names[start : start + BATCH]):
            complete = False
            break
    for warning in finder.warnings:
        found.warn(warning)
    if not complete:
        found.warn("Stopped at the request limit; not every name was tried.")
    issues: list[Issue] = []
    for name, how in finder.found:
        found.add(issues, _issue(url, name, how))
    return ToolResult(
        tool="b.params",
        parser="builtin",
        http=[
            HttpResponse(
                url=url[:4000],
                status=base.status,
                input=", ".join(n for n, _ in finder.found)[:300] or None,
            )
        ],
        issues=issues,
        truncated=found.truncated,
        warnings=found.warnings,
    )


async def find_paths(url: str, fetcher: Fetcher, budget: Budget) -> ToolResult:
    """Candidate paths below one address, compared with what a path that cannot exist returns."""
    found = Collector()
    parts = urlsplit(url)
    root = urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/") + "/", "", ""))
    try:
        missing = await fetcher.get(root + "bs-no-such-page-7f3a")
    except FetchError as error:
        found.warn(str(error))
        return ToolResult(tool="b.params", parser="builtin", warnings=found.warnings)
    budget.take()
    http: list[HttpResponse] = []
    issues: list[Issue] = []
    for path in PATHS:
        if not budget.take():
            found.warn("Stopped at the request limit; not every path was tried.")
            break
        try:
            response = await fetcher.get(root + path)
        except FetchError as error:
            found.warn(f"{path}: {error}")
            continue
        if response.status == 404 or (
            response.status == missing.status and not differs(missing, response)
        ):
            continue
        found.add(
            http,
            HttpResponse(
                url=response.url[:4000],
                status=response.status,
                length=len(response.body),
                content_type=clip(response.header("content-type")),
                redirect=clip(response.header("location"), 4000),
                input=path,
            ),
        )
        if path in SENSITIVE and response.status == 200 and response.body:
            found.add(
                issues,
                Issue(
                    title=f"A file that should not be public answers: /{path}",
                    severity=Severity.MEDIUM,
                    confidence=Confidence.FIRM,
                    target=response.url[:4000],
                    detail="Backups, environment files and repository folders give away code, "
                    "keys and passwords. Read what it holds, then remove it from the site.",
                    reference="params:sensitive-path",
                    tags=["path-discovery", "information-disclosure"],
                ),
            )
    return ToolResult(
        tool="b.params",
        parser="builtin",
        http=http,
        issues=issues,
        truncated=found.truncated,
        warnings=found.warnings,
    )


async def run(values: Mapping[str, object], fetcher: Fetcher) -> ToolResult:
    """`url`, what to look for (`parameters` or `paths`) and at most `max_requests` requests."""
    url = str(values["url"])
    budget = Budget(min(int(str(values.get("max_requests", 100))), MAX_REQUESTS))
    if values.get("mode") == "paths":
        return await find_paths(url, fetcher, budget)
    return await find_parameters(url, fetcher, budget)
