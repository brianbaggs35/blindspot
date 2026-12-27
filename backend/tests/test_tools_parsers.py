"""Parsers: real tool output in, the one result shape out, and hostile or broken output refused."""

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from app.tools.parsers import PARSERS, ParseError, ToolResult, parse_output
from app.tools.parsers import base as parsers_base
from app.tools.parsers.base import (
    Collector,
    as_list,
    as_object,
    clip,
    json_lines,
    load_json,
    number,
    text_of,
)
from app.tools.parsers.schema import MAX_ITEMS, MAX_WARNINGS, Artifact, Credential, Severity
from app.tools.parsers.xmlsafe import parse_xml

FIXTURES = Path(__file__).parent / "fixtures" / "tools"
GOLDEN = FIXTURES / "golden"

CASES = [
    ("nmap_xml", "nmap.xml"),
    ("nmap_xml", "nmap-closed.xml"),
    ("ffuf_json", "ffuf.json"),
    ("whatweb_json", "whatweb.json"),
    ("wafw00f_json", "wafw00f.json"),
    ("testssl_json", "testssl.json"),
    ("nikto_csv", "nikto.csv"),
    ("nuclei_jsonl", "nuclei.jsonl"),
    ("httpx_jsonl", "httpx.jsonl"),
    ("wapiti_json", "wapiti.txt"),
    ("zap_json", "zap.json"),
    ("zap_xml", "zap.xml"),
    ("semgrep_json", "semgrep.json"),
    ("gitleaks_json", "gitleaks.json"),
    ("trufflehog_jsonl", "trufflehog.jsonl"),
    ("osv_json", "osv.json"),
    ("trivy_json", "trivy.json"),
    ("trivy_json", "trivy-vulnerabilities.json"),
    ("syft_json", "syft.json"),
    ("grype_json", "grype.json"),
    ("checkov_json", "checkov.json"),
    ("sqlmap_text", "sqlmap.txt"),
    ("sqlmap_text", "sqlmap-clean.txt"),
    ("dalfox_json", "dalfox.json"),
    ("retire_json", "retire.json"),
    ("graphw00f_csv", "graphw00f.csv"),
    ("schemathesis_json", "schemathesis.json"),
    ("commix_text", "commix.txt"),
    ("sstimap_text", "sstimap.txt"),
    ("theharvester_text", "theharvester.txt"),
]


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def parsed(parser: str, name: str) -> ToolResult:
    return parse_output(parser, "t.test", fixture(name))


@pytest.mark.parametrize(("parser", "name"), CASES)
def test_each_parser_makes_what_the_golden_file_says(parser: str, name: str) -> None:
    result = parsed(parser, name).model_dump(mode="json")
    golden = GOLDEN / f"{name}.json"
    if os.environ.get("BLINDSPOT_UPDATE_GOLDEN"):
        golden.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    assert result == json.loads(golden.read_text())


def test_every_parser_has_a_fixture_and_a_name_a_manifest_can_use() -> None:
    assert {parser for parser, _ in CASES} == set(PARSERS)


def test_the_result_is_recorded_as_the_tools_own() -> None:
    assert parsed("nmap_xml", "nmap.xml").tool == "t.test"


def test_nmap_finds_the_open_and_closed_ports() -> None:
    (host,) = parsed("nmap_xml", "nmap.xml").hosts
    assert (host.address, host.state, host.hostnames) == ("127.0.0.1", "up", ["localhost"])
    by_port = {s.port: s for s in host.services}
    assert by_port[22].state == "closed"
    assert (by_port[8081].product, by_port[8081].version) == ("Apache httpd", "2.4.41")
    assert by_port[8443].tunnel == "ssl"
    assert by_port[8081].cpe == ["cpe:/a:apache:http_server:2.4.41"]


def test_a_scan_that_found_nothing_open_is_still_a_scan() -> None:
    (host,) = parsed("nmap_xml", "nmap-closed.xml").hosts
    assert [(s.port, s.state) for s in host.services] == [(22, "closed")]


def test_ffuf_keeps_what_it_found_and_what_was_tried() -> None:
    http = parsed("ffuf_json", "ffuf.json").http
    assert {(r.input, r.status) for r in http} >= {("login", 200), ("robots.txt", 200)}
    assert all(r.url.startswith("http://127.0.0.1:8081/") for r in http)


