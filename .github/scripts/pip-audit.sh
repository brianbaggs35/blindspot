#!/usr/bin/env bash
# Runs pip-audit, with the advisories that are being ignored for now.
# Usage: pip-audit.sh <command to run pip-audit>...
# Every entry has a reason and a date. From that date on it is no longer ignored, so the audit
# fails again until the package is fixed or the entry is looked at again.
set -euo pipefail

today="$(date -u +%F)"
ignored=()

ignore_until() {
  local advisory="$1" until="$2"
  if [[ "$today" < "$until" ]]; then
    ignored+=(--ignore-vuln "$advisory")
  fi
}

# pillow: ImageMath crashes on a division by zero, and no fixed release exists yet. Blindspot no
# longer installs pillow (BLI-117), so this only covers it coming back before the date.
ignore_until CVE-2026-137940 2027-01-22

"$@" "${ignored[@]}"
