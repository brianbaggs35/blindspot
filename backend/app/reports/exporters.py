"""Turning a generated version's content into a file. JSON and Markdown are always the complete
data; HTML and PDF are built for a person to read, and follow the report's template: `executive`
is the summary and the findings only, `standard` adds the scope, the method and the appendix of
raw results.
"""

import html as html_lib
import json
import warnings

# Pillow is left out on purpose (see pyproject.toml): the reports hold no images. fpdf2 warns
# about it when first imported, which would only worry whoever reads the server's log.
with warnings.catch_warnings():
    warnings.filterwarnings("ignore", message="Pillow could not be imported")
    from fpdf import FPDF
    from fpdf.enums import XPos, YPos

from app.reports.schemas import FindingSection, ReportContent, ReportMeta, ResultSection

PAGE_MARGIN = 15


def _pdf_text(text: str) -> str:
    """The core Helvetica font only has Latin-1, but a masked secret is written with the
    Unicode bullet `redact()` and `MASK` use, so swap it for an ASCII one first; anything
    else outside Latin-1 falls back to `?` rather than failing the whole export."""
    return text.replace("•", "*").encode("latin-1", "replace").decode("latin-1")


def _cell(pdf: FPDF, height: int, text: str) -> None:
    """A multi_cell that returns the cursor to the left margin, the way `cell` does by
    default — `multi_cell` leaves it at the right margin instead, which starves the next
    line of width."""
    pdf.multi_cell(0, height, _pdf_text(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def to_json(content: ReportContent) -> str:
    return json.dumps(content.model_dump(mode="json"), indent=2)


def _finding_markdown(finding: FindingSection) -> list[str]:
    lines = [
        f"### F-{finding.number}: {finding.title}",
        "",
        f"**Severity:** {finding.severity.value} &nbsp; **Status:** {finding.status} &nbsp; "
        f"**Confidence:** {finding.confidence}",
        "",
    ]
    if finding.target:
        lines += [f"**Target:** {finding.target}", ""]
    if finding.cwe or finding.owasp:
        tags = [*finding.cwe, *([finding.owasp] if finding.owasp else [])]
        lines += [f"**Tags:** {', '.join(tags)}", ""]
    if finding.cve_ids:
        lines += [f"**CVEs:** {', '.join(finding.cve_ids)}", ""]
    if finding.description:
        lines += [finding.description, ""]
    if finding.remediation:
        lines += ["**Remediation**", "", finding.remediation, ""]
    if finding.references:
        lines += ["**References**", *[f"- {one}" for one in finding.references], ""]
    for item in finding.evidence:
        lines += [f"**Evidence — {item.title}** ({item.kind})", ""]
        if item.body:
            lines += ["```", item.body, "```", ""]
    return lines


def _result_markdown(result: ResultSection) -> list[str]:
    head = f"- **{result.title}**"
    if result.top_severity:
        head += f" ({result.top_severity.value})"
    lines = [head]
    lines += [f"  - {line}" for line in result.summary]
    return lines


def to_markdown(content: ReportContent) -> str:
    meta = content.meta
    lines = [f"# {meta.title}", ""]
    lines += [f"Pentest: {meta.pentest_name}" + (f" ({meta.client})" if meta.client else "")]
    lines += [
        f"Generated: {meta.generated_at.isoformat()}"
        + (f" by {meta.generated_by}" if meta.generated_by else "")
    ]
    lines += ["", "## Executive summary", "", meta.summary or "_No summary was written._", ""]
    lines += ["## Scope", ""]
    lines += ["**In scope**", *[f"- {one}" for one in content.scope.in_scope], ""]
    if content.scope.out_of_scope:
        lines += ["**Out of scope**", *[f"- {one}" for one in content.scope.out_of_scope], ""]
    lines += ["## Method", ""]
    lines += [f"{content.method.methodology_name} (v{content.method.methodology_version})", ""]
    lines += [f"- {status}: {count}" for status, count in content.method.counts.items()]
    lines += [""]
    lines += ["## Findings", ""]
    if not content.findings:
        lines += ["_No findings were recorded._", ""]
    for finding in content.findings:
        lines += _finding_markdown(finding)
    lines += ["## Appendix: raw results", ""]
    if not content.results:
        lines += ["_No results were recorded._", ""]
    for result in content.results:
        lines += _result_markdown(result)
    return "\n".join(lines).rstrip() + "\n"


def _esc(text: str) -> str:
    return html_lib.escape(text)


def _finding_html(finding: FindingSection) -> str:
    parts = [
        f"<h3>F-{finding.number}: {_esc(finding.title)}</h3>",
        f"<p><strong>Severity:</strong> {_esc(finding.severity.value)} &middot; "
        f"<strong>Status:</strong> {_esc(finding.status)} &middot; "
        f"<strong>Confidence:</strong> {_esc(finding.confidence)}</p>",
    ]
    if finding.target:
        parts.append(f"<p><strong>Target:</strong> {_esc(finding.target)}</p>")
    if finding.description:
        parts.append(f"<p>{_esc(finding.description)}</p>")
    if finding.remediation:
        parts.append(f"<h4>Remediation</h4><p>{_esc(finding.remediation)}</p>")
    if finding.evidence:
        items = "".join(
            f"<li><strong>{_esc(e.title)}</strong> ({_esc(e.kind)})"
            f"{f'<pre>{_esc(e.body)}</pre>' if e.body else ''}</li>"
            for e in finding.evidence
        )
        parts.append(f"<h4>Evidence</h4><ul>{items}</ul>")
    return "".join(parts)


def to_html(content: ReportContent) -> str:
    meta = content.meta
    body = [
        f"<h1>{_esc(meta.title)}</h1>",
        f"<p>Pentest: {_esc(meta.pentest_name)}"
        f"{f' ({_esc(meta.client)})' if meta.client else ''}</p>",
        f"<p>Generated: {_esc(meta.generated_at.isoformat())}"
        f"{f' by {_esc(meta.generated_by)}' if meta.generated_by else ''}</p>",
        "<h2>Executive summary</h2>",
        f"<p>{_esc(meta.summary) if meta.summary else 'No summary was written.'}</p>",
    ]
    if meta.template == "standard":
        in_scope = "".join(f"<li>{_esc(one)}</li>" for one in content.scope.in_scope)
        body += ["<h2>Scope</h2>", f"<ul>{in_scope}</ul>"]
        counts = "".join(
            f"<li>{_esc(status)}: {count}</li>" for status, count in content.method.counts.items()
        )
        body += [
            "<h2>Method</h2>",
            f"<p>{_esc(content.method.methodology_name)} "
            f"(v{content.method.methodology_version})</p>",
            f"<ul>{counts}</ul>",
        ]
    body += ["<h2>Findings</h2>"]
    body += [_finding_html(f) for f in content.findings] or ["<p>No findings were recorded.</p>"]
    if meta.template == "standard":
        results = "".join(
            f"<li><strong>{_esc(r.title)}</strong>"
            f"{f' ({_esc(r.top_severity.value)})' if r.top_severity else ''}"
            f"<ul>{''.join(f'<li>{_esc(line)}</li>' for line in r.summary)}</ul></li>"
            for r in content.results
        )
        body += ["<h2>Appendix: raw results</h2>", f"<ul>{results}</ul>"]
    return (
        '<!doctype html><html><head><meta charset="utf-8">'
        f"<title>{_esc(meta.title)}</title></head><body>{''.join(body)}</body></html>"
    )


def _pdf_heading(pdf: FPDF, text: str, size: int = 14) -> None:
    pdf.set_font("Helvetica", "B", size)
    _cell(pdf, 8, text)
    pdf.set_font("Helvetica", size=10)
    pdf.ln(1)


def _pdf_finding(pdf: FPDF, finding: FindingSection, *, full: bool) -> None:
    _pdf_heading(pdf, f"F-{finding.number}: {finding.title}", size=12)
    _cell(pdf, 6, f"Severity: {finding.severity.value}  Status: {finding.status}")
    if not full:
        pdf.ln(2)
        return
    if finding.target:
        _cell(pdf, 6, f"Target: {finding.target}")
    if finding.description:
        _cell(pdf, 6, finding.description)
    if finding.remediation:
        pdf.set_font("Helvetica", "B", 10)
        _cell(pdf, 6, "Remediation")
        pdf.set_font("Helvetica", size=10)
        _cell(pdf, 6, finding.remediation)
    for item in finding.evidence:
        pdf.set_font("Helvetica", "I", 10)
        _cell(pdf, 6, f"Evidence: {item.title} ({item.kind})")
        pdf.set_font("Helvetica", size=10)
        if item.body:
            _cell(pdf, 6, item.body)
    pdf.ln(2)


def _pdf_cover(pdf: FPDF, meta: ReportMeta) -> None:
    _pdf_heading(pdf, meta.title, size=18)
    pentest_line = f"Pentest: {meta.pentest_name}" + (f" ({meta.client})" if meta.client else "")
    _cell(pdf, 6, pentest_line)
    _cell(
        pdf,
        6,
        f"Generated: {meta.generated_at.isoformat()}"
        + (f" by {meta.generated_by}" if meta.generated_by else ""),
    )
    pdf.ln(2)
    _pdf_heading(pdf, "Executive summary")
    _cell(pdf, 6, meta.summary or "No summary was written.")
    pdf.ln(2)


def _pdf_scope_and_method(pdf: FPDF, content: ReportContent) -> None:
    _pdf_heading(pdf, "Scope")
    _cell(pdf, 6, "\n".join(content.scope.in_scope) or "Nothing was listed.")
    pdf.ln(2)
    _pdf_heading(pdf, "Method")
    _cell(pdf, 6, f"{content.method.methodology_name} (v{content.method.methodology_version})")
    _cell(
        pdf, 6, "\n".join(f"{status}: {count}" for status, count in content.method.counts.items())
    )
    pdf.ln(2)


def _pdf_findings(pdf: FPDF, content: ReportContent, *, full: bool) -> None:
    _pdf_heading(pdf, "Findings")
    if not content.findings:
        _cell(pdf, 6, "No findings were recorded.")
    for finding in content.findings:
        _pdf_finding(pdf, finding, full=full)


def _pdf_appendix(pdf: FPDF, content: ReportContent) -> None:
    _pdf_heading(pdf, "Appendix: raw results")
    if not content.results:
        _cell(pdf, 6, "No results were recorded.")
    for result in content.results:
        line = result.title + (f" ({result.top_severity.value})" if result.top_severity else "")
        _cell(pdf, 6, line)
        for one in result.summary:
            _cell(pdf, 6, f"- {one}")


def to_pdf(content: ReportContent) -> bytes:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=PAGE_MARGIN)
    pdf.set_margins(PAGE_MARGIN, PAGE_MARGIN, PAGE_MARGIN)
    pdf.add_page()
    _pdf_cover(pdf, content.meta)
    full = content.meta.template == "standard"
    if full:
        _pdf_scope_and_method(pdf, content)
    _pdf_findings(pdf, content, full=full)
    if full:
        _pdf_appendix(pdf, content)
    return bytes(pdf.output())


def export(content: ReportContent, format_: str) -> tuple[bytes, str]:
    """The exported bytes and their media type."""
    if format_ == "markdown":
        return to_markdown(content).encode(), "text/markdown"
    if format_ == "html":
        return to_html(content).encode(), "text/html"
    if format_ == "pdf":
        return to_pdf(content), "application/pdf"
    return to_json(content).encode(), "application/json"