def test_whatweb_names_the_technologies_and_leaves_out_request_facts() -> None:
    found = {(t.name, t.version) for t in parsed("whatweb_json", "whatweb.json").technologies}
    assert ("Apache", "2.4.41") in found
    assert ("PHP", "7.4.3") in found
    assert not {name for name, _ in found} & {"IP", "Country", "Title", "Cookies"}


def test_wafw00f_without_a_firewall_is_an_informational_issue() -> None:
    result = parsed("wafw00f_json", "wafw00f.json")
    assert [(i.title, i.severity) for i in result.issues] == [
        ("No web application firewall detected", Severity.INFO)
    ]


def test_wafw00f_with_a_firewall_names_it() -> None:
    report = json.dumps([{"url": "https://x.example", "detected": True, "firewall": "Cloudflare"}])
    result = parse_output("wafw00f_json", "p.waf", report.encode())
    assert [(t.name, t.category) for t in result.technologies] == [
        ("Cloudflare", "web application firewall")
    ]
    assert not result.issues


def test_testssl_turns_weaknesses_into_issues_and_keeps_every_finding() -> None:
    result = parsed("testssl_json", "testssl.json")
    assert result.tls
    severities = {i.severity for i in result.issues}
    assert Severity.CRITICAL in severities
    assert Severity.INFO not in severities
    assert any(i.target == "127.0.0.1:8443" for i in result.issues)
    heartbleed = next(t for t in result.tls if t.id == "heartbleed")
    assert heartbleed.cve == ["CVE-2014-0160"]
    assert heartbleed.severity is Severity.INFO


def test_testssl_ignores_debug_lines_and_reads_the_wrapped_form() -> None:
    lines = [
        {"id": "x", "severity": "DEBUG", "finding": "noise"},
        {"id": "SSLv3", "ip": "a/1.2.3.4", "port": "443", "severity": "HIGH", "finding": "offered"},
        {"id": "y", "ip": "1.2.3.4", "port": "70000", "severity": "LOW", "finding": "bad port"},
    ]
    flat = parse_output("testssl_json", "p.testssl", json.dumps(lines).encode())
    assert [t.id for t in flat.tls] == ["SSLv3", "y"]
    assert (flat.tls[0].host, flat.tls[0].port, flat.tls[1].port) == ("1.2.3.4", 443, None)
    wrapped = json.dumps({"scanResult": [{"scanResult": lines}]}).encode()
    assert [t.id for t in parse_output("testssl_json", "p.testssl", wrapped).tls] == ["SSLv3", "y"]
    several = json.dumps([{"scanResult": lines}, {"scanResult": lines}]).encode()
    assert len(parse_output("testssl_json", "p.testssl", several).tls) == 4


def test_nikto_reads_findings_by_column_and_ignores_the_stray_text() -> None:
    result = parsed("nikto_csv", "nikto.csv")
    assert [(t.name, t.version) for t in result.technologies] == [("Apache", "2.4.41")]
    assert len(result.issues) == 4
    assert all("SCALAR" not in (i.target or "") for i in result.issues)
    assert "robots.txt" in (result.issues[-1].target or "")
    assert result.issues[0].reference is None


def test_nikto_keeps_a_reference_when_there_is_one() -> None:
    text = (
        '"Nikto - v2.1.5"\n'
        '"h","1.1.1.1","80","","","","Apache"\n'
        '"h","1.1.1.1","80","OSVDB-3092","GET","/admin/","Found"\n'
        '"h","1.1.1.1","80","OSVDB-1","","/x","no method"\n'
    )
    result = parse_output("nikto_csv", "o.nikto", text.encode())
    assert [(i.reference, i.target) for i in result.issues] == [("OSVDB-3092", "h:80/admin/")]


def test_nuclei_makes_an_issue_for_each_match_and_counts_the_noise() -> None:
    result = parsed("nuclei_jsonl", "nuclei.jsonl")
    assert [(i.severity, i.reference) for i in result.issues] == [
        (Severity.INFO, "http-missing-security-headers"),
        (Severity.CRITICAL, "cve-2021-41773"),
        (Severity.INFO, "tech-detect"),
    ]
    assert result.issues[0].evidence == "Strict-Transport-Security, Content-Security-Policy"
    assert result.issues[1].target.endswith("passwd")  # pyright: ignore[reportOptionalMemberAccess]
    assert result.warnings == ["2 lines were not matches and were left out"]


