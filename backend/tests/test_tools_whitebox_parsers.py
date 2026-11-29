"""The parsers for the static tools: what they keep (places, never code or secrets), and how they
behave with output that is odd, hostile or enormous."""

import json
from pathlib import Path
from typing import Any

import pytest

from app.tools.parsers import ParseError, parse_output
from app.tools.parsers.base import code_location, severity_of_score
from app.tools.parsers.schema import MAX_ITEMS, CodeLocation, Severity

FIXTURES = Path(__file__).parent / "fixtures" / "tools"
STATIC = [
    ("semgrep_json", "semgrep.json"),
    ("gitleaks_json", "gitleaks.json"),
    ("trufflehog_jsonl", "trufflehog.jsonl"),
    ("osv_json", "osv.json"),
    ("trivy_json", "trivy.json"),
    ("trivy_json", "trivy-vulnerabilities.json"),
    ("syft_json", "syft.json"),
    ("grype_json", "grype.json"),
    ("checkov_json", "checkov.json"),
]
# What the tools printed that must never be in a stored result: code, and the secrets themselves.
NEVER = [
    "cursor.execute",
    "subprocess.call",
    "hashlib.md5",
    "FIXTURE-NOT-A-REAL",
    "GITHUB_TOKEN",
    "AWS_SECRET_ACCESS_KEY",
    "ADD . /app",
    "cidr_blocks",
    "/data/source",
    "blindspot-source",
]


def run(parser: str, document: Any) -> Any:
    data = document if isinstance(document, bytes) else json.dumps(document).encode()
    return parse_output(parser, "o.test", data)


@pytest.mark.parametrize(("parser", "name"), STATIC)
def test_a_stored_result_holds_places_and_never_code_or_secrets(parser: str, name: str) -> None:
    result = parse_output(parser, "o.test", (FIXTURES / name).read_bytes())
    stored = result.model_dump_json()
    for text in NEVER:
        assert text not in stored, text
    assert not result.credentials
    assert not any(issue.evidence for issue in result.issues)


@pytest.mark.parametrize(("parser", "name"), STATIC)
def test_every_issue_of_a_static_tool_is_at_a_place_inside_the_code(parser: str, name: str) -> None:
    result = parse_output(parser, "o.test", (FIXTURES / name).read_bytes())
    for issue in result.issues:
        if issue.location is None:
            assert issue.target is None  # TruffleHog's history entry names no file
            continue
        assert not issue.location.path.startswith("/")
        assert ".." not in issue.location.path.split("/")
        assert issue.target == f"{issue.location.path}:{issue.location.line}"


def test_the_tool_that_made_a_result_is_the_one_it_was_run_as() -> None:
    assert parse_output("gitleaks_json", "o.gitleaks", b"[]").tool == "o.gitleaks"


def test_semgrep_keeps_the_rule_and_the_place_and_drops_the_code() -> None:
    result = run(
        "semgrep_json",
        {
            "results": [
                {
                    "check_id": "python.django.security.injection.sql",
                    "path": "/data/source/x/blindspot-source/app/db.py",
                    "start": {"line": 12},
                    "end": {"line": 14},
                    "extra": {
                        "message": "SQL is built from user input",
                        "severity": "ERROR",
                        "lines": "cursor.execute('..' % name)  # the code itself",
                        "metadata": {
                            "cwe": "CWE-89: SQL injection",
                            "owasp": ["A03:2021 - Injection", 5],
                            "confidence": "HIGH",
                        },
                    },
                },
                {"check_id": "no.path", "extra": {}},
                {"path": "a.py", "extra": {}},
                "nonsense",
            ],
            "errors": [{"message": "could not parse"}, {"message": "timed out"}],
        },
    )
    [issue] = result.issues
    assert issue.title == "SQL is built from user input"
    assert issue.severity is Severity.HIGH
    assert issue.confidence.value == "firm"
    assert issue.location == CodeLocation(path="app/db.py", line=12, end_line=14)
    assert issue.tags == ["code", "CWE-89", "A03", "5"]
    assert "the code itself" not in result.model_dump_json()
    assert result.warnings == ["Semgrep could not fully read 2 files or rules"]


def test_semgrep_with_no_message_or_severity_says_what_it_can() -> None:
    [issue] = run(
        "semgrep_json",
        {"results": [{"check_id": "a.b.use-of-md5", "path": "x.py", "start": {"line": "3"}}]},
    ).issues
    assert issue.title == "use of md5"
    assert issue.severity is Severity.MEDIUM
    assert issue.confidence.value == "tentative"
    assert issue.location == CodeLocation(path="x.py", line=3)


