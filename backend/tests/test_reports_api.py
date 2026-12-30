"""Reports: writing a title and a summary, generating numbered versions that freeze the
pentest's scope, method, findings and raw results, previewing a version, exporting it as JSON,
Markdown, HTML or PDF, and making sure nothing secret ever leaves in any of the four."""

from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from tests.conftest import add_account, another_browser
from tests.pentest_helpers import make

from app.db.events import connection_string
from app.reports import service as reports_service
from app.tools.parsers import PARSERS, ToolResult
from app.tools.parsers.schema import Credential

SEALED_SECRET = "the-sealed-value-must-never-leave"
BEARER_LINE = "Authorization: Bearer abcdefghij0123456789"
CREDENTIAL_SECRET = "hunter2-very-secret"
INFO_01 = "WSTG-INFO-01"


def url(made: dict[str, Any], tail: str = "") -> str:
    return f"/api/pentests/{made['id']}/reports{tail}"


def write(admin: TestClient, made: dict[str, Any], **changes: Any) -> dict[str, Any]:
    document = {"title": "Autumn pentest report"} | changes
    answer = admin.post(url(made), json=document)
    assert answer.status_code == 201, answer.text
    return answer.json()


def finding(admin: TestClient, made: dict[str, Any], **changes: Any) -> dict[str, Any]:
    document = {"title": "No HSTS", "severity": "low"} | changes
    answer = admin.post(f"/api/pentests/{made['id']}/findings", json=document)
    assert answer.status_code == 201, answer.text
    return answer.json()


def add_evidence(
    admin: TestClient, made: dict[str, Any], found: dict[str, Any], **changes: Any
) -> dict[str, Any]:
    document = {"kind": "note", "title": "Note", "body": "Server: nginx"} | changes
    answer = admin.post(
        f"/api/pentests/{made['id']}/findings/{found['id']}/evidence", json=document
    )
    assert answer.status_code == 201, answer.text
    return answer.json()


@pytest.fixture
def with_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    """A parser that finds a credential, so a result can hold a secret that must stay sealed."""

    def parse(_data: bytes) -> ToolResult:
        return ToolResult(
            tool="x",
            parser="leaky",
            credentials=[
                Credential(target="10.0.0.5:22", username="root", secret=CREDENTIAL_SECRET)  # pyright: ignore[reportArgumentType]
            ],
        )

    monkeypatch.setitem(PARSERS, "leaky", parse)


def import_result(admin: TestClient, made: dict[str, Any], **changes: Any) -> dict[str, Any]:
    document = {"parser": "leaky", "content": "whatever"} | changes
    answer = admin.post(f"/api/pentests/{made['id']}/results/import", json=document)
    assert answer.status_code == 201, answer.text
    return answer.json()


def generate(admin: TestClient, report: dict[str, Any]) -> dict[str, Any]:
    answer = admin.post(f"/api/reports/{report['id']}/versions")
    assert answer.status_code == 201, answer.text
    return answer.json()


def preview(admin: TestClient, report: dict[str, Any], number: int) -> dict[str, Any]:
    answer = admin.get(f"/api/reports/{report['id']}/versions/{number}")
    assert answer.status_code == 200, answer.text
    return answer.json()


def exported(admin: TestClient, report: dict[str, Any], number: int, format_: str) -> Any:
    answer = admin.get(
        f"/api/reports/{report['id']}/versions/{number}/export", params={"format": format_}
    )
    assert answer.status_code == 200, answer.text
    return answer


def link_cve(database_url: str, finding_id: str, cve_id: str) -> None:
    with psycopg.connect(connection_string(database_url), autocommit=True) as connection:
        connection.execute(
            "INSERT INTO finding_cve (finding_id, cve_id) VALUES (%s, %s)", (finding_id, cve_id)
        )


def test_a_report_is_created_listed_read_changed_and_deleted(admin: TestClient) -> None:
    made = make(admin)
    report = write(admin, made, template="executive", summary="Draft summary")
    assert (report["title"], report["template"], report["summary"]) == (
        "Autumn pentest report",
        "executive",
        "Draft summary",
    )
    assert report["versions"] == []
    assert [one["id"] for one in admin.get(url(made)).json()] == [report["id"]]

    got = admin.get(f"/api/reports/{report['id']}").json()
    assert got["id"] == report["id"]

    changed = admin.patch(f"/api/reports/{report['id']}", json={"title": "Final report"}).json()
    assert changed["title"] == "Final report"

    assert admin.delete(f"/api/reports/{report['id']}").status_code == 204
    assert admin.get(url(made)).json() == []
    assert admin.get(f"/api/reports/{report['id']}").status_code == 404


def test_only_an_administrator_can_write_a_report(admin: TestClient) -> None:
    made = make(admin)
    report = write(admin, made)
    add_account(admin, "vera", role="viewer")
    viewer = another_browser(admin, "vera")

    assert viewer.get(url(made)).status_code == 200
    assert viewer.get(f"/api/reports/{report['id']}").status_code == 200
    assert viewer.post(url(made), json={"title": "x"}).status_code == 403
    assert viewer.patch(f"/api/reports/{report['id']}", json={"title": "x"}).status_code == 403
    assert viewer.delete(f"/api/reports/{report['id']}").status_code == 403
    assert viewer.post(f"/api/reports/{report['id']}/versions").status_code == 403


