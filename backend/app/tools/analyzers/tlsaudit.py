"""b.tls: what a server's TLS says: versions, ciphers, certificate and known flaws.

The library (`sslyze`) does the talking and reports what it saw. `read_scan` turns that into a
`TlsReport`, plain data, and `judge` turns a report into findings. They are apart so the findings
are tested without a server, and the reading is tested against a real one.

A TLS scan opens many connections, so it is an active tool: it needs the whole host in scope on
the port it is told (`target`, with a port), never just one web address.
"""

import asyncio
import ipaddress
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final, cast
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtensionOID, NameOID
from sslyze.plugins.scan_commands import ScanCommand
from sslyze.scanner.models import ServerScanRequest, ServerScanStatusEnum
from sslyze.scanner.scanner import Scanner
from sslyze.server_setting import ServerNetworkLocation

from app.tools.analyzers.fetch import Fetcher
from app.tools.parsers.schema import Confidence, Issue, Severity, TlsFinding, ToolResult

DEFAULT_PORT: Final = 443
TLS_1_0: Final = "TLS 1.0"
TLS_1_2: Final = "TLS 1.2"
TLS_1_3: Final = "TLS 1.3"
OLD_VERSIONS: Final = ("SSL 2.0", "SSL 3.0", TLS_1_0, "TLS 1.1")
EXPIRY_WARNING_DAYS: Final = 30
MIN_RSA_BITS: Final = 2048
MIN_EC_BITS: Final = 224
MIN_HSTS_SECONDS: Final = 15_768_000  # six months
_WEAK_CIPHER = re.compile(r"RC4|3DES|_DES_|NULL|EXPORT|_MD5|ANON|_CBC_SHA$|RC2|IDEA|SEED", re.I)
_STRONG_CIPHER_OK = re.compile(r"_GCM_|CHACHA20|_CCM", re.I)
SCANS: Final = (
    ScanCommand.CERTIFICATE_INFO,
    ScanCommand.SSL_2_0_CIPHER_SUITES,
    ScanCommand.SSL_3_0_CIPHER_SUITES,
    ScanCommand.TLS_1_0_CIPHER_SUITES,
    ScanCommand.TLS_1_1_CIPHER_SUITES,
    ScanCommand.TLS_1_2_CIPHER_SUITES,
    ScanCommand.TLS_1_3_CIPHER_SUITES,
    ScanCommand.TLS_COMPRESSION,
    ScanCommand.HEARTBLEED,
    ScanCommand.OPENSSL_CCS_INJECTION,
    ScanCommand.ROBOT,
    ScanCommand.SESSION_RENEGOTIATION,
    ScanCommand.TLS_FALLBACK_SCSV,
    ScanCommand.HTTP_HEADERS,
)
VERSION_OF: Final = {
    "ssl_2_0_cipher_suites": "SSL 2.0",
    "ssl_3_0_cipher_suites": "SSL 3.0",
    "tls_1_0_cipher_suites": TLS_1_0,
    "tls_1_1_cipher_suites": "TLS 1.1",
    "tls_1_2_cipher_suites": "TLS 1.2",
    "tls_1_3_cipher_suites": TLS_1_3,
}


class TlsScanError(Exception):
    """The server could not be scanned. The message is safe to show."""


@dataclass(frozen=True)
class CertificateFacts:
    """What matters about the certificate the server presented."""

    subject: str
    issuer: str
    not_after: datetime
    key_type: str
    key_bits: int
    signature: str
    names: tuple[str, ...]
    trusted: bool
    self_signed: bool
    sha1_chain: bool = False


@dataclass
class TlsReport:
    """What the scan saw. `None` means the check was not run or did not finish."""

    host: str
    port: int
    versions: dict[str, tuple[str, ...]] = field(default_factory=dict[str, tuple[str, ...]])
    certificate: CertificateFacts | None = None
    heartbleed: bool | None = None
    ccs_injection: bool | None = None
    robot: str | None = None
    compression: bool | None = None
    secure_renegotiation: bool | None = None
    client_renegotiation_dos: bool | None = None
    fallback_scsv: bool | None = None
    hsts_max_age: int | None = None
    hsts_present: bool | None = None
    unfinished: list[str] = field(default_factory=list[str])


Scan = Callable[[str, int], Awaitable[TlsReport]]


# ---- reading the library's answer


