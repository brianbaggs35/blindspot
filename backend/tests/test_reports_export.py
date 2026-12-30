"""The exports themselves: every part of a version's content that a reader should see is in the
file, and a part that is empty says so instead of disappearing."""

from typing import Any

import pytest

from app.reports.exporters import export
from app.reports.schemas import ReportContent

FINDING: dict[str, Any] = {
    "number": 1,
    "title": "Old TLS",
    "severity": "high",
    "confidence": "confirmed",
    "status": "open",
    "target": "https://app.example.com",
    "category": "WSTG-CRYP",
    "cvss31_score": None,
    "cvss4_score": None,
    "cwe": ["CWE-327"],
    "owasp": "A02:2021",
    "description": "TLS 1.0 is accepted.",
    "remediation": "Turn TLS 1.0 off.",
    "references": ["https://example.com/tls"],
    "cve_ids": ["CVE-2011-3389"],
    "evidence": [
        {"kind": "note", "title": "Handshake", "body": "TLSv1 accepted", "sealed": False},
        {"kind": "file", "title": "Capture", "body": None, "sealed": True},
    ],
}

BARE: dict[str, Any] = FINDING | {
    "target": "",
    "cwe": [],
    "owasp": None,
    "description": "",
    "remediation": "",
    "references": [],
    "cve_ids": [],
    "evidence": [],
}


def result(title: str, severity: str | None) -> dict[str, Any]:
    return {
        "title": title,
        "tool_id": None,
        "status": "succeeded",
        "top_severity": severity,
        "issue_count": 1,
        "ran_at": "2026-01-02T03:04:05Z",
        "summary": ["One line of what was seen."],
    }


def content(*, full: bool = True, template: str = "standard") -> ReportContent:
    """A version with everything filled in, or with everything that may be empty left empty."""
    return ReportContent.model_validate(
        {
            "meta": {
                "title": "Spring report",
                "template": template,
                "summary": "All is not well." if full else "",
                "pentest_name": "Shop",
                "client": "Acme" if full else None,
                "box": "black",
                "status": "running",
                "number": 1,
                "generated_at": "2026-01-02T03:04:05Z",
                "generated_by": "Ada" if full else None,
            },
            "scope": {
                "in_scope": ["app.example.com"] if full else [],
                "out_of_scope": ["admin.example.com"] if full else [],
                "excluded_paths": [],
                "methods": [],
            },
            "rules": {
                "max_risk": "active",
                "allow_destructive": False,
                "requests_per_second": 5,
                "stop_on_first_critical": False,
                "notes": "",
            },
            "method": {
                "methodology_name": "WSTG",
                "methodology_version": 1,
                "total": 1,
                "counts": {"passed": 1},
                "categories": [],
            },
            "findings": [FINDING, BARE] if full else [],
            "results": [result("Scan", "low"), result("Lookup", None)] if full else [],
        }
    )


def text(report: ReportContent, format_: str) -> str:
    return export(report, format_)[0].decode()


@pytest.mark.parametrize(
    "expected",
    [
        "Pentest: Shop (Acme)",
        "by Ada",
        "**Out of scope**",
        "**Target:** https://app.example.com",
        "**Tags:** CWE-327, A02:2021",
        "**CVEs:** CVE-2011-3389",
        "TLS 1.0 is accepted.",
        "**Remediation**",
        "**References**",
        "**Evidence — Handshake** (note)",
        "TLSv1 accepted",
        "**Evidence — Capture** (file)",
        "- **Scan** (low)",
        "- **Lookup**\n",
    ],
)
def test_markdown_holds_every_part_that_is_filled_in(expected: str) -> None:
    assert expected in text(content(), "markdown")


@pytest.mark.parametrize(
    "expected",
    [
        "Pentest: Shop\n",
        "_No summary was written._",
        "_No findings were recorded._",
        "_No results were recorded._",
    ],
)
def test_markdown_says_when_a_part_is_empty(expected: str) -> None:
    assert expected in text(content(full=False), "markdown")


def test_markdown_leaves_out_the_heading_for_nothing_out_of_scope() -> None:
    assert "Out of scope" not in text(content(full=False), "markdown")


@pytest.mark.parametrize(
    "expected",
    [
        "Pentest: Shop (Acme)",
        "by Ada",
        "<strong>Target:</strong> https://app.example.com",
        "<p>TLS 1.0 is accepted.</p>",
        "<h4>Remediation</h4>",
        "<pre>TLSv1 accepted</pre>",
        "<strong>Capture</strong> (file)</li>",
        "<strong>Scan</strong> (low)",
        "<strong>Lookup</strong><ul>",
    ],
)
def test_html_holds_every_part_that_is_filled_in(expected: str) -> None:
    assert expected in text(content(), "html")


@pytest.mark.parametrize(
    "expected", ["No summary was written.", "No findings were recorded.", "<p>Pentest: Shop</p>"]
)
def test_html_says_when_a_part_is_empty(expected: str) -> None:
    assert expected in text(content(full=False), "html")


@pytest.mark.parametrize("full", [True, False])
@pytest.mark.parametrize("template", ["standard", "executive"])
def test_a_pdf_is_made_whatever_is_filled_in(full: bool, template: str) -> None:
    data, media_type = export(content(full=full, template=template), "pdf")
    assert (data[:5], media_type) == (b"%PDF-", "application/pdf")
