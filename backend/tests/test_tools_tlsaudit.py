"""b.tls: findings from canned reports, and the real reading against a real TLS server."""

import datetime
import socket
import ssl
import threading
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa
from cryptography.x509.oid import NameOID

from app.tools.analyzers import HANDLERS, tlsaudit
from app.tools.analyzers.tlsaudit import (
    CertificateFacts,
    TlsReport,
    TlsScanError,
    certificate_facts,
    judge,
    matches,
    names_of,
    read_scan,
    scan_server,
    split_target,
    weak_ciphers,
)

NOW = datetime.datetime(2026, 11, 30, tzinfo=datetime.UTC)
GOOD_CERT = CertificateFacts(
    subject="CN=shop.example.com",
    issuer="CN=Good CA",
    not_after=NOW + datetime.timedelta(days=200),
    key_type="RSA",
    key_bits=2048,
    signature="sha256",
    names=("shop.example.com", "*.cdn.example.com"),
    trusted=True,
    self_signed=False,
)
MODERN = {
    "TLS 1.2": ("TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256",),
    "TLS 1.3": ("TLS_AES_256_GCM_SHA384",),
}


def report(**changes: Any) -> TlsReport:
    base: dict[str, Any] = {
        "host": "shop.example.com",
        "port": 443,
        "versions": dict(MODERN),
        "certificate": GOOD_CERT,
        "heartbleed": False,
        "ccs_injection": False,
        "robot": "NOT_VULNERABLE_NO_ORACLE",
        "compression": False,
        "secure_renegotiation": True,
        "client_renegotiation_dos": False,
        "fallback_scsv": True,
        "hsts_present": True,
        "hsts_max_age": 31_536_000,
    }
    return TlsReport(**{**base, **changes})


def ids(result_report: TlsReport) -> list[str]:
    result = judge(result_report, NOW)
    return [f.id for f in result.tls] + [str(i.reference) for i in result.issues]


def test_a_sound_server_has_nothing_to_report() -> None:
    result = judge(report(), NOW)
    assert (result.tls, result.issues, result.warnings) == ([], [], [])


def test_old_protocol_versions_are_found() -> None:
    versions = {**MODERN, "SSL 3.0": ("TLS_RSA_WITH_AES_128_CBC_SHA",), "TLS 1.0": ("X",)}
    found = judge(report(versions=versions), NOW).tls
    assert {f.id: f.severity.value for f in found if "weak" not in f.id} == {
        "ssl_3_0": "high",
        "tls_1_0": "medium",
    }


def test_a_server_without_modern_tls_is_said_to_be() -> None:
    assert ids(report(versions={"TLS 1.1": ("X",)})) == ["tls_1_1", "no_tls_1_3", "no_modern_tls"]
    assert ids(report(versions={"TLS 1.2": ("TLS_AES_GCM",)})) == ["no_tls_1_3"]
    assert ids(report(versions={"TLS 1.2": ("A_GCM",)}, unfinished=["TLS 1.3"])) == []


def test_weak_cipher_suites_are_named() -> None:
    names = ("TLS_RSA_WITH_RC4_128_SHA", "TLS_AES_128_GCM_SHA256", "TLS_RSA_WITH_3DES_EDE_CBC_SHA")
    assert weak_ciphers(names) == [names[0], names[2]]
    versions = {**MODERN, "TLS 1.0": names}
    weak = [f for f in judge(report(versions=versions), NOW).tls if f.id.startswith("weak")]
    assert [f.id for f in weak] == ["weak_ciphers_tls_1_0"]
    assert "RC4" in weak[0].finding