def test_httpx_makes_a_response_and_technologies_for_each_live_address() -> None:
    result = parsed("httpx_jsonl", "httpx.jsonl")
    assert [(r.url, r.status, r.title) for r in result.http] == [
        ("http://127.0.0.1:8081", 200, "Demo Shop"),
        ("https://127.0.0.1:8443", 302, "Demo Shop"),
    ]
    assert result.http[1].redirect == "https://127.0.0.1:8443/login"
    assert [t.name for t in result.technologies] == ["Apache HTTP Server:2.4.41", "PHP:7.4.3"]
    assert result.warnings == ["2 lines were not results and were left out"]


def wapiti(vulnerabilities: dict[str, object], **more: object) -> bytes:
    report = {"vulnerabilities": vulnerabilities, "infos": {"target": "http://x/"}, **more}
    return (
        "banner\n[*] Launching module\n"
        + json.dumps(report, indent=2)
        + "\nA report has been generated\n"
    ).encode()


def test_wapiti_reads_its_report_from_among_the_banner_and_the_summary() -> None:
    result = parsed("wapiti_json", "wapiti.txt")
    assert [(i.title, i.severity.value, i.reference) for i in result.issues][-1] == (
        "Reflected Cross Site Scripting",
        "medium",
        "WSTG-INPV-01",
    )
    xss = result.issues[-1]
    assert xss.target == "GET /search (parameter q)"
    assert xss.confidence.value == "firm"
    assert xss.evidence is not None
    assert xss.evidence.startswith("GET /search?q=")
    assert xss.tags[:2] == ["xss", "WSTG-INPV-01"]
    assert [(t.name, t.version, t.category) for t in result.technologies] == [
        ("Python", "3.13.18", "Programming languages"),
        ("Apache HTTP Server", "2.4.1", "Web servers"),
    ]


def test_wapiti_levels_stay_inside_the_five_severities() -> None:
    entries = [{"level": level, "path": "/"} for level in (0, 4, 9, -3, "x", True, None)]
    result = parse_output("wapiti_json", "o.wapiti", wapiti({"Thing": entries}))
    assert [i.severity.value for i in result.issues] == [
        "info",
        "critical",
        "critical",
        "info",
        "low",
        "low",
        "low",
    ]
    assert result.issues[0].target == "GET /"


def test_wapiti_fingerprints_that_cannot_be_read_are_left_out_and_the_rest_kept() -> None:
    fingerprints = [
        {"info": "not json"},
        {"info": '{"versions": ["1"]}'},
        {"info": '["a"]'},
        {"info": '{"name": "nginx"}'},
        {"info": '{"name": "nginx"}'},
        "text",
    ]
    result = parse_output(
        "wapiti_json", "o.wapiti", wapiti({"Fingerprint web server": fingerprints, "Other": "x"})
    )
    assert [(t.name, t.version, t.category) for t in result.technologies] == [("nginx", None, None)]
    assert result.issues == []


def test_wapiti_says_how_many_anomalies_it_met() -> None:
    anomalies = {"Internal Server Error": [{"path": "/a"}, {"path": "/b"}], "Timeout": []}
    result = parse_output("wapiti_json", "o.wapiti", wapiti({}, anomalies=anomalies))
    assert result.warnings == ["Wapiti met 2 anomalies (errors or timeouts) while it scanned"]
    assert result.is_empty()


def test_wapiti_skips_text_that_looks_like_the_start_of_a_report_but_is_not() -> None:
    decoy = '{"vulnerabilities": 1}\n{broken\n'
    result = parse_output("wapiti_json", "o.wapiti", decoy.encode() + wapiti({"Thing": [{}]}))
    assert [i.title for i in result.issues] == ["Thing"]
    for output in (b"{broken\n" * 60, decoy.encode() * 3, b'{"infos": {}}'):
        with pytest.raises(ParseError):
            parse_output("wapiti_json", "o.wapiti", output)


def test_a_huge_wapiti_report_is_cut_at_the_cap() -> None:
    entries = [{"level": 1, "path": f"/{n}"} for n in range(MAX_ITEMS + 5)]
    result = parse_output("wapiti_json", "o.wapiti", wapiti({"Thing": entries}))
    assert len(result.issues) == MAX_ITEMS
    assert result.truncated


def zap(*alerts: Mapping[str, object]) -> bytes:
    return json.dumps(
        {"@programName": "ZAP", "site": [{"@name": "http://x", "alerts": list(alerts)}, 4]}
    ).encode()