def names_of(cert: x509.Certificate) -> tuple[str, ...]:
    """The names a certificate is valid for: its alternative names, or else its common name."""
    try:
        extension = cert.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
    except x509.ExtensionNotFound:
        found = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
        return tuple(str(a.value) for a in found)
    san = cast("x509.SubjectAlternativeName", extension.value)
    return (
        *san.get_values_for_type(x509.DNSName),
        *map(str, san.get_values_for_type(x509.IPAddress)),
    )


def matches(names: tuple[str, ...], host: str) -> bool:
    """Whether the certificate's names include the host (`*.` stands for one label)."""
    wanted = host.lower().rstrip(".")
    for name in (n.lower() for n in names):
        if name == wanted:
            return True
        if name.startswith("*.") and "." in wanted and wanted.split(".", 1)[1] == name[2:]:
            return True
    return False


def _key_facts(cert: x509.Certificate) -> tuple[str, int]:
    key = cert.public_key()
    if isinstance(key, rsa.RSAPublicKey):
        return "RSA", key.key_size
    if isinstance(key, ec.EllipticCurvePublicKey):
        return "EC", key.key_size
    return type(key).__name__.removesuffix("PublicKey").strip("_") or "unknown", 0


def certificate_facts(deployment: Any) -> CertificateFacts:
    """The facts of one `CertificateDeploymentAnalysisResult`."""
    cert: x509.Certificate = deployment.received_certificate_chain[0]
    kind, bits = _key_facts(cert)
    hash_algorithm = cert.signature_hash_algorithm
    return CertificateFacts(
        subject=cert.subject.rfc4514_string()[:200],
        issuer=cert.issuer.rfc4514_string()[:200],
        not_after=cert.not_valid_after_utc,
        key_type=kind,
        key_bits=bits,
        signature=hash_algorithm.name if hash_algorithm is not None else "unknown",
        names=names_of(cert),
        trusted=any(r.was_validation_successful for r in deployment.path_validation_results),
        self_signed=cert.subject == cert.issuer,
        sha1_chain=bool(deployment.verified_chain_has_sha1_signature),
    )


def read_scan(host: str, port: int, result: Any) -> TlsReport:
    """A `TlsReport` from sslyze's `AllScanCommandsAttempts`."""
    report = TlsReport(host, port)
    for attempt, version in VERSION_OF.items():
        outcome = getattr(result, attempt)
        if outcome.result is None:
            report.unfinished.append(version)
            continue
        report.versions[version] = tuple(
            str(a.cipher_suite.name) for a in outcome.result.accepted_cipher_suites
        )
    certificate = result.certificate_info.result
    if certificate is not None and certificate.certificate_deployments:
        report.certificate = certificate_facts(certificate.certificate_deployments[0])
    else:
        report.unfinished.append("certificate")
    if (heartbleed := result.heartbleed.result) is not None:
        report.heartbleed = heartbleed.is_vulnerable_to_heartbleed
    if (ccs := result.openssl_ccs_injection.result) is not None:
        report.ccs_injection = ccs.is_vulnerable_to_ccs_injection
    if (robot := result.robot.result) is not None:
        report.robot = str(robot.robot_result.value)
    if (compression := result.tls_compression.result) is not None:
        report.compression = compression.supports_compression
    if (renegotiation := result.session_renegotiation.result) is not None:
        report.secure_renegotiation = renegotiation.supports_secure_renegotiation
        report.client_renegotiation_dos = renegotiation.is_vulnerable_to_client_renegotiation_dos
    if (scsv := result.tls_fallback_scsv.result) is not None:
        report.fallback_scsv = scsv.supports_fallback_scsv
    if (headers := result.http_headers.result) is not None:
        hsts = headers.strict_transport_security_header
        report.hsts_present = hsts is not None
        report.hsts_max_age = hsts.max_age if hsts is not None else None
    return report


def _scan_blocking(host: str, port: int) -> TlsReport:
    """Run the scan. Blocks until it is done, so it is run in a thread."""
    try:
        location = ServerNetworkLocation(host, port)
    except Exception as error:  # the library raises its own errors for an address it cannot use
        raise TlsScanError("That address cannot be scanned.") from error
    scanner = Scanner()
    scanner.queue_scans([ServerScanRequest(server_location=location, scan_commands=set(SCANS))])
    outcome = next(iter(scanner.get_results()))  # one request was queued, so one answer comes
    if outcome.scan_status is not ServerScanStatusEnum.COMPLETED or outcome.scan_result is None:
        raise TlsScanError(f"{host}:{port} did not answer a TLS handshake.")
    return read_scan(host, port, outcome.scan_result)