def test_the_certificate_is_checked() -> None:
    def cert(**changes: Any) -> list[str]:
        facts = CertificateFacts(**{**GOOD_CERT.__dict__, **changes})
        return [f.id for f in judge(report(certificate=facts), NOW).tls]

    assert cert(not_after=NOW - datetime.timedelta(days=3)) == ["cert_expired"]
    assert cert(not_after=NOW + datetime.timedelta(days=5)) == ["cert_expires_soon"]
    assert cert(self_signed=True, trusted=False) == ["cert_self_signed"]
    assert cert(trusted=False) == ["cert_untrusted"]
    assert cert(names=("other.example.com",)) == ["cert_name_mismatch"]
    assert cert(names=()) == ["cert_name_mismatch"]
    assert cert(key_bits=1024) == ["cert_weak_key"]
    assert cert(key_type="EC", key_bits=192) == ["cert_weak_key"]
    assert cert(key_type="EC", key_bits=256) == []
    assert cert(key_type="Ed25519", key_bits=0) == []
    assert cert(signature="sha1") == ["cert_weak_signature"]
    assert cert(sha1_chain=True) == ["cert_weak_signature"]


def test_a_certificate_is_not_judged_by_name_when_the_host_is_an_address() -> None:
    result = judge(report(host="10.0.0.5", certificate=GOOD_CERT), NOW)
    assert [f.id for f in result.tls] == []


def test_known_flaws_are_found_with_their_cves() -> None:
    flawed = report(
        heartbleed=True,
        ccs_injection=True,
        robot="VULNERABLE_WEAK_ORACLE",
        compression=True,
        secure_renegotiation=False,
        client_renegotiation_dos=True,
        fallback_scsv=False,
        versions={**MODERN, "TLS 1.0": ("X_GCM",)},
    )
    found = {f.id: f for f in judge(flawed, NOW).tls}
    assert {
        "heartbleed",
        "ccs_injection",
        "robot",
        "compression",
        "insecure_renegotiation",
        "renegotiation_dos",
        "no_fallback_scsv",
    } <= set(found)
    assert found["heartbleed"].cve == ["CVE-2014-0160"]
    assert found["heartbleed"].severity.value == "critical"


def test_hsts_is_read_from_the_answer() -> None:
    assert ids(report(hsts_present=False, hsts_max_age=None)) == ["tls:hsts-missing"]
    assert ids(report(hsts_max_age=60)) == ["tls:hsts-short"]
    assert ids(report(hsts_present=None, hsts_max_age=None)) == []


def test_checks_that_did_not_finish_are_said() -> None:
    result = judge(report(unfinished=["certificate", "SSL 2.0"], certificate=None), NOW)
    assert result.warnings == ["certificate could not be checked.", "SSL 2.0 could not be checked."]


def test_judging_uses_the_clock_when_not_given_a_time() -> None:
    assert judge(report()).tls == []


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("shop.example.com", ("shop.example.com", 443)),
        ("shop.example.com:8443", ("shop.example.com", 8443)),
        ("https://shop.example.com/x", ("shop.example.com", 443)),
        ("[2001:db8::1]:9443", ("2001:db8::1", 9443)),
    ],
)
def test_the_target_is_split_into_host_and_port(value: str, expected: tuple[str, int]) -> None:
    assert split_target(value) == expected


@pytest.mark.parametrize("value", ["", "host:99999", "host:abc"])
def test_a_target_that_is_not_a_server_is_refused(value: str) -> None:
    with pytest.raises(TlsScanError):
        split_target(value)


def test_a_certificate_name_matches_the_host_with_a_wildcard_for_one_label() -> None:
    names = ("shop.example.com", "*.cdn.example.com")
    assert matches(names, "SHOP.example.com.")
    assert matches(names, "a.cdn.example.com")
    assert not matches(names, "a.b.cdn.example.com")
    assert not matches(names, "cdn.example.com")
    assert not matches(("*.com",), "com")


# ---- reading a real certificate


def make_cert(key: Any, *, sans: bool = True) -> x509.Certificate:
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    builder = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(NOW - datetime.timedelta(days=1))
        .not_valid_after(NOW + datetime.timedelta(days=30))
    )
    if sans:
        names: list[x509.GeneralName] = [
            x509.DNSName("localhost"),
            x509.IPAddress(__import__("ipaddress").ip_address("127.0.0.1")),
        ]
        builder = builder.add_extension(x509.SubjectAlternativeName(names), critical=False)
    algorithm = None if isinstance(key, ed25519.Ed25519PrivateKey) else hashes.SHA256()
    return builder.sign(key, algorithm)


