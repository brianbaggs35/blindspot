"""b.inject and b.upload: values a server should refuse, sent in small harmless probes.

Every probe is a marker or a test string, never a working attack. `b.inject` sends about a dozen
requests (a baseline, then one probe each), compares each answer with the baseline, and reports only
what changed in a way that proves the server treated the value as more than text. `b.upload` sends
the EICAR antivirus test string, which every scanner knows is not a virus, under names and types a
careful server refuses.
"""

import re
import secrets
from collections.abc import Mapping
from typing import Final
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from app.tools.analyzers.common import finding, requester, result
from app.tools.analyzers.fetch import Fetched, Fetcher, FetchError, Requester
from app.tools.parsers.schema import Confidence, Issue, Severity, ToolResult

PROBE_HOST: Final = "blindspot-host-probe.invalid"
CRLF_HEADER: Final = "X-Blindspot-Probe"
TOOL_INJECT: Final = "b.inject"
TOOL_UPLOAD: Final = "b.upload"
IMAGE_JPEG: Final = "image/jpeg"
# A product that cannot be in a page by chance, and that no engine prints unless it evaluated.
SSTI_PRODUCT: Final = str(1337 * 7)
SSTI_PROBES: Final = {
    "{{1337*7}}": "Jinja2, Twig, Handlebars-style",
    "${1337*7}": "Freemarker, Velocity, EL",
    "<%= 1337*7 %>": "ERB, EJS",
    "#{1337*7}": "Ruby, Pug",
    "*{1337*7}": "Thymeleaf",
}
ERROR_PROBES: Final = ("'", '"', "*)(uid=*))(|(uid=*")
ERROR_PATTERNS: Final = {
    "XPath": re.compile(
        r"XPathException|Invalid XPath|xmlXPathEval|SimpleXMLElement::xpath|XPATH syntax error",
        re.IGNORECASE,
    ),
    "LDAP": re.compile(
        r"javax\.naming|LDAPException|Invalid DN syntax|not a valid ldap|ldap_search\(\)",
        re.IGNORECASE,
    ),
}


def with_value(url: str, name: str, value: str) -> str:
    """`url` with the query parameter `name` set to `value`, which is encoded."""
    parts = urlsplit(url)
    pairs = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != name]
    query = urlencode([*pairs, (name, value)], quote_via=quote, safe="")
    return urlunsplit(parts._replace(query=query))


# ---- host header


def host_issues(url: str, plain: Fetched, probed: Fetched) -> list[Issue]:
    """Whether a header that names another host is believed. A page built from it (a reset link, an
    absolute address) can be pointed at the attacker's site."""
    reflected = PROBE_HOST in probed.text() or PROBE_HOST in (probed.header("location") or "")
    if not reflected or PROBE_HOST in plain.text():
        return []
    return [
        finding(
            "inject",
            "host-header",
            "The page is built from a Host header the client can set",
            Severity.MEDIUM,
            "X-Forwarded-Host appeared in the page or a redirect. A password reset link or an "
            "absolute address made from it can point at a site the attacker owns.",
            target=url,
            evidence=f"X-Forwarded-Host: {PROBE_HOST}",
        )
    ]


# ---- crlf


def crlf_issues(url: str, name: str, probed: Fetched) -> list[Issue]:
    """Whether a value with a line break could add a header to the answer."""
    if not probed.headers_named(CRLF_HEADER):
        return []
    return [
        finding(
            "inject",
            "crlf",
            f"A line break in {name} adds a header to the answer",
            Severity.HIGH,
            "The value reaches a response header without its line breaks removed, so a "
            "client can add headers or split the response (cookies, cache poisoning, XSS).",
            target=url,
            evidence=f"{CRLF_HEADER} appeared in the response headers",
            confidence=Confidence.CERTAIN,
        )
    ]


# ---- template and query errors


def ssti_issue(url: str, name: str, syntax: str, engines: str) -> Issue:
    return finding(
        "inject",
        "ssti",
        f"{name} is evaluated as a template",
        Severity.HIGH,
        "The page printed the product of the probe, not the probe, so the value is run by a "
        f"template engine ({engines}). That usually leads to code execution.",
        target=url,
        evidence=f"{syntax} became {SSTI_PRODUCT}",
        confidence=Confidence.CERTAIN,
    )


def error_issues(url: str, name: str, probe: str, probed: Fetched, plain: Fetched) -> list[Issue]:
    """Whether a quote or a filter character made the server print a query error."""
    return [
        finding(
            "inject",
            kind.lower(),
            f"{name} reaches an {kind} query",
            Severity.MEDIUM,
            f"A character that is special in {kind} made the server print an {kind} error. "
            "The value is put into a query without being escaped.",
            target=url,
            evidence=f"{probe!r} -> {kind} error text",
        )
        for kind, pattern in ERROR_PATTERNS.items()
        if pattern.search(probed.text()) and not pattern.search(plain.text())
    ]


