#!/usr/bin/env bash
# Tests for ../pip-audit.sh
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "$here/lib.sh"
script="$here/../pip-audit.sh"

fake="$(mktemp -d)"
trap 'rm -rf "$fake"' EXIT

# A date that says what the test wants today to be.
on() { # date command...
  local day="$1"
  shift
  printf '#!/usr/bin/env bash\necho %s\n' "$day" >"$fake/date"
  chmod +x "$fake/date"
  PATH="$fake:$PATH" "$@"
}

echo "pip-audit.sh"
expect_pass "runs the command" on 2026-12-23 "$script" echo pip-audit
assert_contains "passes the command on" "pip-audit"
assert_contains "ignores the advisory before its date" "--ignore-vuln CVE-2026-137940"
expect_pass "runs on the last day" on 2027-01-21 "$script" echo pip-audit
assert_contains "still ignored on the last day" "CVE-2026-137940"
expect_pass "runs after the date" on 2027-01-22 "$script" echo pip-audit
if [[ "$LAST_OUTPUT" == *CVE-* ]]; then fail "nothing is ignored from the date on"; else pass "nothing is ignored from the date on"; fi
expect_fail "a failing audit fails the script" on 2026-12-23 "$script" false
finish