def deployment(cert: x509.Certificate, *, trusted: bool = False, sha1: bool = False) -> Any:
    return SimpleNamespace(
        received_certificate_chain=[cert],
        path_validation_results=[SimpleNamespace(was_validation_successful=trusted)],
        verified_chain_has_sha1_signature=sha1,
    )


def test_the_facts_of_an_rsa_certificate_are_read() -> None:
    cert = make_cert(rsa.generate_private_key(65537, 2048))
    facts = certificate_facts(deployment(cert, trusted=True))
    assert (facts.key_type, facts.key_bits, facts.signature) == ("RSA", 2048, "sha256")
    assert (facts.self_signed, facts.trusted, facts.sha1_chain) == (True, True, False)
    assert facts.names == ("localhost", "127.0.0.1")
    assert facts.subject == "CN=localhost"
    assert facts.not_after == NOW + datetime.timedelta(days=30)


def test_other_key_types_and_missing_names_are_read() -> None:
    elliptic = certificate_facts(deployment(make_cert(ec.generate_private_key(ec.SECP256R1()))))
    assert (elliptic.key_type, elliptic.key_bits) == ("EC", 256)
    edwards = certificate_facts(
        deployment(make_cert(ed25519.Ed25519PrivateKey.generate(), sans=False), sha1=True)
    )
    assert (edwards.key_type, edwards.key_bits, edwards.signature) == ("Ed25519", 0, "unknown")
    assert edwards.names == ("localhost",)
    assert edwards.sha1_chain
    assert names_of(make_cert(ed25519.Ed25519PrivateKey.generate())) == (
        "localhost",
        "127.0.0.1",
    )


# ---- reading what the library returns


def attempt(result: Any = None) -> Any:
    return SimpleNamespace(result=result)


def suites(*names: str) -> Any:
    accepted = [SimpleNamespace(cipher_suite=SimpleNamespace(name=n)) for n in names]
    return attempt(SimpleNamespace(accepted_cipher_suites=accepted))


def library_result(**changes: Any) -> Any:
    deployments = SimpleNamespace(
        certificate_deployments=[deployment(make_cert(rsa.generate_private_key(65537, 2048)))]
    )
    base: dict[str, Any] = {
        "ssl_2_0_cipher_suites": suites(),
        "ssl_3_0_cipher_suites": suites(),
        "tls_1_0_cipher_suites": suites("TLS_RSA_WITH_RC4_128_SHA"),
        "tls_1_1_cipher_suites": suites(),
        "tls_1_2_cipher_suites": suites("A_GCM"),
        "tls_1_3_cipher_suites": suites("TLS_AES_256_GCM_SHA384"),
        "certificate_info": attempt(deployments),
        "heartbleed": attempt(SimpleNamespace(is_vulnerable_to_heartbleed=True)),
        "openssl_ccs_injection": attempt(SimpleNamespace(is_vulnerable_to_ccs_injection=False)),
        "robot": attempt(
            SimpleNamespace(robot_result=SimpleNamespace(value="VULNERABLE_STRONG_ORACLE"))
        ),
        "tls_compression": attempt(SimpleNamespace(supports_compression=True)),
        "session_renegotiation": attempt(
            SimpleNamespace(
                supports_secure_renegotiation=False, is_vulnerable_to_client_renegotiation_dos=True
            )
        ),
        "tls_fallback_scsv": attempt(SimpleNamespace(supports_fallback_scsv=False)),
        "http_headers": attempt(
            SimpleNamespace(strict_transport_security_header=SimpleNamespace(max_age=10))
        ),
    }
    return SimpleNamespace(**{**base, **changes})


def test_a_library_result_is_read_into_a_report() -> None:
    read = read_scan("localhost", 8443, library_result())
    assert read.versions["TLS 1.0"] == ("TLS_RSA_WITH_RC4_128_SHA",)
    assert read.versions["SSL 2.0"] == ()
    assert read.certificate is not None
    assert (read.heartbleed, read.ccs_injection, read.compression) == (True, False, True)
    assert read.robot == "VULNERABLE_STRONG_ORACLE"
    assert (read.secure_renegotiation, read.client_renegotiation_dos) == (False, True)
    assert (read.fallback_scsv, read.hsts_present, read.hsts_max_age) == (False, True, 10)
    assert read.unfinished == []