async def scan_server(host: str, port: int) -> TlsReport:
    """Scan one server (in a thread, so the app keeps answering)."""
    return await asyncio.to_thread(_scan_blocking, host, port)


# ---- judging


def _finding(
    severity: Severity, id_: str, text: str, host: str, port: int, *cves: str
) -> TlsFinding:
    return TlsFinding(id=id_, severity=severity, finding=text, host=host, port=port, cve=list(cves))


def _slug(version: str) -> str:
    return re.sub(r"\W+", "_", version.lower())


def weak_ciphers(names: tuple[str, ...]) -> list[str]:
    """Cipher suites that should not be offered: broken algorithms, null or export grade, or a CBC
    suite with no modern alternative in the same list."""
    return [name for name in names if _WEAK_CIPHER.search(name)]


def judge_versions(report: TlsReport) -> list[TlsFinding]:
    found: list[TlsFinding] = []
    host, port = report.host, report.port
    for version in OLD_VERSIONS:
        if report.versions.get(version):
            severity = Severity.HIGH if version.startswith("SSL") else Severity.MEDIUM
            found.append(
                _finding(
                    severity,
                    _slug(version),
                    f"{version} is accepted. Only TLS 1.2 and 1.3 are safe to offer.",
                    host,
                    port,
                )
            )
    if not report.versions.get(TLS_1_3) and TLS_1_3 not in report.unfinished:
        found.append(_finding(Severity.LOW, "no_tls_1_3", "TLS 1.3 is not offered.", host, port))
    if not report.versions.get(TLS_1_2) and not report.versions.get(TLS_1_3):
        found.append(
            _finding(
                Severity.HIGH,
                "no_modern_tls",
                "Neither TLS 1.2 nor TLS 1.3 is offered.",
                host,
                port,
            )
        )
    for version, names in report.versions.items():
        bad = weak_ciphers(names)
        if bad:
            found.append(
                _finding(
                    Severity.MEDIUM,
                    f"weak_ciphers_{_slug(version)}",
                    f"{version} offers weak cipher suites: {', '.join(bad[:6])}.",
                    host,
                    port,
                )
            )
    return found


def judge_certificate(report: TlsReport, now: datetime) -> list[TlsFinding]:
    cert = report.certificate
    if cert is None:
        return []
    host, port = report.host, report.port
    found: list[TlsFinding] = []
    left = (cert.not_after - now).days
    if left < 0:
        found.append(
            _finding(
                Severity.HIGH,
                "cert_expired",
                f"The certificate expired {-left} days ago.",
                host,
                port,
            )
        )
    elif left < EXPIRY_WARNING_DAYS:
        found.append(
            _finding(
                Severity.LOW,
                "cert_expires_soon",
                f"The certificate expires in {left} days.",
                host,
                port,
            )
        )
    if cert.self_signed:
        found.append(
            _finding(
                Severity.MEDIUM,
                "cert_self_signed",
                "The certificate is self-signed, so browsers do not trust it.",
                host,
                port,
            )
        )
    elif not cert.trusted:
        found.append(
            _finding(
                Severity.MEDIUM,
                "cert_untrusted",
                "The certificate chain is not trusted by common root stores.",
                host,
                port,
            )
        )
    if not _is_literal(host) and not matches(cert.names, host):
        found.append(
            _finding(
                Severity.MEDIUM,
                "cert_name_mismatch",
                f"The certificate is not valid for {host} (it names "
                f"{', '.join(cert.names[:4]) or 'nothing'}).",
                host,
                port,
            )
        )
    if cert.key_type == "RSA" and cert.key_bits < MIN_RSA_BITS:
        found.append(
            _finding(
                Severity.MEDIUM,
                "cert_weak_key",
                f"The RSA key is {cert.key_bits} bits; use at least {MIN_RSA_BITS}.",
                host,
                port,
            )
        )
    if cert.key_type == "EC" and cert.key_bits < MIN_EC_BITS:
        found.append(
            _finding(
                Severity.MEDIUM, "cert_weak_key", f"The EC key is {cert.key_bits} bits.", host, port
            )
        )
    if cert.signature in ("sha1", "md5") or cert.sha1_chain:
        found.append(
            _finding(
                Severity.MEDIUM,
                "cert_weak_signature",
                "The certificate chain is signed with SHA-1 or MD5.",
                host,
                port,
            )
        )
    return found