def test_zap_makes_one_issue_for_each_alert_and_leaves_out_false_positives() -> None:
    result = parsed("zap_json", "zap.json")
    assert [(i.title, i.severity.value, i.reference) for i in result.issues] == [
        ("Cross Site Scripting (Reflected)", "high", "CWE-79"),
        ("Content Security Policy (CSP) Header Not Set", "medium", "CWE-693"),
        (
            'Server Leaks Version Information via "Server" HTTP Response Header Field',
            "low",
            "CWE-200",
        ),
        ("Information Disclosure - Suspicious Comments", "info", "ZAP-10027"),
    ]
    xss, csp, leak, comments = result.issues
    assert xss.target is not None
    assert xss.target.endswith("(parameter q)")
    assert xss.evidence == '"><scrIpt>alert(1);</scRipt>'
    assert csp.detail is not None
    assert csp.detail.endswith("Seen 2 times.")
    assert "<p>" not in csp.detail
    assert leak.detail is not None
    assert 'the "Server" HTTP response header' in leak.detail
    assert comments.target is None
    assert xss.tags == ["plugin:40012", "wasc:8"]
    assert comments.tags == ["plugin:10027"]
    assert [i.confidence.value for i in result.issues] == ["firm", "firm", "firm", "tentative"]


def test_zap_reads_the_report_its_command_line_prints_among_its_log_lines() -> None:
    result = parsed("zap_xml", "zap.xml")
    assert [(i.title, i.severity.value, i.reference) for i in result.issues] == [
        ("Content Security Policy (CSP) Header Not Set", "medium", "CWE-693"),
        ("Missing Anti-clickjacking Header", "medium", "CWE-1021"),
        (
            'Server Leaks Version Information via "Server" HTTP Response Header Field',
            "low",
            "CWE-497",
        ),
        ("X-Content-Type-Options Header Missing", "low", "CWE-693"),
    ]
    first = result.issues[0]
    assert first.target == "GET http://shop.example.test/"
    assert first.detail is not None
    assert "<p>" not in first.detail


@pytest.mark.parametrize(
    "data",
    [
        b"Found Java version 17.0.21",
        b"</OWASPZAPReport><OWASPZAPReport>",
        b"<OWASPZAPReport><site></OWASPZAPReport>",
        b'<!DOCTYPE x [<!ENTITY a "b">]><OWASPZAPReport>&a;</OWASPZAPReport>',
    ],
)
def test_output_that_is_not_a_zap_report_is_refused(data: bytes) -> None:
    with pytest.raises(ParseError):
        parse_output("zap_xml", "o.zap", data)


def test_zap_defaults_and_odd_values_do_not_stop_the_report() -> None:
    odd = {"name": "A", "riskcode": "9", "confidence": "4", "instances": [7, {"uri": "http://x/"}]}
    bare = {"alert": "B", "pluginid": "5"}
    nameless: dict[str, object] = {"riskcode": "x", "confidence": "7", "cweid": "x", "desc": 4}
    result = parse_output("zap_json", "o.zap", zap(odd, bare, nameless))
    assert [(i.title, i.severity.value, i.confidence.value) for i in result.issues] == [
        ("A", "high", "certain"),
        ("B", "low", "firm"),
        ("ZAP alert", "low", "firm"),
    ]
    assert result.issues[0].target == "GET http://x/"
    assert [i.reference for i in result.issues] == [None, "ZAP-5", None]
    assert result.issues[2].detail is None


def test_a_huge_zap_report_is_cut_at_the_cap_and_a_report_among_logs_is_found() -> None:
    alerts = [{"name": f"A{n}", "riskcode": "1"} for n in range(MAX_ITEMS + 5)]
    result = parse_output("zap_json", "o.zap", b"Starting ZAP\n" + zap(*alerts))
    assert len(result.issues) == MAX_ITEMS
    assert result.truncated


