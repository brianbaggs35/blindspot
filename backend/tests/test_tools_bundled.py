"""The tool pack that ships in the app: every manifest is sound, safe and wired to real code."""

from typing import Any

import pytest
import yaml

from app.tools.analyzers import HANDLERS
from app.tools.argv import build_call
from app.tools.manifest import Capability, Manifest, Tier, ToolRisk
from app.tools.parsers import PARSERS
from app.tools.registry import BUNDLED, bundled_tools

TOOLS = {tool.manifest.id: tool.manifest for tool in bundled_tools()}

# One valid request for each tool.
EXAMPLES: dict[str, dict[str, Any]] = {
    "c.nmap": {"targets": ["10.0.0.5", "app.example.com"], "scan": "syn", "rate": 100},
    "c.sqlmap": {"url": "https://app.example.com/item?id=1", "parameter": "id", "data": "a=1"},
    "c.nuclei": {"url": "https://app.example.com/", "min_severity": "high"},
    "p.ffuf": {"url": "https://app.example.com/FUZZ", "wordlist": "common.txt"},
    "p.testssl": {"target": "app.example.com:443"},
    "p.waf": {"url": "https://app.example.com/"},
    "o.whatweb": {"url": "https://app.example.com/", "aggression": 3},
    "o.nikto": {"url": "https://app.example.com/"},
    "o.wapiti": {"url": "https://app.example.com/", "scope": "domain", "max_scan_time": 120},
    "o.zap": {"url": "https://app.example.com/"},
    "o.semgrep": {"path": "src", "ruleset": "p/owasp-top-ten"},
    "o.gitleaks": {"path": "."},
    "o.trufflehog": {"path": "config"},
    "o.osv": {"path": "."},
    "o.trivy": {"path": ".github/workflows"},
    "o.syft": {"path": "."},
    "o.grype": {"path": "."},
    "o.checkov": {"path": "infra"},
    "p.pd": {"url": "https://app.example.com/"},
    "b.headers": {"url": "https://app.example.com/"},
    "b.jwt": {"token": "aaa.bbb.ccc"},
    "b.wellknown": {"url": "https://app.example.com/"},
    "b.spider": {"url": "https://app.example.com/", "max_pages": 10},
    "b.entropy": {"url": "https://app.example.com/", "cookie": "PHPSESSID", "samples": 5},
    "b.http": {"url": "https://app.example.com/"},
    "b.dns": {"domain": "app.example.com", "zone_transfer": True},
    "b.tls": {"target": "app.example.com:443"},
    "b.params": {"url": "https://app.example.com/", "mode": "paths", "max_requests": 50},
    "b.browser": {"url": "https://app.example.com/"},
    "b.saml": {"response": "<samlp:Response></samlp:Response>"},
    "b.oidc": {"url": "https://login.example.com/"},
    "b.webauthn": {"options": '{"challenge": "abc"}'},
    "b.session": {"url": "https://app.example.com/"},
    "b.csrf": {"url": "https://app.example.com/"},
    "b.cache": {"url": "https://app.example.com/"},
    "b.race": {"url": "https://app.example.com/buy", "method": "POST", "count": 10, "expected": 1},
    "b.inject": {"url": "https://app.example.com/search?q=a", "parameter": "q"},
    "b.upload": {"url": "https://app.example.com/upload", "field": "file"},
    "b.graphql": {"url": "https://app.example.com/graphql"},
    "b.grpc": {"url": "https://api.example.com/"},
    "b.websocket": {"url": "https://app.example.com/ws", "kind": "websocket"},
    "b.smuggle": {"url": "https://app.example.com/"},
    "b.oracle": {
        "url": "https://app.example.com/profile",
        "parameter": "token",
        "value": "a" * 32,
    },
    "b.redos": {"pattern": "^(a+)+$"},
    "b.jsstatic": {"url": "https://app.example.com/app.js"},
    "b.wasm": {"url": "https://app.example.com/app.wasm"},
    "b.oast": {"url": "https://app.example.com/", "callback": "abc123.oast.fun"},
    "p.dalfox": {"url": "https://app.example.com/search?q=1"},
    "p.commix": {"url": "https://app.example.com/ping?host=1"},
    "p.sstimap": {"url": "https://app.example.com/hello?name=1"},
    "p.schemathesis": {
        "schema": "https://app.example.com/openapi.json",
        "url": "https://app.example.com/",
    },
    "p.graphql": {"url": "https://app.example.com/graphql"},
    "p.osint": {"domain": "app.example.com", "source": "crtsh"},
    "p.retire": {"path": "src"},
}


