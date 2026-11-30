"""b.dns: a domain's records, its mail rules, and names that could be taken over.

It asks ordinary DNS questions (the system's resolver, over the usual transport), reads the answers
and says what is missing or dangling. A dangling CNAME or name server (the target no longer exists,
or is a service nobody owns) is a subdomain takeover: whoever registers it speaks for the name.
Asking a name server for a copy of the whole zone is an active step, so it only happens when it is
asked for, and what comes back is never kept.
"""

import asyncio
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Final

import dns.asyncresolver
import dns.exception
import dns.query
import dns.resolver
import dns.zone

from app.tools.analyzers.fetch import Fetcher
from app.tools.parsers.schema import Confidence, Host, Issue, Severity, ToolResult

TIMEOUT_S: Final = 5.0
RECORD_TYPES: Final = ("A", "AAAA", "CNAME", "MX", "NS", "TXT", "CAA", "SOA")
MAX_NAME_SERVERS: Final = 8
MAX_SPF_LOOKUPS: Final = 10
# Services where a name that points at an unclaimed resource can be claimed by anyone: the
# CNAME suffix, and the service. A takeover is only reported when the target does not exist.
TAKEOVER_SERVICES: Final = {
    ".github.io": "GitHub Pages",
    ".herokuapp.com": "Heroku",
    ".herokudns.com": "Heroku",
    ".s3.amazonaws.com": "Amazon S3",
    ".s3-website": "Amazon S3",
    ".azurewebsites.net": "Azure App Service",
    ".cloudapp.azure.com": "Azure",
    ".trafficmanager.net": "Azure Traffic Manager",
    ".blob.core.windows.net": "Azure Storage",
    ".elasticbeanstalk.com": "AWS Elastic Beanstalk",
    ".pages.dev": "Cloudflare Pages",
    ".netlify.app": "Netlify",
    ".surge.sh": "Surge",
    ".ghost.io": "Ghost",
    ".readme.io": "Readme",
    ".zendesk.com": "Zendesk",
    ".myshopify.com": "Shopify",
    ".fastly.net": "Fastly",
    ".bitbucket.io": "Bitbucket",
    ".wordpress.com": "WordPress.com",
}
_SPF_LOOKUP = re.compile(r"(?:^|\s)[+\-~?]?(?:include:|a\b|mx\b|ptr\b|exists:|redirect=)", re.I)


@dataclass(frozen=True)
class Answer:
    """What a question got. `status` is `ok`, `nodata` (the name exists, with no record of that
    type), `nxdomain` (the name does not exist) or `failed` (no answer in time, or refused)."""

    status: str
    values: tuple[str, ...] = ()


Query = Callable[[str, str], Awaitable[Answer]]
Transfer = Callable[[str, str], Awaitable[bool]]


async def ask(name: str, record_type: str) -> Answer:
    """One question to the system's resolver."""
    resolver = dns.asyncresolver.Resolver()
    resolver.lifetime = TIMEOUT_S
    try:
        found = await resolver.resolve(name, record_type)
    except dns.resolver.NXDOMAIN:
        return Answer("nxdomain")
    except dns.resolver.NoAnswer:
        return Answer("nodata")
    except dns.exception.DNSException, OSError:
        return Answer("failed")
    return Answer("ok", tuple(item.to_text() for item in found))


async def transfer_allowed(server: str, zone: str) -> bool:
    """Whether a name server hands out the whole zone to anyone. What it sends is dropped."""

    def attempt() -> bool:
        try:
            dns.zone.from_xfr(dns.query.xfr(server, zone, lifetime=TIMEOUT_S))
        except dns.exception.DNSException, OSError, EOFError:
            return False
        return True

    return await asyncio.to_thread(attempt)


@dataclass
class Records:
    """Everything the questions found: record type to values."""

    name: str
    found: dict[str, tuple[str, ...]] = field(default_factory=dict[str, tuple[str, ...]])
    failed: list[str] = field(default_factory=list[str])

    def values(self, record_type: str) -> tuple[str, ...]:
        return self.found.get(record_type, ())