async def inject(values: Mapping[str, object], fetcher: Fetcher) -> ToolResult:
    """The handler: `url`, and `parameter` the name of a query parameter to try the values in."""
    url = str(values["url"])
    name = str(values.get("parameter") or "")
    issues: list[Issue] = []
    try:
        plain = await fetcher.get(url)
        probed = await fetcher.get(url, {"X-Forwarded-Host": PROBE_HOST})
        issues += host_issues(url, plain, probed)
        if not name:
            return result(
                TOOL_INJECT,
                issues,
                warnings=["No parameter was named, so only the Host header was tried"],
            )
        benign = await fetcher.get(with_value(url, name, "blindspot"))
        crlf_value = f"blindspot\r\n{CRLF_HEADER}: 1"
        issues += crlf_issues(url, name, await fetcher.get(with_value(url, name, crlf_value)))
        for syntax, engines in SSTI_PROBES.items():
            answer = await fetcher.get(with_value(url, name, syntax))
            if SSTI_PRODUCT in answer.text() and SSTI_PRODUCT not in benign.text():
                issues.append(ssti_issue(url, name, syntax, engines))
                break
        for probe in ERROR_PROBES:
            answer = await fetcher.get(with_value(url, name, probe))
            if errors := error_issues(url, name, probe, answer, benign):
                issues += errors
                break
    except FetchError as error:
        return result(TOOL_INJECT, issues, warnings=[str(error)])
    return result(TOOL_INJECT, issues)


# ---- upload

# The antivirus test string, in two parts so this file is not itself taken for a virus.
EICAR: Final = rb"X5O!P%@AP[4\PZX54(P^)7CC)7}$" + b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
DANGEROUS: Final = (
    ("eicar.php", IMAGE_JPEG, "a script a web server runs (.php)"),
    ("eicar.jsp", IMAGE_JPEG, "a script a Java server runs (.jsp)"),
    ("eicar.aspx", IMAGE_JPEG, "a script an ASP.NET server runs (.aspx)"),
    ("eicar.php.jpg", IMAGE_JPEG, "a double extension (.php.jpg)"),
    ("eicar.html", "text/html", "a page that runs script in the site's origin (.html)"),
    ("eicar.svg", "image/svg+xml", "an image that can carry script (.svg)"),
    ("../eicar.txt", "text/plain", "a path in the file name (../)"),
)
REFUSED: Final = re.compile(
    r"invalid|not allowed|not permitted|rejected|forbidden|unsupported|denied|only .* allowed|"
    r"error|failed",
    re.IGNORECASE,
)


def multipart(field: str, filename: str, content_type: str, content: bytes) -> tuple[bytes, str]:
    """A multipart/form-data body with one file, and its Content-Type."""
    boundary = f"blindspot{secrets.token_hex(8)}"
    head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode()
    return (
        head + content + f"\r\n--{boundary}--\r\n".encode(),
        f"multipart/form-data; boundary={boundary}",
    )


def accepted(response: Fetched) -> bool:
    """Whether the server took the file: a success or a redirect with no refusal in the page."""
    return response.status < 400 and not REFUSED.search(response.text()[:2000])


async def _send(client: Requester, url: str, field: str, filename: str, kind: str) -> Fetched:
    body, content_type = multipart(field, filename, kind, EICAR)
    return await client.request("POST", url, {"Content-Type": content_type}, body)


async def upload(values: Mapping[str, object], fetcher: Fetcher) -> ToolResult:
    """The handler: `url` takes a file in the form field `field`. A plain text file goes first; when
    that is refused the endpoint is not open to this test, and nothing else is sent."""
    client = requester(fetcher)
    url = str(values["url"])
    field = str(values.get("field", "file"))
    issues: list[Issue] = []
    try:
        first = await _send(client, url, field, "eicar.txt", "text/plain")
        if not accepted(first):
            note = f"A plain text file was refused ({first.status}), so nothing else was tried"
            return result(TOOL_UPLOAD, [], warnings=[note])
        for filename, kind, what in DANGEROUS:
            answer = await _send(client, url, field, filename, kind)
            if accepted(answer):
                issues.append(
                    finding(
                        "upload",
                        "accepted",
                        f"The upload accepts {what}",
                        Severity.MEDIUM,
                        "A file that should be refused was taken. Find where it is stored and "
                        "whether it can be fetched or run from there; the content was only the "
                        "EICAR test string.",
                        target=url,
                        evidence=f"{filename} as {kind}: {answer.status}",
                        confidence=Confidence.TENTATIVE,
                    )
                )
    except FetchError as error:
        return result(TOOL_UPLOAD, issues, warnings=[str(error)])
    return result(TOOL_UPLOAD, issues)
