"""OWASP ZAP's reports: the XML its command line prints, and the JSON of the `traditional-json`
template, which has the same fields.

The report has one entry per site, each with its alerts. An alert has a risk code (0 information,
1 low, 2 medium, 3 high), a confidence (0 false positive, 1 low, 2 medium, 3 high, 4 confirmed by a
person), a description written as HTML, and the instances where it was seen (address, method,
parameter, the attack sent and the evidence). An alert ZAP itself marked as a false positive is
left out. HTML in the text is removed: only plain text is kept.
"""

import html
import re
from collections.abc import Iterable

from app.tools.parsers.base import (
    Collector,
    JsonObject,
    ParseError,
    as_list,
    as_object,
    check_size,
    clip,
    json_object_among_text,
    number,
    text_of,
)
from app.tools.parsers.schema import Confidence, Issue, Severity, ToolResult
from app.tools.parsers.xmlsafe import Element, parse_xml

_RISKS = (Severity.INFO, Severity.LOW, Severity.MEDIUM, Severity.HIGH)
_CONFIDENCE = {
    1: Confidence.TENTATIVE,
    2: Confidence.FIRM,
    3: Confidence.FIRM,
    4: Confidence.CERTAIN,
}
_TAGS = re.compile(r"<[^>]*>")
_SPACES = re.compile(r"\s+")


def _plain(value: object, limit: int) -> str | None:
    """Text from a field that holds HTML: no tags, entities decoded, white space made single."""
    if not isinstance(value, str):
        return None
    text = _SPACES.sub(" ", html.unescape(_TAGS.sub(" ", value))).strip()
    return text[:limit] if text else None


def _reference(alert: JsonObject) -> str | None:
    cwe = number(alert.get("cweid"))
    if cwe is not None and cwe > 0:
        return f"CWE-{cwe}"
    plugin = clip(alert.get("pluginid"), 20)
    return f"ZAP-{plugin}" if plugin else None


def _instances(alert: JsonObject) -> list[JsonObject]:
    return [one for item in as_list(alert.get("instances")) or [] if (one := as_object(item))]


def _issue(alert: JsonObject) -> Issue | None:
    confidence = number(alert.get("confidence"))
    if confidence == 0:
        return None  # ZAP marked it as a false positive
    risk = number(alert.get("riskcode"))
    instances = _instances(alert)
    first = instances[0] if instances else {}
    uri = clip(first.get("uri"), 250)
    parameter = clip(first.get("param"), 60)
    where = f"{clip(first.get('method'), 10) or 'GET'} {uri}" if uri else None
    count = number(alert.get("count")) or len(instances)
    description = _plain(alert.get("desc"), 900) or ""
    more = f" Seen {count} times." if count > 1 else ""
    return Issue(
        title=clip(alert.get("name") or alert.get("alert"), 200) or "ZAP alert",
        severity=_RISKS[max(0, min(risk if risk is not None else 1, len(_RISKS) - 1))],
        confidence=_CONFIDENCE.get(confidence if confidence is not None else 2, Confidence.FIRM),
        target=f"{where} (parameter {parameter})" if where and parameter else where,
        detail=f"{description}{more}".strip() or None,
        reference=_reference(alert),
        evidence=clip(first.get("evidence") or first.get("attack"), 500),
        tags=[
            tag
            for tag in [
                _label("plugin", alert.get("pluginid")),
                _label("wasc", alert.get("wascid")),
            ]
            if tag
        ],
    )


def _label(name: str, value: object) -> str | None:
    text = clip(value, 20)
    return f"{name}:{text}" if text and text != "-1" else None


def _result(parser: str, alerts: Iterable[JsonObject]) -> ToolResult:
    """Every alert of every site as one issue."""
    found = Collector()
    issues: list[Issue] = []
    for alert in alerts:
        issue = _issue(alert)
        if issue is not None and not found.add(issues, issue):
            break
    return ToolResult(
        tool="o.zap",
        parser=parser,
        issues=issues,
        truncated=found.truncated,
        warnings=found.warnings,
    )


def parse_zap_json(data: bytes) -> ToolResult:
    report = json_object_among_text(text_of(data), "@programName", "site")
    sites = as_list(report.get("site")) if report is not None else None
    if report is None or sites is None:
        raise ParseError("The output is not a ZAP report")
    return _result(
        "zap_json",
        (
            alert
            for site in sites
            for item in as_list((as_object(site) or {}).get("alerts")) or []
            if (alert := as_object(item)) is not None
        ),
    )


def _fields(element: Element) -> JsonObject:
    """The plain fields of an element, by name."""
    return {str(child.tag): child.text or "" for child in element if len(child) == 0}


def _xml_alert(item: Element) -> JsonObject:
    instances = [_fields(one) for one in item.iterfind("instances/instance")]
    return {**_fields(item), "instances": instances}


def parse_zap_xml(data: bytes) -> ToolResult:
    """The report among ZAP's own log lines."""
    check_size(data)
    start = data.find(b"<OWASPZAPReport")
    end = data.rfind(b"</OWASPZAPReport>")
    if start < 0 or end < start:
        raise ParseError("The output is not a ZAP report")
    root = parse_xml(data[start : end + len(b"</OWASPZAPReport>")])
    return _result("zap_xml", (_xml_alert(one) for one in root.iterfind("site/alerts/alertitem")))