def test_what_the_library_did_not_finish_is_listed() -> None:
    nothing = attempt()
    read = read_scan(
        "localhost",
        443,
        library_result(
            ssl_2_0_cipher_suites=nothing,
            certificate_info=attempt(SimpleNamespace(certificate_deployments=[])),
            heartbleed=nothing,
            openssl_ccs_injection=nothing,
            robot=nothing,
            tls_compression=nothing,
            session_renegotiation=nothing,
            tls_fallback_scsv=nothing,
            http_headers=attempt(SimpleNamespace(strict_transport_security_header=None)),
        ),
    )
    assert read.unfinished == ["SSL 2.0", "certificate"]
    assert read.certificate is None
    assert read.heartbleed is None
    assert (read.hsts_present, read.hsts_max_age) == (False, None)
    skipped = read_scan("localhost", 443, library_result(http_headers=nothing))
    assert skipped.hsts_present is None
    unreadable = read_scan("localhost", 443, library_result(certificate_info=nothing))
    assert unreadable.unfinished == ["certificate"]


# ---- a real server


@pytest.fixture
def tls_server(tmp_path: Path) -> Iterator[int]:
    """A TLS server on this machine with a self-signed certificate for `localhost`."""
    key = rsa.generate_private_key(65537, 2048)
    cert = make_cert(key)
    (tmp_path / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (tmp_path / "key.pem").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(tmp_path / "cert.pem", tmp_path / "key.pem")
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(64)

    def answer(connection: socket.socket) -> None:
        try:
            with context.wrap_socket(connection, server_side=True) as secure:
                secure.recv(1024)
        except ssl.SSLError, OSError:
            return

    def accept() -> None:
        while True:
            try:
                connection, _ = listener.accept()
            except OSError:
                return
            threading.Thread(target=answer, args=(connection,), daemon=True).start()

    threading.Thread(target=accept, daemon=True).start()
    yield listener.getsockname()[1]
    listener.close()


async def test_a_real_server_is_scanned_and_judged(tls_server: int) -> None:
    scanned = await scan_server("127.0.0.1", tls_server)
    assert scanned.certificate is not None
    assert scanned.certificate.self_signed
    assert scanned.versions["TLS 1.3"]
    assert scanned.versions["TLS 1.2"]
    assert not scanned.versions["SSL 2.0"]
    result = await tlsaudit.run_with({"target": f"127.0.0.1:{tls_server}"}, scan_server)
    assert {f.id for f in result.tls} >= {"cert_self_signed"}


async def test_a_server_that_does_not_answer_is_said_so() -> None:
    free = socket.socket()
    free.bind(("127.0.0.1", 0))
    port = free.getsockname()[1]
    free.close()
    with pytest.raises(TlsScanError, match="did not answer a TLS handshake"):
        await scan_server("127.0.0.1", port)
    result = await tlsaudit.run_with({"target": f"127.0.0.1:{port}"}, scan_server)
    assert result.warnings == [f"127.0.0.1:{port} did not answer a TLS handshake."]


async def test_an_address_the_library_cannot_use_is_refused() -> None:
    with pytest.raises(TlsScanError, match="cannot be scanned"):
        await scan_server("bad host name with spaces", 443)


async def test_the_handler_scans_the_target(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, int]] = []

    async def fake(host: str, port: int) -> TlsReport:
        seen.append((host, port))
        return report(host=host, port=port)

    monkeypatch.setattr(tlsaudit, "scan_server", fake)
    assert HANDLERS["tlsaudit"] is tlsaudit.run
    result = await tlsaudit.run({"target": "shop.example.com:8443"}, None)  # type: ignore[arg-type]
    assert seen == [("shop.example.com", 8443)]
    assert result.tool == "b.tls"