# The tools that read the imported source code, and nothing else.
STATIC_TOOLS = (
    "o.semgrep",
    "o.gitleaks",
    "o.trufflehog",
    "o.osv",
    "o.trivy",
    "o.syft",
    "o.grype",
    "o.checkov",
    "p.retire",
)
# The engines with an "o." id that come in the image too.
SHIPPED_ENGINES = ("o.whatweb", "o.wapiti")


SOURCE_ROOT = "/data/source/3f6c/blindspot-source"


def test_the_core_pack_is_there() -> None:
    assert set(TOOLS) == set(EXAMPLES)


def test_the_pack_follows_the_id_prefixes_of_the_methodology() -> None:
    tiers = {"c": Tier.CORE, "p": Tier.PACK, "o": Tier.OPTIONAL, "b": Tier.BUILTIN}
    assert {tool: manifest.tier for tool, manifest in TOOLS.items()} == {
        # The scanners that read imported code come in the image (BLI-70), and so do some engines.
        tool: Tier.CORE if tool in (*STATIC_TOOLS, *SHIPPED_ENGINES) else tiers[tool[0]]
        for tool in TOOLS
    }


def test_every_parser_a_manifest_names_exists_and_every_parser_is_used() -> None:
    named = {parser for manifest in TOOLS.values() for parser in manifest.parsers}
    assert named <= set(PARSERS)
    assert named == set(PARSERS)


def test_every_built_in_has_a_handler_and_every_handler_a_manifest() -> None:
    handlers = {m.handler for m in TOOLS.values() if m.execution == "builtin"}
    assert handlers == set(HANDLERS)
    assert all(m.parsers == [] for m in TOOLS.values() if m.execution == "builtin")


def test_tools_that_scan_a_host_ask_for_the_capability_they_need() -> None:
    assert TOOLS["c.nmap"].capabilities == [Capability.NET_RAW]
    others = [m.id for m in TOOLS.values() if m.capabilities and m.id != "c.nmap"]
    assert others == []


def test_risk_classes_are_honest() -> None:
    assert TOOLS["c.sqlmap"].risk is ToolRisk.INTRUSIVE
    assert not [m.id for m in TOOLS.values() if m.risk is ToolRisk.DESTRUCTIVE]
    passive = {tool for tool, m in TOOLS.items() if m.risk is ToolRisk.PASSIVE}
    assert passive == {
        "b.headers",
        "b.http",
        "b.jwt",
        "b.wellknown",
        "b.saml",
        "b.oidc",
        "b.webauthn",
        "b.csrf",
        "b.redos",
        "b.jsstatic",
        "b.wasm",
        "p.pd",
        "p.osint",
    } | set(STATIC_TOOLS)


def test_every_tool_says_what_it_does_and_what_could_go_wrong() -> None:
    for manifest in TOOLS.values():
        assert len(manifest.explain) > 40
        assert len(manifest.could_go_wrong) > 20
        assert all(param.description for param in manifest.params.values()), manifest.id


@pytest.mark.parametrize("tool", sorted(EXAMPLES))
def test_each_tool_makes_a_call_from_a_valid_request(tool: str) -> None:
    call = build_call(TOOLS[tool], EXAMPLES[tool], SOURCE_ROOT)
    assert call.tool == tool
    assert all(arg == arg.strip() and "\n" not in arg for arg in call.argv)
    assert bool(call.targets) == (
        tool not in {"b.jwt", "b.saml", "b.webauthn", "b.redos"} | set(STATIC_TOOLS)
    )