def test_generating_a_version_freezes_scope_method_findings_and_results(
    admin: TestClient, with_secret: None
) -> None:
    made = make(admin)
    finding(admin, made, title="Reflected XSS", test_ids=[INFO_01])
    import_result(admin, made, title="Credential scan")
    put = admin.put(f"/api/pentests/{made['id']}/checklist/{INFO_01}", json={"status": "passed"})
    assert put.status_code == 200, put.text

    report = write(admin, made)
    generated = generate(admin, report)
    assert (generated["versions"][0]["number"], generated["versions"][0]["generated_by"]) == (
        1,
        "admin",
    )

    content = preview(admin, report, 1)
    assert content["meta"]["pentest_name"] == made["name"]
    assert content["scope"]["in_scope"]
    assert content["method"]["counts"]["passed"] == 1
    assert [f["title"] for f in content["findings"]] == ["Reflected XSS"]
    assert content["results"][0]["title"] == "Credential scan"
    assert content["results"][0]["summary"] == ["1 credential found (kept sealed)."]


def test_a_later_change_does_not_alter_an_earlier_version(admin: TestClient) -> None:
    made = make(admin)
    finding(admin, made, title="First finding")
    report = write(admin, made)
    generate(admin, report)
    first = preview(admin, report, 1)
    assert [f["title"] for f in first["findings"]] == ["First finding"]

    finding(admin, made, title="Second finding")
    admin.patch(f"/api/reports/{report['id']}", json={"summary": "Updated"})
    generate(admin, report)
    second = preview(admin, report, 2)
    assert [f["title"] for f in second["findings"]] == ["First finding", "Second finding"]

    still_first = preview(admin, report, 1)
    assert [f["title"] for f in still_first["findings"]] == ["First finding"]
    assert still_first["meta"]["summary"] != second["meta"]["summary"]


def test_secrets_never_leave_in_any_export_format(
    admin: TestClient, with_secret: None, database_url: str
) -> None:
    made = make(admin)
    found = finding(admin, made, title="Leaky header", description="See evidence")
    add_evidence(admin, made, found, title="Sealed note", body=SEALED_SECRET, sealed=True)
    add_evidence(admin, made, found, title="Header dump", body=BEARER_LINE, sealed=False)
    link_cve(database_url, found["id"], "CVE-2024-0001")
    import_result(admin, made)

    report = write(admin, made)
    generate(admin, report)

    for format_ in ("json", "markdown", "html", "pdf"):
        response = exported(admin, report, 1, format_)
        body = response.content
        assert SEALED_SECRET.encode() not in body
        assert CREDENTIAL_SECRET.encode() not in body
        assert BEARER_LINE.encode() not in body
        assert b"abcdefghij0123456789" not in body


def test_the_template_changes_what_a_rendered_export_includes(admin: TestClient) -> None:
    made = make(admin)
    finding(admin, made, title="Only finding")

    standard = write(admin, made, template="standard")
    generate(admin, standard)
    full_html = exported(admin, standard, 1, "html").text
    assert "Scope" in full_html

    executive = write(admin, made, template="executive")
    generate(admin, executive)
    short_html = exported(admin, executive, 1, "html").text
    assert "Scope" not in short_html
    assert "Only finding" in short_html


def test_a_report_can_change_its_template(admin: TestClient) -> None:
    made = make(admin)
    report = write(admin, made, template="standard")
    changed = admin.patch(f"/api/reports/{report['id']}", json={"template": "executive"})
    assert changed.json()["template"] == "executive"


def test_a_result_without_credentials_is_summarised_without_counting_any(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(PARSERS, "quiet", lambda _data: ToolResult(tool="x", parser="quiet"))
    made = make(admin)
    import_result(admin, made, parser="quiet")
    report = write(admin, made)
    generate(admin, report)
    assert "credential" not in exported(admin, report, 1, "markdown").text


def test_an_export_names_its_file_and_its_media_type(admin: TestClient) -> None:
    made = make(admin)
    finding(admin, made, title="Only finding")
    report = write(admin, made)
    generate(admin, report)
    pdf = exported(admin, report, 1, "pdf")
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content[:4] == b"%PDF"
    assert f"report-{report['id']}-v1.pdf" in pdf.headers["content-disposition"]
    md = exported(admin, report, 1, "markdown")
    assert md.headers["content-type"].startswith("text/markdown")
    assert f"report-{report['id']}-v1.md" in md.headers["content-disposition"]


def test_a_report_a_pentest_or_a_version_that_does_not_exist_is_not_found(
    admin: TestClient,
) -> None:
    made = make(admin)
    report = write(admin, made)
    ghost = "00000000-0000-7000-8000-000000000000"
    assert admin.get(f"/api/reports/{ghost}").status_code == 404
    assert admin.get(f"/api/pentests/{ghost}/reports").status_code == 404
    assert admin.get(f"/api/reports/{report['id']}/versions/1").status_code == 404
    assert admin.post(f"/api/pentests/{ghost}/reports", json={"title": "x"}).status_code == 404


def test_a_pentest_keeps_at_most_so_many_reports(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = make(admin)
    monkeypatch.setattr(reports_service, "MAX_REPORTS_PER_PENTEST", 1)
    write(admin, made)
    refused = admin.post(url(made), json={"title": "Second"})
    assert (refused.status_code, refused.json()["code"]) == (409, "too_many_reports")


def test_a_report_keeps_at_most_so_many_versions(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = make(admin)
    report = write(admin, made)
    generate(admin, report)
    monkeypatch.setattr(reports_service, "MAX_VERSIONS_PER_REPORT", 1)
    refused = admin.post(f"/api/reports/{report['id']}/versions")
    assert (refused.status_code, refused.json()["code"]) == (409, "too_many_versions")


def test_an_archived_or_trashed_pentest_cannot_gain_a_report_or_a_version(
    admin: TestClient,
) -> None:
    made = make(admin)
    report = write(admin, made)
    assert admin.post(f"/api/pentests/{made['id']}/archive").status_code == 200
    assert admin.post(url(made), json={"title": "x"}).status_code == 409
    assert admin.post(f"/api/reports/{report['id']}/versions").status_code == 409