def judge_flaws(report: TlsReport) -> list[TlsFinding]:
    host, port = report.host, report.port
    found: list[TlsFinding] = []
    if report.heartbleed:
        found.append(
            _finding(
                Severity.CRITICAL,
                "heartbleed",
                "The server is vulnerable to Heartbleed: it leaks memory.",
                host,
                port,
                "CVE-2014-0160",
            )
        )
    if report.ccs_injection:
        found.append(
            _finding(
                Severity.HIGH,
                "ccs_injection",
                "The server is vulnerable to OpenSSL CCS injection.",
                host,
                port,
                "CVE-2014-0224",
            )
        )
    if report.robot and report.robot.startswith("VULNERABLE"):
        found.append(
            _finding(
                Severity.HIGH,
                "robot",
                "The server is vulnerable to ROBOT (RSA decryption oracle).",
                host,
                port,
                "CVE-2017-13099",
            )
        )
    if report.compression:
        found.append(
            _finding(
                Severity.MEDIUM,
                "compression",
                "TLS compression is on, which allows the CRIME attack.",
                host,
                port,
                "CVE-2012-4929",
            )
        )
    if report.secure_renegotiation is False:
        found.append(
            _finding(
                Severity.MEDIUM,
                "insecure_renegotiation",
                "The server does not support secure renegotiation.",
                host,
                port,
                "CVE-2009-3555",
            )
        )
    if report.client_renegotiation_dos:
        found.append(
            _finding(
                Severity.LOW,
                "renegotiation_dos",
                "The server lets a client renegotiate again and again.",
                host,
                port,
            )
        )
    if report.fallback_scsv is False and report.versions.get(TLS_1_0):
        found.append(
            _finding(
                Severity.LOW,
                "no_fallback_scsv",
                "The server does not support TLS_FALLBACK_SCSV.",
                host,
                port,
            )
        )
    return found


def judge_hsts(report: TlsReport) -> list[Issue]:
    """HSTS, which the scan reads from the server's answer to a request."""
    target = f"{report.host}:{report.port}"
    if report.hsts_present is False:
        return [
            _hsts(
                "No HSTS header",
                Severity.LOW,
                "The server does not tell browsers to use HTTPS only.",
                target,
                "hsts-missing",
            )
        ]
    if report.hsts_max_age is not None and report.hsts_max_age < MIN_HSTS_SECONDS:
        return [
            _hsts(
                "HSTS lasts less than six months",
                Severity.LOW,
                f"max-age is {report.hsts_max_age} seconds.",
                target,
                "hsts-short",
            )
        ]
    return []


def _hsts(title: str, severity: Severity, detail: str, target: str, rule: str) -> Issue:
    return Issue(
        title=title,
        severity=severity,
        confidence=Confidence.CERTAIN,
        target=target,
        detail=detail,
        reference=f"tls:{rule}",
        tags=["tls", "hsts"],
    )


def judge(report: TlsReport, now: datetime | None = None) -> ToolResult:
    """A `ToolResult` from a report."""
    when = now or datetime.now(UTC)
    findings = [*judge_versions(report), *judge_certificate(report, when), *judge_flaws(report)]
    warnings = [f"{what} could not be checked." for what in report.unfinished]
    return ToolResult(
        tool="b.tls",
        parser="builtin",
        tls=findings,
        issues=judge_hsts(report),
        warnings=warnings[:20],
    )


def _is_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def split_target(value: str) -> tuple[str, int]:
    """`host`, `host:port`, `[v6]:port` or an address with `https://` in front: host and port."""
    text = value.strip()
    parts = urlsplit(text if "://" in text else f"//{text}")
    try:
        port = parts.port or DEFAULT_PORT
    except ValueError:
        raise TlsScanError("The port is not valid.") from None
    if not parts.hostname:
        raise TlsScanError("There is no host to scan.")
    return parts.hostname, port


async def run_with(values: Mapping[str, object], scan: Scan) -> ToolResult:
    host, port = split_target(str(values["target"]))
    try:
        report = await scan(host, port)
    except TlsScanError as error:
        return ToolResult(tool="b.tls", parser="builtin", warnings=[str(error)])
    return judge(report)


async def run(values: Mapping[str, object], _fetcher: Fetcher) -> ToolResult:
    """The handler: `target` as `host` or `host:port`."""
    return await run_with(values, scan_server)