EMPTY = [
    ("nmap_xml", b'<?xml version="1.0"?><nmaprun scanner="nmap"></nmaprun>'),
    ("ffuf_json", b'{"results": []}'),
    ("whatweb_json", b'[{"target": "x", "plugins": {}}]'),
    ("wafw00f_json", b"[]"),
    ("testssl_json", b"[]"),
    ("nikto_csv", b'"Nikto - v2.1.5"\n'),
    ("nuclei_jsonl", b""),
    ("httpx_jsonl", b"\n\n"),
    ("wapiti_json", wapiti({})),
    ("zap_json", zap()),
    ("semgrep_json", b'{"results": [], "errors": []}'),
    ("gitleaks_json", b"[]"),
    ("trufflehog_jsonl", b'{"level": "info", "msg": "finished"}\n'),
    ("trufflehog_jsonl", b""),
    ("osv_json", b'{"results": []}'),
    ("trivy_json", b'{"SchemaVersion": 2, "Results": []}'),
    ("syft_json", b'{"artifacts": []}'),
    ("grype_json", b'{"matches": []}'),
    ("checkov_json", b'[{"check_type": "terraform", "results": {"failed_checks": []}}]'),
    ("dalfox_json", b'{"findings": []}'),
    ("retire_json", b'{"data": []}'),
    ("graphw00f_csv", b"Could not find GraphQL anywhere on this target.\n"),
    ("schemathesis_json", b'{"operations": {}, "failures": []}'),
]


@pytest.mark.parametrize(("parser", "output"), EMPTY)
def test_output_with_nothing_in_it_is_an_empty_result(parser: str, output: bytes) -> None:
    result = parse_output(parser, "t.test", output)
    assert result.is_empty()
    assert not result.truncated


MALFORMED = [
    ("nmap_xml", b"<nmaprun><host>"),
    ("nmap_xml", b"<other/>"),
    ("nmap_xml", b""),
    ("ffuf_json", b"{not json"),
    ("ffuf_json", b'{"results": 4}'),
    ("ffuf_json", b"[]"),
    ("whatweb_json", b'"text"'),
    ("whatweb_json", b"[]"),
    ("wafw00f_json", b'{"a": 1}'),
    ("wafw00f_json", b"[1, 2]"),
    ("testssl_json", b'{"a": 1}'),
    ("testssl_json", b""),
    ("nikto_csv", b"this is not a nikto report"),
    ("nuclei_jsonl", b"plain text\nmore text\n"),
    ("httpx_jsonl", b"[INF] started\n"),
    ("wapiti_json", b"the scan was stopped"),
    ("zap_json", b'{"@programName": "ZAP"}'),
    ("zap_json", b'{"@programName": "ZAP", "site": 1}'),
    ("semgrep_json", b'{"results": 4}'),
    ("semgrep_json", b"[]"),
    ("gitleaks_json", b'{"a": 1}'),
    ("gitleaks_json", b""),
    ("trufflehog_jsonl", b"plain text\nmore text\n"),
    ("osv_json", b'{"results": 1}'),
    ("trivy_json", b'{"Results": []}'),
    ("trivy_json", b"[]"),
    ("syft_json", b'{"artifacts": 1}'),
    ("grype_json", b'{"matches": {}}'),
    ("checkov_json", b'{"a": 1}'),
    ("checkov_json", b"[1]"),
    ("dalfox_json", b"[]"),
    ("dalfox_json", b'{"a": 1}'),
    ("retire_json", b"[]"),
    ("retire_json", b'{"data": "nope"}'),
    ("graphw00f_csv", b"not a graphw00f report"),
    ("graphw00f_csv", b"url,detected_engine,timestamp\n"),
    ("schemathesis_json", b"no json here at all"),
]


@pytest.mark.parametrize(("parser", "output"), MALFORMED)
def test_malformed_output_is_a_parse_error_with_a_message_to_show(
    parser: str, output: bytes
) -> None:
    with pytest.raises(ParseError) as error:
        parse_output(parser, "t.test", output)
    assert str(error.value)
    assert "Traceback" not in str(error.value)


def test_unreadable_entries_are_left_out_and_said_so() -> None:
    mixed = json.dumps({"results": [{"url": "http://x/a", "status": 200}, {"nope": 1}, 7]})
    result = parse_output("ffuf_json", "p.ffuf", mixed.encode())
    assert [r.url for r in result.http] == ["http://x/a"]
    assert result.warnings == ["2 results could not be read and were left out"]


def results(count: int) -> bytes:
    return json.dumps(
        {"results": [{"url": f"http://x/{n}", "status": 200} for n in range(count)]}
    ).encode()


def test_huge_output_is_cut_at_the_cap_and_says_so() -> None:
    result = parse_output("ffuf_json", "p.ffuf", results(MAX_ITEMS + 50))
    assert len(result.http) == MAX_ITEMS
    assert result.truncated
    assert not parse_output("ffuf_json", "p.ffuf", results(MAX_ITEMS)).truncated


