"""Parsers: a tool's raw output in, the one `ToolResult` out (see `schema.py`).

`parse_output` is what the runner calls, with the parser names a manifest lists. A parser that
fails never takes the run down: the failure is a `ParseError` with a message that is safe to show,
and the raw output is kept for a person to read.
"""

from app.tools.parsers.base import ParseError, Parser
from app.tools.parsers.checkov import parse_checkov_json
from app.tools.parsers.commix import parse_commix_text
from app.tools.parsers.dalfox import parse_dalfox_json
from app.tools.parsers.ffuf import parse_ffuf_json
from app.tools.parsers.gitleaks import parse_gitleaks_json
from app.tools.parsers.graphw00f import parse_graphw00f_csv
from app.tools.parsers.grype import parse_grype_json
from app.tools.parsers.httpx import parse_httpx_jsonl
from app.tools.parsers.nikto import parse_nikto_csv
from app.tools.parsers.nmap import parse_nmap_xml
from app.tools.parsers.nuclei import parse_nuclei_jsonl
from app.tools.parsers.osv import parse_osv_json
from app.tools.parsers.retire import parse_retire_json
from app.tools.parsers.schema import ToolResult
from app.tools.parsers.schemathesis import parse_schemathesis_json
from app.tools.parsers.semgrep import parse_semgrep_json
from app.tools.parsers.sqlmap import parse_sqlmap_text
from app.tools.parsers.sstimap import parse_sstimap_text
from app.tools.parsers.syft import parse_syft_json
from app.tools.parsers.testssl import parse_testssl_json
from app.tools.parsers.theharvester import parse_theharvester_text
from app.tools.parsers.trivy import parse_trivy_json
from app.tools.parsers.trufflehog import parse_trufflehog_jsonl
from app.tools.parsers.wafw00f import parse_wafw00f_json
from app.tools.parsers.wapiti import parse_wapiti_json
from app.tools.parsers.whatweb import parse_whatweb_json
from app.tools.parsers.zap import parse_zap_json, parse_zap_xml

PARSERS: dict[str, Parser] = {
    "nmap_xml": parse_nmap_xml,
    "ffuf_json": parse_ffuf_json,
    "whatweb_json": parse_whatweb_json,
    "wafw00f_json": parse_wafw00f_json,
    "nikto_csv": parse_nikto_csv,
    "testssl_json": parse_testssl_json,
    "nuclei_jsonl": parse_nuclei_jsonl,
    "httpx_jsonl": parse_httpx_jsonl,
    "wapiti_json": parse_wapiti_json,
    "zap_json": parse_zap_json,
    "zap_xml": parse_zap_xml,
    "semgrep_json": parse_semgrep_json,
    "gitleaks_json": parse_gitleaks_json,
    "trufflehog_jsonl": parse_trufflehog_jsonl,
    "osv_json": parse_osv_json,
    "trivy_json": parse_trivy_json,
    "syft_json": parse_syft_json,
    "grype_json": parse_grype_json,
    "checkov_json": parse_checkov_json,
    "sqlmap_text": parse_sqlmap_text,
    "dalfox_json": parse_dalfox_json,
    "retire_json": parse_retire_json,
    "graphw00f_csv": parse_graphw00f_csv,
    "schemathesis_json": parse_schemathesis_json,
    "commix_text": parse_commix_text,
    "sstimap_text": parse_sstimap_text,
    "theharvester_text": parse_theharvester_text,
}


def parse_output(parser: str, tool_id: str, data: bytes) -> ToolResult:
    """The result a parser makes from a tool's output, recorded as the tool's own."""
    function = PARSERS.get(parser)
    if function is None:
        raise ParseError(f"There is no parser called {parser}")
    return function(data).model_copy(update={"tool": tool_id})


__all__ = ["PARSERS", "ParseError", "ToolResult", "parse_output"]