@pytest.mark.parametrize("tool", sorted(t for t in EXAMPLES if not t.startswith("b.")))
def test_a_value_cannot_become_an_option_of_any_tool(tool: str) -> None:
    manifest = TOOLS[tool]
    for name in manifest.target_params():
        bad = ["-oN /tmp/x"] if manifest.params[name].many else "-oN /tmp/x"
        values: dict[str, object] = {**EXAMPLES[tool], name: bad}
        with pytest.raises(ValueError, match=r"dash|spaces"):
            build_call(manifest, values)


def test_the_commands_are_the_ones_the_tools_expect() -> None:
    def argv(tool: str) -> list[str]:
        return list(build_call(TOOLS[tool], EXAMPLES[tool], SOURCE_ROOT).argv)

    assert argv("c.nmap")[:7] == ["nmap", "-oX", "-", "--open", "-n", "-sS", "--max-rate=100"]
    assert argv("c.nmap")[-2:] == ["10.0.0.5", "app.example.com"]
    assert argv("c.nuclei")[-2:] == ["-severity", "high,critical"]
    assert "--risk=1" in argv("c.sqlmap")
    assert not any(a.startswith("--technique") and "S" in a for a in argv("c.sqlmap"))
    assert argv("p.ffuf")[:5] == ["ffuf", "-u", "https://app.example.com/FUZZ", "-w", "common.txt"]
    assert argv("o.nikto")[-2:] == ["-Tuning", "x6"]
    assert argv("o.wapiti")[:4] == ["wapiti", "-u", "https://app.example.com/", "--scope"]
    assert argv("o.zap") == [
        "zap.sh",
        "-dir",
        "/tmp/zap",  # noqa: S108 - inside ZAP's own throwaway container
        "-cmd",
        "-silent",
        "-quickurl",
        "https://app.example.com/",
    ]
    assert argv("p.waf") == ["wafw00f", "-f", "json", "-o", "-", "https://app.example.com/"]
    root = SOURCE_ROOT
    assert argv("o.semgrep") == [
        *("semgrep", "scan", "--config", "p/owasp-top-ten", "--json", "--quiet"),
        *("--metrics=off", "--disable-version-check", "--jobs", "2", f"{root}/src"),
    ]
    assert argv("o.gitleaks")[:3] == ["gitleaks", "dir", root]
    assert argv("o.trufflehog") == [
        *("trufflehog", "filesystem", f"{root}/config", "--json"),
        *("--no-verification", "--no-update"),
    ]
    assert argv("o.osv")[-1] == root
    assert argv("o.trivy")[-1] == f"{root}/.github/workflows"
    assert argv("o.syft")[:3] == ["syft", "scan", f"dir:{root}"]
    assert argv("o.grype")[:2] == ["grype", f"dir:{root}"]
    assert argv("o.checkov")[:3] == ["checkov", "-d", f"{root}/infra"]
    assert argv("p.dalfox")[:3] == ["dalfox", "scan", "https://app.example.com/search?q=1"]
    assert argv("p.graphql") == [
        "graphw00f",
        "-d",
        "-f",
        "-r",
        "-t",
        "https://app.example.com/graphql",
        "-o",
        "/dev/stdout",
    ]
    assert argv("p.retire")[:2] == ["retire", "--path"]
    assert argv("p.retire")[2] == f"{root}/src"


def test_the_defaults_never_ask_for_the_gentlest_setting_to_be_exceeded() -> None:
    nuclei = build_call(TOOLS["c.nuclei"], {"url": "https://app.example.com/"}).argv
    assert "-etags" in nuclei
    assert nuclei[nuclei.index("-etags") + 1] == "dos,intrusive,fuzz,bruteforce"
    assert nuclei[nuclei.index("-severity") + 1] == "medium,high,critical"
    assert "-rate-limit" in nuclei
    sqlmap = build_call(TOOLS["c.sqlmap"], {"url": "https://app.example.com/?id=1"}).argv
    assert "--level=1" in sqlmap


def test_every_file_in_the_folder_is_a_manifest_named_for_its_id() -> None:
    files = sorted(BUNDLED.glob("*.yaml"))
    assert [f.stem for f in files] == sorted(TOOLS)
    for file in files:
        assert Manifest.model_validate(yaml.safe_load(file.read_text())).id == file.stem