@pytest.mark.parametrize(
    ("level", "severity"),
    [("ERROR", Severity.HIGH), ("WARNING", Severity.MEDIUM), ("INFO", Severity.LOW)],
)
def test_semgrep_severities_map_to_ours(level: str, severity: Severity) -> None:
    [issue] = run(
        "semgrep_json",
        {"results": [{"check_id": "r", "path": "a.py", "extra": {"severity": level}}]},
    ).issues
    assert issue.severity is severity


def test_gitleaks_keeps_the_rule_and_the_place_and_never_the_secret() -> None:
    result = run(
        "gitleaks_json",
        [
            {
                "RuleID": "stripe-access-token",
                "Description": "Found a Stripe key.",
                "StartLine": 4,
                "EndLine": 4,
                "File": "/data/source/x/blindspot-source/pay/config.py",
                "Match": "key = SENTINEL-MATCH-VALUE",
                "Secret": "SENTINEL-SECRET-VALUE",
                "Author": "A Person",
                "Email": "person@example.com",
                "Commit": "abc",
            },
            {"RuleID": "x"},
            {"File": "a.py"},
            3,
        ],
    )
    stored = result.model_dump_json()
    for text in ("SENTINEL", "A Person", "person@example.com", "abc"):
        assert text not in stored
    [issue] = result.issues
    assert issue.severity is Severity.HIGH
    assert issue.tags == ["secret", "stripe-access-token"]
    assert issue.location == CodeLocation(path="pay/config.py", line=4)


def test_trufflehog_never_keeps_the_secret_and_tells_a_live_one_from_the_rest() -> None:
    def finding(**extra: Any) -> str:
        return json.dumps(
            {
                "DetectorName": "Stripe",
                "Raw": "SENTINEL-RAW",
                "RawV2": "SENTINEL-RAW2",
                "Redacted": "sk_****",
                "SourceMetadata": {"Data": {"Filesystem": {"file": "a/b.py", "line": 9}}},
            }
            | extra
        )

    result = run(
        "trufflehog_jsonl",
        "\n".join([finding(), finding(Verified=True), finding(DetectorName="")]).encode(),
    )
    stored = result.model_dump_json()
    assert "SENTINEL" not in stored
    assert "sk_" not in stored
    first, live = result.issues
    assert (first.severity, first.confidence.value) == (Severity.HIGH, "firm")
    assert (live.severity, live.confidence.value) == (Severity.CRITICAL, "certain")
    assert "verified" in live.tags
    assert first.location == CodeLocation(path="a/b.py", line=9)


def test_trufflehog_without_a_file_has_no_location() -> None:
    [issue] = run(
        "trufflehog_jsonl",
        json.dumps(
            {"DetectorName": "Slack", "SourceMetadata": {"Data": {"Git": {"commit": "x"}}}}
        ).encode(),
    ).issues
    assert issue.location is None
    [other] = run(
        "trufflehog_jsonl", json.dumps({"DetectorName": "Slack", "SourceMetadata": 1}).encode()
    ).issues
    assert other.location is None


def test_osv_makes_one_issue_for_each_group_of_advisories_with_the_highest_score() -> None:
    result = run(
        "osv_json",
        {
            "results": [
                {
                    "source": {"path": "/data/source/x/blindspot-source/web/package-lock.json"},
                    "packages": [
                        {
                            "package": {"name": "lodash", "version": "4.17.15"},
                            "groups": [
                                {
                                    "ids": ["GHSA-1", "GHSA-2"],
                                    "aliases": ["CVE-2020-1"],
                                    "max_severity": "9.8",
                                },
                                {"ids": ["GHSA-3"], "aliases": [], "max_severity": "n/a"},
                                {"ids": [], "aliases": []},
                            ],
                            "vulnerabilities": [
                                {"id": "GHSA-2", "summary": "Prototype pollution\nmore text"},
                                {"id": "GHSA-3", "details": "Details only. Second sentence."},
                                {"id": "GHSA-9"},
                                "junk",
                            ],
                        },
                        {"package": {"name": "p"}, "groups": [{"ids": ["X"], "max_severity": "5"}]},
                        3,
                    ],
                },
                {"packages": [{"groups": [{"ids": ["Y"]}]}]},
            ]
        },
    )
    top, other, nameless, last = result.issues
    assert top.title == "lodash 4.17.15 has a known vulnerability: CVE-2020-1"
    assert top.severity is Severity.CRITICAL
    assert top.detail == "Prototype pollution"
    assert top.location == CodeLocation(path="web/package-lock.json", line=1)
    assert (other.severity, other.reference, other.detail) == (
        Severity.MEDIUM,
        "GHSA-3",
        "Details only. Second sentence.",
    )
    assert nameless.title == "p has a known vulnerability: X"
    assert nameless.detail is None
    assert last.location is None
    assert last.title == "a package has a known vulnerability: Y"