def test_a_huge_nmap_report_is_cut_too() -> None:
    ports = "".join(
        f'<port protocol="tcp" portid="{n}"><state state="open"/></port>' for n in range(1, 301)
    )
    hosts = "".join(
        f'<host><status state="up"/><address addr="10.0.{n // 250}.{n % 250}" addrtype="ipv4"/>'
        f"<ports>{ports if n == 0 else ''}</ports></host>"
        for n in range(MAX_ITEMS + 10)
    )
    result = parse_output("nmap_xml", "c.nmap", f"<nmaprun>{hosts}</nmaprun>".encode())
    assert len(result.hosts) == MAX_ITEMS
    assert result.truncated
    assert len(result.hosts[0].services) == 300


def test_too_many_services_on_one_host_are_cut() -> None:
    ports = "".join(
        f'<port protocol="udp" portid="{n % 65536}"><state state="open"/></port>'
        for n in range(MAX_ITEMS + 5)
    )
    report = (
        '<nmaprun><host><address addr="::1" addrtype="ipv6"/>'
        f"<ports>{ports}</ports></host></nmaprun>"
    )
    result = parse_output("nmap_xml", "c.nmap", report.encode())
    assert len(result.hosts[0].services) == MAX_ITEMS
    assert result.truncated


def test_output_beyond_the_size_limit_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parsers_base, "MAX_INPUT_BYTES", 100)
    for parser in PARSERS:
        with pytest.raises(ParseError, match="too large"):
            parse_output(parser, "t.test", b" " * 101)


def test_xml_that_declares_or_expands_entities_is_refused() -> None:
    bomb = (
        b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY a "aaaa">'
        b'<!ENTITY b "&a;&a;&a;">]><nmaprun>&b;</nmaprun>'
    )
    with pytest.raises(ParseError, match="entity"):
        parse_xml(bomb)
    external = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><nmaprun>&e;</nmaprun>'
    with pytest.raises(ParseError):
        parse_xml(external)


def test_xml_with_only_a_doctype_name_is_fine() -> None:
    assert parse_xml(b"<!DOCTYPE nmaprun>\n<nmaprun/>").tag == "nmaprun"


def test_deeply_nested_json_is_refused() -> None:
    deep = b'{"results": ' + b"[" * 60 + b"]" * 60 + b"}"
    with pytest.raises(ParseError, match="nested"):
        parse_output("ffuf_json", "p.ffuf", deep)
    lines, bad = json_lines(b'{"a": ' + b"[" * 60 + b"]" * 60 + b"}\n")
    assert (lines, bad) == ([], 1)
    lines, bad = json_lines(b"[1,2]\n{}\n \n")
    assert (lines, bad) == ([{}], 1)


def test_bytes_that_are_not_utf8_are_replaced_not_fatal() -> None:
    assert "\ufffd" in text_of(b"caf\xe9")
    report = b'{"results": [{"url": "http://x/caf\xe9", "status": 200}]}'
    assert parse_output("ffuf_json", "p.ffuf", report).http[0].url == "http://x/caf\ufffd"


def test_an_unknown_parser_is_an_error() -> None:
    with pytest.raises(ParseError, match="no parser called nope"):
        parse_output("nope", "t.test", b"")


def test_the_helpers() -> None:
    assert clip(None) is None
    assert clip("  ") is None
    assert clip(" abc ", 2) == "ab"
    assert clip(7) == "7"
    assert [number(v) for v in (True, 5, " 12 ", "x", None, 1.5)] == [None, 5, 12, None, None, None]
    assert as_object({"a": 1}) == {"a": 1}
    assert as_object([1]) is None
    assert as_list([1]) == [1]
    assert as_list({}) is None
    assert load_json(b" [1] ") == [1]
    with pytest.raises(ParseError, match="empty"):
        load_json(b"  ")
    with pytest.raises(ParseError, match="not valid JSON"):
        load_json(b"{")


def test_the_collector_stops_at_the_cap_and_limits_its_warnings() -> None:
    items: list[int] = []
    collector = Collector()
    assert all(collector.add(items, n) for n in range(MAX_ITEMS))
    assert not collector.truncated
    assert not collector.add(items, 0)
    assert collector.truncated
    for n in range(MAX_WARNINGS + 5):
        collector.warn(f"w{n}" * 200)
    assert len(collector.warnings) == MAX_WARNINGS
    assert all(len(w) <= 300 for w in collector.warnings)