def test_wapiti_is_never_asked_to_run_what_changes_or_stores_data() -> None:
    modules = build_call(TOOLS["o.wapiti"], {"url": "https://app.example.com/"}).argv
    chosen = set(modules[modules.index("-m") + 1].split(","))
    assert chosen.isdisjoint(
        {"exec", "file", "upload", "permanentxss", "brute_login_form", "timesql"}
    )
    assert TOOLS["o.wapiti"].risk is ToolRisk.ACTIVE
    assert TOOLS["o.zap"].risk is ToolRisk.INTRUSIVE


def test_nikto_is_never_bundled_and_its_databases_are_not_in_the_repository() -> None:
    manifest = TOOLS["o.nikto"]
    assert manifest.tier is Tier.OPTIONAL
    assert (manifest.image or "").startswith("ghcr.io/sullo/nikto@sha256:")  # the maker's own
    assert "never contains them" in (manifest.licensing_note or "")
    root = BUNDLED.parents[3]
    for dockerfile in (*root.glob("Dockerfile*"), *root.glob("docker/**/*")):
        if dockerfile.is_file():
            assert "nikto" not in dockerfile.read_text(errors="ignore").lower(), dockerfile
    assert not list(root.rglob("nikto*.db")), "a Nikto database is in the repository"
    assert not list(root.rglob("db_tests"))


def test_every_optional_engine_says_what_its_licence_means_for_how_it_is_obtained() -> None:
    optional = [m for m in TOOLS.values() if m.tier is Tier.OPTIONAL]
    assert {m.id for m in optional} == {"o.nikto", "o.zap"}
    for manifest in [*optional, *(TOOLS[tool] for tool in STATIC_TOOLS)]:
        assert manifest.license, manifest.id
        assert len(manifest.licensing_note or "") > 40, manifest.id
    # Their makers publish an image, which can be downloaded from the Tools page.
    assert all(m.image for m in optional)


def test_a_shipped_scanner_says_it_comes_in_the_image() -> None:
    for tool in (*STATIC_TOOLS, *SHIPPED_ENGINES):
        assert "comes in the Blindspot image" in (TOOLS[tool].licensing_note or ""), tool


def test_the_static_tools_read_the_imported_code_and_only_that() -> None:
    assert {m.id for m in TOOLS.values() if m.reads_source()} == set(STATIC_TOOLS)
    for tool in STATIC_TOOLS:
        manifest = TOOLS[tool]
        assert manifest.risk is ToolRisk.PASSIVE
        assert manifest.target_params() == []  # nothing on the network is named
        assert list(manifest.params["path"].model_dump(include={"type", "default"}).values()) == [
            "source",
            ".",
        ]


def test_a_static_tool_never_sends_code_or_secrets_anywhere() -> None:
    """The flags that keep the code and anything found in it on the machine."""
    gitleaks, trufflehog, semgrep, checkov = (
        TOOLS[t].argv for t in ("o.gitleaks", "o.trufflehog", "o.semgrep", "o.checkov")
    )
    assert "--redact" in gitleaks  # a found secret is not even in the output
    assert "--no-verification" in trufflehog  # a found secret is never tried on its service
    assert "--metrics=off" in semgrep  # no usage data
    assert "--skip-download" in checkov  # nothing is fetched from the vendor
    assert "--no-resolve" in TOOLS["o.osv"].argv  # package names are not sent to a second service
    assert "--disable-telemetry" in TOOLS["o.trivy"].argv
    assert "auto" not in str(semgrep)  # `--config auto` needs the metrics on


def test_a_tool_that_exits_with_one_when_it_finds_something_says_so() -> None:
    assert TOOLS["o.osv"].ok_exit_codes == [0, 1]
    assert {t: m.ok_exit_codes for t, m in TOOLS.items() if m.ok_exit_codes != [0]} == {
        "o.osv": [0, 1],
        # Each means a clean run too, the way `o.osv` finding nothing still exits 0.
        "p.dalfox": [0, 1],  # 1 when a target cannot be reached at all is still an error
        "p.graphql": [0, 1],  # 1 is "no GraphQL endpoint found", a clean result
        "p.schemathesis": [0, 1, 2],  # 1 is a failed check, 2 is "every operation was skipped"
        "p.retire": [0, 13],  # retire's own code for "a known-vulnerable library was found"
    }