def test_trivy_keeps_vulnerabilities_secrets_and_failed_checks_only() -> None:
    result = run(
        "trivy_json",
        {
            "SchemaVersion": 2,
            "Results": [
                {
                    "Target": "app/server.py",
                    "Secrets": [
                        {"RuleID": "r1", "Title": "A key", "StartLine": 3, "Match": "SENTINEL"},
                        {"RuleID": "r2", "Severity": "LOW", "StartLine": 4},
                        {"Title": "no rule"},
                    ],
                },
                {
                    "Target": "infra/main.tf",
                    "Misconfigurations": [
                        {
                            "AVDID": "AVD-1",
                            "Status": "FAIL",
                            "Severity": "UNKNOWN",
                            "Description": "d",
                        },
                        {"ID": "X", "Status": "PASS"},
                        {"Status": "FAIL"},
                    ],
                },
                {
                    "Target": "go.mod",
                    "Vulnerabilities": [
                        {"VulnerabilityID": "CVE-1", "Description": "text", "FixedVersion": "2.0"},
                        {"VulnerabilityID": "CVE-2", "Severity": "CRITICAL", "Title": "t"},
                    ],
                },
                "nonsense",
            ],
        },
    )
    assert "SENTINEL" not in result.model_dump_json()
    by = {i.reference: i for i in result.issues}
    assert by["r1"].title == "Secret in the code: A key"
    assert by["r1"].severity is Severity.HIGH
    assert by["r2"].title == "Secret in the code: r2"
    assert by["r2"].severity is Severity.LOW
    assert by["AVD-1"].severity is Severity.INFO
    assert by["AVD-1"].detail == "d"
    assert "X" not in by
    assert by["CVE-1"].detail == "text Fixed in 2.0."
    assert by["CVE-1"].title == "a package has a known vulnerability: CVE-1"
    assert by["CVE-2"].severity is Severity.CRITICAL


def test_syft_lists_packages_as_technologies_without_a_place_that_is_not_in_the_code() -> None:
    result = run(
        "syft_json",
        {
            "artifacts": [
                {
                    "name": "django",
                    "version": "2.2",
                    "type": "python",
                    "locations": [{"path": "/requirements.txt"}],
                },
                {"name": "x", "locations": [{"path": "../../etc/passwd"}]},
                {"name": "y", "locations": []},
                {"version": "1"},
                5,
            ]
        },
    )
    assert [(t.name, t.version, t.category, t.target) for t in result.technologies] == [
        ("django", "2.2", "python", "requirements.txt"),
        ("x", None, None, None),
        ("y", None, None, None),
    ]
    assert not result.issues


def test_grype_maps_its_severities_and_names_the_fix() -> None:
    result = run(
        "grype_json",
        {
            "matches": [
                {
                    "vulnerability": {
                        "id": "CVE-1",
                        "severity": "Critical",
                        "fix": {"versions": ["1.2", "1.3"]},
                    },
                    "artifact": {"name": "a", "version": "1", "locations": [{"path": "/go.mod"}]},
                },
                {
                    "vulnerability": {"id": "CVE-2", "severity": "Negligible", "description": "d"},
                    "artifact": {"locations": []},
                },
                {"vulnerability": {"id": "CVE-3"}},
                "junk",
            ]
        },
    )
    one, two, three = result.issues
    assert one.severity is Severity.CRITICAL
    assert one.detail == "Fixed in 1.2, 1.3."
    assert one.location == CodeLocation(path="go.mod", line=1)
    assert (two.severity, two.detail, two.location) == (Severity.MEDIUM, "d", None)
    assert three.severity is Severity.MEDIUM


def test_checkov_handles_one_report_a_list_of_them_and_a_check_that_has_a_severity() -> None:
    check = {
        "check_id": "CKV_1",
        "check_name": "Ensure x",
        "file_path": "/main.tf",
        "file_line_range": [3, 9],
        "resource": "aws_s3_bucket.a",
        "severity": "HIGH",
        "code_block": [[1, "SENTINEL-CODE"]],
    }
    one = run(
        "checkov_json",
        {
            "check_type": "terraform",
            "results": {"failed_checks": [check, {"check_name": "no id"}, 1]},
        },
    )
    [issue] = one.issues
    assert issue.severity is Severity.HIGH
    assert issue.location == CodeLocation(path="main.tf", line=3, end_line=9)
    assert issue.detail == "In aws_s3_bucket.a."
    assert issue.tags == ["iac", "terraform"]
    assert "SENTINEL" not in one.model_dump_json()
    several = run(
        "checkov_json",
        [
            {
                "check_type": "dockerfile",
                "results": {"failed_checks": [check | {"severity": None, "file_line_range": []}]},
            },
            {"check_type": "kubernetes", "results": {}},
            {"unrelated": True},
        ],
    )
    [only] = several.issues
    assert only.severity is Severity.MEDIUM
    assert only.location == CodeLocation(path="main.tf", line=1)


