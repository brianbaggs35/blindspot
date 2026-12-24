#!/usr/bin/env bash
# Tests docker/s6/api/run: the groups the API's server is started with. Run in the real image with a
# real Docker socket by ../docker-socket-test.sh.
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
. "$here/lib.sh"
run="$here/../../../docker/s6/api/run"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
# Stand-ins: `id` answers from the variables below, `setpriv` only says what it was asked to do.
cat > "$work/id" <<'STUB'
#!/bin/sh
case "$*" in
  "-G blindspot") echo "$BLINDSPOT_IDS" ;;
  "-G root") echo "$ROOT_IDS" ;;
  "-G") echo "$PROCESS_IDS" ;;
  *) exit 1 ;;
esac
STUB
printf '#!/bin/sh\necho "setpriv $*"\n' > "$work/setpriv"
chmod +x "$work/id" "$work/setpriv"

# start <groups of the service's process> [root's groups in /etc/group]
start() {
  env PATH="$work:$PATH" BLINDSPOT_SECRET_KEY=a-key BLINDSPOT_IDS="10001 10010" PROCESS_IDS="$1" \
    ROOT_IDS="${2:-0}" sh "$run"
}
server_line() { start "$@" | grep uvicorn; }

echo "api/run"
expect_pass "it starts" server_line "0"
assert_contains "with its own groups" "--groups=10001,10010 --no-new-privs"

expect_pass "with a group_add of the Docker socket's group" server_line "0 987"
assert_contains "it keeps that group too" "--groups=10001,10010,987 --no-new-privs"

expect_pass "with any group number, and more than one" server_line "0 4242 996"
assert_contains "it keeps them all" "--groups=10001,10010,4242,996 "

expect_pass "when root has groups of its own" server_line "0 1 6 987" "0 1 6"
assert_contains "they are not passed on" "--groups=10001,10010,987 "

expect_pass "the migration" start "0 987"
assert_contains "does not get the added groups" "--init-groups --no-new-privs -- python -m app.db.migrate"

finish