def _issue(
    title: str,
    severity: Severity,
    detail: str,
    name: str,
    rule: str,
    *,
    evidence: str | None = None,
    topic: str | None = None,
) -> Issue:
    return Issue(
        title=title,
        severity=severity,
        confidence=Confidence.FIRM,
        target=name,
        detail=detail,
        reference=f"dns:{rule}",
        tags=["dns", *([topic] if topic else [])],
        evidence=evidence,
    )


def _trim(text: str) -> str:
    return text.strip().strip('"').removesuffix(".")


def _text(value: str) -> str:
    """A TXT value as one string: DNS splits long ones into quoted pieces."""
    return "".join(re.findall(r'"([^"]*)"', value)) or value.strip('"')


def spf_issues(name: str, records: Records) -> list[Issue]:
    """Whether the domain says who may send its mail, and how strictly."""
    spf = [_text(v) for v in records.values("TXT") if _text(v).lower().startswith("v=spf1")]
    if not spf:
        if records.values("MX"):
            return [
                _issue(
                    "No SPF record",
                    Severity.LOW,
                    "Without SPF a receiver cannot tell which servers may send mail here.",
                    name,
                    "spf-missing",
                )
            ]
        return []
    found: list[Issue] = []
    record = spf[0]
    if len(spf) > 1:
        found.append(
            _issue(
                "More than one SPF record",
                Severity.LOW,
                "Receivers ignore all of them when there is more than one.",
                name,
                "spf-many",
                evidence=record[:300],
            )
        )
    if re.search(r"(?:^|\s)\+?all\b", record):
        found.append(
            _issue(
                "SPF allows every sender",
                Severity.MEDIUM,
                "`+all` lets any server send mail as this domain.",
                name,
                "spf-all",
                evidence=record[:300],
            )
        )
    elif re.search(r"(?:^|\s)\?all\b", record):
        found.append(
            _issue(
                "SPF does not say what to do with other senders",
                Severity.LOW,
                "`?all` is neutral: mail from any other server is neither accepted nor refused.",
                name,
                "spf-neutral",
                evidence=record[:300],
            )
        )
    if len(_SPF_LOOKUP.findall(record)) > MAX_SPF_LOOKUPS:
        found.append(
            _issue(
                "SPF needs too many lookups",
                Severity.LOW,
                f"SPF may cause at most {MAX_SPF_LOOKUPS} lookups; past that, receivers "
                "treat the record as an error.",
                name,
                "spf-lookups",
                evidence=record[:300],
            )
        )
    return found


def dmarc_issues(name: str, dmarc: Answer, has_mail: bool) -> list[Issue]:
    """Whether the domain tells receivers what to do with mail that fails the checks."""
    policy = next((_text(v) for v in dmarc.values if _text(v).lower().startswith("v=dmarc1")), None)
    if policy is None:
        if not has_mail:
            return []
        return [
            _issue(
                "No DMARC record",
                Severity.LOW,
                "Without DMARC, mail that pretends to come from the domain is not reported or "
                "refused.",
                name,
                "dmarc-missing",
            )
        ]
    found = re.search(r"(?:^|;)\s*p\s*=\s*(\w+)", policy, re.I)
    if found is not None and found.group(1).lower() == "none":
        return [
            _issue(
                "DMARC only monitors",
                Severity.LOW,
                "`p=none` reports failures but still lets the mail through.",
                name,
                "dmarc-none",
                evidence=policy[:300],
            )
        ]
    return []


def takeover_service(target: str) -> str | None:
    """The service a CNAME target belongs to, if it is one where an unclaimed name can be taken."""
    lowered = _trim(target).lower()
    return next((svc for suffix, svc in TAKEOVER_SERVICES.items() if suffix in lowered), None)


