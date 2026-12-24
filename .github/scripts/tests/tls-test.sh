#!/usr/bin/env bash
# Tests docker/tls.sh: which certificate the container serves, and that a new or replaced one is
# picked up while it runs. The container itself is tested in CI by ../compose-lifecycle-test.sh.
# shellcheck disable=SC2034 # the folders are read by the script under test
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
. "$here/lib.sh"

work="$(mktemp -d)"
# Stands in for nginx: it writes a line each time it is asked to reload.
(trap 'echo reload >> "$work/reloads"' HUP; while :; do sleep 0.1; done) &
nginx=$!
trap 'kill "$nginx" 2> /dev/null; rm -rf "$work"' EXIT
echo "$nginx" > "$work/nginx.pid"

# shellcheck source=../../../docker/tls.sh
. "$here/../../../docker/tls.sh"
OWN_CERTS="$work/own" ACME_CERTS="$work/acme" TLS="$work/tls" TLS_OWNER="$(id -u):$(id -g)"
NGINX_PID="$work/nginx.pid"
mkdir -p "$OWN_CERTS" "$ACME_CERTS" "$TLS"

# make_pair <name> [days]: a certificate and its key in $work/<name>. 0 days gives one that has
# run out a second later.
make_pair() {
  local name="$1" days="${2:-30}" dir="$work/$1"
  mkdir -p "$dir"
  openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -subj "/CN=$name" \
    -keyout "$dir/privkey.pem" -out "$dir/request.pem" 2> /dev/null
  openssl x509 -req -in "$dir/request.pem" -signkey "$dir/privkey.pem" -days "$days" \
    -out "$dir/fullchain.pem" 2> /dev/null
}
# put <name> <folder>: copy a pair into a folder.
put() { cp "$work/$1/fullchain.pem" "$work/$1/privkey.pem" "$2/"; }
# One look by certsync, in this shell so that it remembers what it said.
look() {
  sync_certificate > "$work/said"
  LAST_OUTPUT="$(cat "$work/said")"
  sleep 0.3
}
serves() { cmp -s "$work/$1/fullchain.pem" "$TLS/fullchain.pem" && cmp -s "$work/$1/privkey.pem" "$TLS/privkey.pem"; }
reloads() { grep -c reload "$work/reloads" 2> /dev/null || true; }
is() { [[ "$1" == "$2" ]]; }
says_nothing() { [[ -z "$LAST_OUTPUT" ]]; }

echo "tls.sh"
make_pair self
make_pair first
make_pair second
make_pair wizard
make_pair old 0
sleep 1
install_certificate selfsigned "$work/self/fullchain.pem" "$work/self/privkey.pem"

expect_pass "an empty folder is no certificate" is "$(own_certificate)" none
look
expect_pass "with nothing to install, what is served stays" serves self

cp "$work/first/fullchain.pem" "$OWN_CERTS/"
expect_pass "one file is incomplete" is "$(own_certificate)" incomplete
look
assert_contains "it says both files are needed" "needs both fullchain.pem and privkey.pem"
look
expect_pass "it says so once" says_nothing

cp "$work/second/privkey.pem" "$OWN_CERTS/"
expect_pass "a key of another certificate is unusable" is "$(own_certificate)" unusable
look
assert_contains "it says why" "privkey.pem must be the key of fullchain.pem"
expect_pass "and it is not installed" serves self

openssl pkey -in "$work/first/privkey.pem" -aes256 -passout pass:secret -out "$OWN_CERTS/privkey.pem" 2> /dev/null
expect_pass "a key with a passphrase is unusable" is "$(own_certificate)" unusable

rm "$OWN_CERTS/privkey.pem"
ln -s /nowhere/privkey.pem "$OWN_CERTS/privkey.pem"
expect_pass "a link that leads nowhere is incomplete" is "$(own_certificate)" incomplete

rm "$OWN_CERTS/privkey.pem"
put first "$OWN_CERTS"
look
assert_contains "a dropped-in certificate is installed" "installing the certificate in $OWN_CERTS"
expect_pass "and served" serves first
expect_pass "and nginx is asked to reload" is "$(reloads)" 1
look
expect_pass "it is installed once" is "$(reloads)" 1

put second "$OWN_CERTS"
look
expect_pass "a replaced certificate is picked up" serves second

put wizard "$ACME_CERTS"
cp "$work/first/fullchain.pem" "$OWN_CERTS/"
look
expect_pass "half way through a replacement, what is served stays" serves second

rm "$OWN_CERTS/fullchain.pem" "$OWN_CERTS/privkey.pem"
look
expect_pass "once yours is taken out, the wizard's is served" serves wizard

install_certificate selfsigned "$work/self/fullchain.pem" "$work/self/privkey.pem"
cp "$work/first/fullchain.pem" "$OWN_CERTS/"
look
expect_pass "a broken folder of your own does not hold back the wizard's" serves wizard

put first "$OWN_CERTS"
look
expect_pass "yours wins over the wizard's" serves first

put old "$OWN_CERTS"
look
assert_contains "an expired certificate of your own is pointed out" "has expired"
expect_pass "and still used, since it is yours" serves old

rm "$OWN_CERTS/fullchain.pem" "$OWN_CERTS/privkey.pem"
install_certificate selfsigned "$work/self/fullchain.pem" "$work/self/privkey.pem"
put old "$ACME_CERTS"
expect_fail "an expired certificate from the wizard is not usable" acme_usable
look
expect_pass "and not installed" serves self

finish