def test_a_secret_in_a_result_is_never_printed() -> None:
    result: dict[str, Any] = Credential.model_validate(
        {"target": "h", "username": "root", "secret": "hunter2"}
    ).model_dump(mode="json")
    assert result["secret"] == "**********"
    assert "hunter2" not in repr(Credential(target="h", secret="hunter2"))  # pyright: ignore[reportArgumentType]


def test_a_result_with_only_an_artifact_is_not_empty() -> None:
    assert ToolResult(tool="t.x", parser="p").is_empty()
    assert not ToolResult(tool="t.x", parser="p", artifacts=[Artifact(name="shot.png")]).is_empty()


def test_ffuf_input_with_only_the_hash_has_no_input() -> None:
    report = {"results": [{"url": "http://x/a", "status": 200, "input": {"FFUFHASH": "ab"}}]}
    assert parse_output("ffuf_json", "p.ffuf", json.dumps(report).encode()).http[0].input is None


def test_httpx_skips_lines_without_an_address_and_empty_technology_names() -> None:
    lines = [{"nope": 1}, {"url": "http://x", "status_code": 200, "tech": ["", "Nginx"]}]
    text = "\n".join(json.dumps(line) for line in lines)
    result = parse_output("httpx_jsonl", "p.pd", text.encode())
    assert [t.name for t in result.technologies] == ["Nginx"]
    assert result.warnings == ["1 lines were not results and were left out"]


def test_nikto_without_a_banner_and_beyond_the_cap() -> None:
    rows = ['"Nikto - v2.1.5"', '"h","1.1.1.1","80","","","",""']
    rows += [f'"h","1.1.1.1","80","","GET","/{n}","finding {n}"' for n in range(MAX_ITEMS + 5)]
    result = parse_output("nikto_csv", "o.nikto", "\n".join(rows).encode())
    assert not result.technologies
    assert len(result.issues) == MAX_ITEMS
    assert result.truncated


def test_nmap_leaves_out_ports_and_hosts_it_cannot_place() -> None:
    report = (
        b'<nmaprun><host><address addr="10.0.0.1" addrtype="ipv4"/><ports>'
        b'<port protocol="tcp" portid="70000"><state state="open"/></port>'
        b'<port protocol="tcp"><state state="open"/></port>'
        b'<port protocol="tcp" portid="80"><state state="open"/></port>'
        b'</ports></host><host><address addr="aa:bb" addrtype="mac"/></host></nmaprun>'
    )
    (host,) = parse_output("nmap_xml", "c.nmap", report).hosts
    assert [s.port for s in host.services] == [80]


def test_nuclei_stops_at_the_cap() -> None:
    line = {
        "template-id": "t",
        "info": {"name": "n", "severity": "info"},
        "matched-at": "http://x/",
    }
    text = "\n".join(json.dumps(line) for _ in range(MAX_ITEMS + 3))
    result = parse_output("nuclei_jsonl", "c.nuclei", text.encode())
    assert len(result.issues) == MAX_ITEMS
    assert result.truncated


def test_testssl_stops_at_the_cap() -> None:
    lines = [{"id": f"x{n}", "severity": "LOW", "finding": "f"} for n in range(MAX_ITEMS + 3)]
    result = parse_output("testssl_json", "p.testssl", json.dumps(lines).encode())
    assert len(result.tls) == MAX_ITEMS
    assert result.truncated


def test_httpx_stops_at_the_cap() -> None:
    text = "\n".join(json.dumps({"url": f"http://x/{n}"}) for n in range(MAX_ITEMS + 3))
    result = parse_output("httpx_jsonl", "p.pd", text.encode())
    assert len(result.http) == MAX_ITEMS
    assert result.truncated


def test_whatweb_stops_at_the_cap() -> None:
    plugins = {f"P{n}": {"version": ["1"]} for n in range(MAX_ITEMS + 3)}
    report = [{"target": "http://x", "plugins": plugins}]
    result = parse_output("whatweb_json", "o.whatweb", json.dumps(report).encode())
    assert len(result.technologies) == MAX_ITEMS
    assert result.truncated


def test_sqlmap_reports_each_confirmed_parameter() -> None:
    found = parsed("sqlmap_text", "sqlmap.txt")
    [issue] = found.issues
    assert issue.title == "SQL injection in the GET parameter id"
    assert issue.severity is Severity.HIGH
    assert issue.evidence is not None
    assert "UNION query" in issue.evidence
    assert [t.name for t in found.technologies] == ["SQLite"]