async def takeover_issues(name: str, records: Records, query: Query) -> list[Issue]:
    """Names this one points at that no longer exist."""
    found: list[Issue] = []
    for target in records.values("CNAME"):
        answer = await query(_trim(target), "A")
        if answer.status != "nxdomain":
            continue
        service = takeover_service(target)
        found.append(
            _issue(
                f"Dangling CNAME to {_trim(target)}",
                Severity.HIGH if service else Severity.MEDIUM,
                (
                    f"{name} points at {_trim(target)}, which does not exist"
                    + (
                        f", on {service}, where anyone can claim an unused name."
                        if service
                        else ", so whoever registers it speaks for this name."
                    )
                ),
                name,
                "dangling-cname",
                topic="subdomain-takeover",
                evidence=f"{name} CNAME {_trim(target)} (NXDOMAIN)",
            )
        )
    for server in records.values("NS")[:MAX_NAME_SERVERS]:
        answer = await query(_trim(server), "A")
        if answer.status == "nxdomain":
            found.append(
                _issue(
                    f"Dangling name server {_trim(server)}",
                    Severity.HIGH,
                    f"{name} is served by {_trim(server)}, which does not exist; whoever "
                    "registers it can answer for the whole domain.",
                    name,
                    "dangling-ns",
                    topic="subdomain-takeover",
                    evidence=f"{name} NS {_trim(server)} (NXDOMAIN)",
                )
            )
    return found


def caa_issues(name: str, records: Records) -> list[Issue]:
    if records.values("CAA") or not records.values("A"):
        return []
    return [
        _issue(
            "No CAA record",
            Severity.INFO,
            "A CAA record limits which authorities may issue certificates for the domain.",
            name,
            "caa-missing",
        )
    ]


async def read_records(name: str, query: Query) -> Records:
    """Ask for each kind of record at once."""
    records = Records(name)
    answers = await asyncio.gather(*(query(name, kind) for kind in RECORD_TYPES))
    for kind, answer in zip(RECORD_TYPES, answers, strict=True):
        if answer.status == "ok":
            records.found[kind] = answer.values
        elif answer.status == "failed":
            records.failed.append(kind)
    return records


async def analyze(name: str, query: Query, transfers: Transfer | None = None) -> ToolResult:
    """Everything about one domain. `transfers` is given only when a zone transfer was asked for."""
    records = await read_records(name, query)
    if not records.found:
        statuses = await query(name, "A")
        warning = (
            "The name does not exist."
            if statuses.status == "nxdomain"
            else "No answer from the DNS server."
        )
        return ToolResult(tool="b.dns", parser="builtin", warnings=[warning])
    dmarc = await query(f"_dmarc.{name}", "TXT")
    issues = [
        *spf_issues(name, records),
        *dmarc_issues(name, dmarc, bool(records.values("MX"))),
        *caa_issues(name, records),
        *await takeover_issues(name, records, query),
    ]
    if transfers is not None:
        issues += [
            _issue(
                "Zone transfer is allowed",
                Severity.MEDIUM,
                f"{_trim(server)} hands the whole zone of {name} to anyone who asks, "
                "which lists every host name.",
                name,
                "zone-transfer",
                evidence=f"AXFR {name} @{_trim(server)}",
            )
            for server in records.values("NS")[:MAX_NAME_SERVERS]
            if await transfers(_trim(server), name)
        ]
    addresses = [*records.values("A"), *records.values("AAAA")]
    hosts = [Host(address=address, hostnames=[name], state="unknown") for address in addresses]
    warnings = [f"No answer for {kind} records." for kind in records.failed]
    return ToolResult(
        tool="b.dns",
        parser="builtin",
        hosts=hosts[:50],
        issues=issues,
        warnings=warnings[: len(RECORD_TYPES)],
    )


async def run(values: Mapping[str, object], _fetcher: Fetcher) -> ToolResult:
    """The handler: `domain`, and `zone_transfer` when an attempt was asked for."""
    name = str(values["domain"]).strip().rstrip(".").lower()
    return await analyze(name, ask, transfer_allowed if values.get("zone_transfer") else None)