@pytest.mark.parametrize(
    ("parser", "one"),
    [
        ("semgrep_json", {"results": [{"check_id": "r", "path": "a.py"}] * (MAX_ITEMS + 1)}),
        ("gitleaks_json", [{"RuleID": "r", "File": "a.py"}] * (MAX_ITEMS + 1)),
        ("trufflehog_jsonl", "\n".join(['{"DetectorName": "D"}'] * (MAX_ITEMS + 1))),
        (
            "osv_json",
            {"results": [{"packages": [{"groups": [{"ids": ["A"]}] * (MAX_ITEMS + 1)}]}]},
        ),
        (
            "trivy_json",
            {
                "SchemaVersion": 2,
                "Results": [
                    {"Target": "a", "Vulnerabilities": [{"VulnerabilityID": "V"}] * (MAX_ITEMS + 1)}
                ],
            },
        ),
        ("syft_json", {"artifacts": [{"name": "n"}] * (MAX_ITEMS + 1)}),
        ("grype_json", {"matches": [{"vulnerability": {"id": "V"}}] * (MAX_ITEMS + 1)}),
        (
            "checkov_json",
            {
                "check_type": "t",
                "results": {"failed_checks": [{"check_id": "C"}] * (MAX_ITEMS + 1)},
            },
        ),
    ],
)
def test_a_tool_that_prints_a_million_findings_cannot_fill_the_result(
    parser: str, one: Any
) -> None:
    data = one.encode() if isinstance(one, str) else json.dumps(one).encode()
    result = parse_output(parser, "o.test", data)
    assert result.truncated
    assert len(result.issues) + len(result.technologies) == MAX_ITEMS


def test_a_trufflehog_log_with_nothing_found_is_an_empty_result() -> None:
    assert run("trufflehog_jsonl", b'{"level": "info"}\n{"msg": "done"}').is_empty()


@pytest.mark.parametrize(
    ("score", "severity"),
    [
        (9.8, Severity.CRITICAL),
        ("9.0", Severity.CRITICAL),
        (7, Severity.HIGH),
        ("5.5", Severity.MEDIUM),
        (0.1, Severity.LOW),
        (0, Severity.INFO),
        ("high", None),
        (11, None),
        (-1, None),
        (None, None),
    ],
)
def test_a_cvss_score_stands_for_a_severity(score: object, severity: Severity | None) -> None:
    assert severity_of_score(score) is severity


def test_a_location_is_a_checked_place_in_the_code() -> None:
    assert code_location("/x/blindspot-source/a.py", "7", 9) == CodeLocation(
        path="a.py", line=7, end_line=9
    )
    assert code_location("a.py", 0, 0) == CodeLocation(path="a.py", line=1)
    assert code_location("a.py", 5, 5) == CodeLocation(path="a.py", line=5)
    assert code_location("../a.py") is None
    assert code_location(None) is None
    with pytest.raises(ValueError, match="inside the source code"):
        CodeLocation(path="/etc/passwd", line=1)
    with pytest.raises(ValueError, match="inside the source code"):
        CodeLocation(path="a/../b", line=1)


def test_output_that_is_not_the_tools_is_a_message_not_a_crash() -> None:
    for parser in (
        "semgrep_json",
        "gitleaks_json",
        "osv_json",
        "trivy_json",
        "syft_json",
        "grype_json",
        "checkov_json",
    ):
        with pytest.raises(ParseError):
            parse_output(parser, "o.test", b"banner text, not a report")


def test_osv_takes_the_detail_from_the_advisory_of_the_group_not_another_one() -> None:
    result = run(
        "osv_json",
        {
            "results": [
                {
                    "source": {"path": "go.mod"},
                    "packages": [
                        {
                            "package": {"name": "x", "version": "1"},
                            "groups": [{"ids": ["GHSA-3"], "max_severity": "5"}],
                            "vulnerabilities": [
                                {"id": "GHSA-OTHER", "summary": "Not this one"},
                                {"id": "GHSA-3"},
                                {"id": "GHSA-3", "summary": "This one"},
                            ],
                        }
                    ],
                }
            ]
        },
    )
    assert [issue.detail for issue in result.issues] == ["This one"]
