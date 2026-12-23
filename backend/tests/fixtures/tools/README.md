# Tool output fixtures

`nmap.xml`, `nmap-closed.xml`, `ffuf.json`, `whatweb.json`, `wafw00f.json`, `testssl.json` and
`nikto.csv` are real output: each was captured on 2026-11-25 by running the tool (Ubuntu 24.04
packages: nmap 7.94, ffuf 2.1.0, WhatWeb 0.5.5, wafw00f 2.2.0, testssl.sh 3.2rc3, Nikto 2.1.5)
against a small web server on 127.0.0.1 (Apache-like banner, PHP cookie, a self-signed
certificate on the second port).

`nuclei.jsonl` and `httpx.jsonl` are written by hand from the formats those tools document
(ProjectDiscovery's releases cannot be downloaded in the build environment), with the kinds of
noise they print (a banner line, a line that is JSON but not a result). Replace them with captured
output when the Docker runner (BLI-24) can run the tools.

`wapiti.txt` is real output, captured on 2026-11-29 with Wapiti 3.3.5 against a tiny local web server (the whole standard output, with the banner and the closing sentence around the JSON report). `zap.json` is written by hand from the documented `traditional-json` report of ZAP 2.16, because ZAP could not be run in the build environment; replace it with captured output when the Docker runner can run ZAP.

The white-box tools' fixtures (BLI-30): `semgrep.json`, `gitleaks.json` (run with `--redact`), `checkov.json`, `trivy.json` (secrets and misconfigurations), `syft.json` and `osv.json` are real output, captured on 2026-11-29 from the tools run over a tiny sample project (paths rewritten to the folder the app unpacks code into, and long lists trimmed). `grype.json`, `trufflehog.jsonl` and `trivy-vulnerabilities.json` are written by hand from the documented formats, because those tools' vulnerability and detector databases could not be downloaded in the build environment; `trufflehog.jsonl` holds only an obviously fake secret. Replace them with captured output when the Docker runner (BLI-24) can run the tools.

`sqlmap.txt` and `sqlmap-clean.txt` are real output, captured on 2026-12-23 with sqlmap 1.10.12 against a tiny local web server with one injectable and one safe page (the folder name in the output was changed).

`golden/` holds what each parser makes of each fixture. After changing a parser on purpose, run
`BLINDSPOT_UPDATE_GOLDEN=1 uv run pytest tests/test_tools_parsers.py` and read the diff.