def test_sqlmap_that_tested_and_found_nothing_is_clean() -> None:
    assert parsed("sqlmap_text", "sqlmap-clean.txt").is_empty()


@pytest.mark.parametrize(
    ("output", "said"),
    [
        (b"[11:00:00] [CRITICAL] unable to connect to the target URL\n", "unable to connect"),
        (b"hello", "not a sqlmap report"),
    ],
)
def test_sqlmap_that_could_not_test_is_not_a_clean_result(output: bytes, said: str) -> None:
    with pytest.raises(ParseError, match=said):
        parse_output("sqlmap_text", "c.sqlmap", output)


def test_sqlmap_reads_a_custom_place() -> None:
    output = b"Parameter: JSON id ((custom) POST)\n    Type: error-based\n"
    with pytest.raises(ParseError):
        parse_output("sqlmap_text", "c.sqlmap", b"Parameter nothing")
    found = parse_output("sqlmap_text", "c.sqlmap", output)
    assert found.issues[0].title == "SQL injection in the (custom) POST parameter JSON id"
    assert found.technologies == []


def test_dalfox_skips_findings_it_cannot_read() -> None:
    output = json.dumps(
        {"findings": [1, {"type": "V", "message_str": "Reflected XSS", "severity": "high"}]}
    ).encode()
    found = parse_output("dalfox_json", "p.dalfox", output)
    assert [i.title for i in found.issues] == ["Reflected XSS"]


def test_retire_skips_entries_it_cannot_read() -> None:
    output = json.dumps(
        {
            "data": [
                "not an object",
                {
                    "file": "a.js",
                    "results": [
                        "not an object",
                        {
                            "component": "jquery",
                            "version": "1.0",
                            "vulnerabilities": ["not an object", {"severity": "low"}],
                        },
                    ],
                },
            ]
        }
    ).encode()
    found = parse_output("retire_json", "p.retire", output)
    assert [i.title for i in found.issues] == ["jquery 1.0 has a known vulnerability"]


def test_schemathesis_skips_failures_it_cannot_read() -> None:
    output = json.dumps(
        {"operations": {}, "failures": ["not an object", {"title": "Server error"}]}
    ).encode()
    found = parse_output("schemathesis_json", "p.schemathesis", output)
    assert [i.title for i in found.issues] == ["Server error"]


def test_commix_without_an_injectable_parameter_is_clean() -> None:
    output = b"[info] GET parameter 'q' does not seem to be injectable.\n"
    assert parse_output("commix_text", "p.commix", output).is_empty()


@pytest.mark.parametrize(
    "output",
    [b"not a commix report at all", b""],
)
def test_commix_output_that_is_not_a_report_is_refused(output: bytes) -> None:
    with pytest.raises(ParseError, match="not a commix report"):
        parse_output("commix_text", "p.commix", output)


def test_sstimap_without_an_injectable_parameter_is_clean() -> None:
    output = b"[*] All tested parameters appear to be not injectable.\n"
    assert parse_output("sstimap_text", "p.sstimap", output).is_empty()


@pytest.mark.parametrize(
    "output",
    [b"not an sstimap report at all", b""],
)
def test_sstimap_output_that_is_not_a_report_is_refused(output: bytes) -> None:
    with pytest.raises(ParseError, match="not an SSTImap report"):
        parse_output("sstimap_text", "p.sstimap", output)


def test_theharvester_lists_what_it_found_in_each_section() -> None:
    output = (
        b"[*] Target: example.com \n\n"
        b"[*] Hosts found: 2 \n"
        b"---------------------\n"
        b"host1.example.com:1.2.3.4\n"
        b"host2.example.com:5.6.7.8\n"
        b"\n"
        b"[*] IPs found: 0 \n\n"
        b"[*] Emails found: 1 \n"
        b"---------------------\n"
        b"person@example.com\n"
        b"\n"
        b"[*] People found: 0 \n\n"
    )
    found = parse_output("theharvester_text", "p.osint", output)
    assert {i.title for i in found.issues} == {"2 hosts found", "1 emails found"}
    hosts = next(i for i in found.issues if i.title == "2 hosts found")
    assert hosts.tags == ["osint", "subdomain"]
    assert "host1.example.com:1.2.3.4" in (hosts.evidence or "")


def test_theharvester_output_that_is_not_a_report_is_refused() -> None:
    with pytest.raises(ParseError, match="not a theHarvester report"):
        parse_output("theharvester_text", "p.osint", b"not a theHarvester report at all")
