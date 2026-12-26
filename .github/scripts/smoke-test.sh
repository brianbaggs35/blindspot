#!/usr/bin/env bash
# Checks a running Blindspot container answers. It is given the container's name and the HTTPS
# port it is published on (the container's 8443). The app's own health endpoint is /api/health (added with the scaffold);
# the web app is served at /. The container's certificate is self-signed in CI, so it is not verified.
# Usage: smoke-test.sh <container-name> <https-port>
set -euo pipefail

container="${1:?container name}"
port="${2:?https port}"
base="https://127.0.0.1:$port"

echo "Waiting for the container to report healthy..."
for _ in $(seq 1 90); do
  state="$(docker inspect --format '{{.State.Health.Status}}' "$container" 2>/dev/null || echo missing)"
  [[ "$state" == "healthy" ]] && break
  sleep 2
done
if [[ "${state:-}" != "healthy" ]]; then
  echo "::error::The container is '${state:-unknown}', not healthy."
  docker logs --tail 200 "$container" || true
  exit 1
fi

check() {
  local path="$1" want="$2" got
  got="$(curl --silent --show-error --insecure --max-time 10 --output /dev/null --write-out '%{http_code}' "$base$path")"
  if [[ "$got" != "$want" ]]; then
    echo "::error::GET $path returned $got, expected $want."
    exit 1
  fi
  echo "GET $path -> $got"
}

check /api/health 200
check /api/ready 200
check / 200
check /api/does-not-exist 404

# The migrations ran, and the tool that backs the database up before the next one is there.
revision="$(docker exec --user blindspot "$container" psql --host /run/postgresql --dbname blindspot \
  --no-psqlrc --tuples-only --no-align --command 'SELECT version_num FROM alembic_version')"
if [[ -z "$revision" ]]; then
  echo "::error::The database has not been migrated."
  exit 1
fi
echo "Database revision: $revision"
# Only the app's own role may read the database, and pg_dump (the pre-upgrade backup) works as it.
# The dump is read to the end before it is searched: `grep -q` stops at the first match, which can
# close the pipe while pg_dump is still writing and fail the step with exit code 141.
dump="$(docker exec --user blindspot "$container" pg_dump --host /run/postgresql \
  --dbname blindspot --schema-only --no-password)"
grep -q 'CREATE TABLE public.alembic_version' <<<"$dump"
echo "pg_dump works"

# acme.sh (the setup wizard's Let's Encrypt client) runs as the API's user, in a folder it may write.
version="$(docker exec --user blindspot --env HOME=/tmp "$container" acme.sh --home /tmp/acme-smoke --version | tail -n 1)"
if [[ -z "$version" ]]; then
  echo "::error::acme.sh does not run as the blindspot user."
  exit 1
fi
echo "acme.sh $version"

# The certificate watcher is running next to nginx, the API and the database.
if ! grep -q '^up ' <<<"$(docker exec "$container" s6-svstat /run/s6/services/certsync)"; then
  echo "::error::The certsync service is not running."
  exit 1
fi
echo "certsync is running"

# The API's user can save a certificate from Let's Encrypt where certsync looks for it.
if ! docker exec --user blindspot "$container" \
  sh -c 'mkdir -p /data/certs/acme/incoming && rmdir /data/certs/acme/incoming'; then
  echo "::error::The API cannot write to /data/certs/acme."
  exit 1
fi
echo "Let's Encrypt certificates can be saved"

# The local tool runner: the launcher is up, and a program started through it, as the API's user
# would, runs as blindspot-tools with no capabilities, no-new-privileges, a clean environment, no
# access to the app's secrets, and is stopped when it runs too long (docs/how-to/tools.md).
if ! grep -q '^up ' <<<"$(docker exec "$container" s6-svstat /run/s6/services/toolrunner)"; then
  echo "::error::The toolrunner service is not running."
  exit 1
fi
docker exec --user blindspot "$container" python -m app.tools.runner.selftest

# Python, nginx and PostgreSQL are at least the versions the Dockerfile asks for.
"$(dirname "${BASH_SOURCE[0]}")/check-runtime-versions.sh" "$container"

# Nothing may listen on TCP except nginx: the API and the database use unix sockets. Docker's own
# DNS resolver listens on 127.0.0.11 (shown as 0B00007F) inside a container on a compose network;
# it is not the container's, so it is left out.
listening="$(docker exec "$container" cat /proc/net/tcp /proc/net/tcp6 | while read -r _ local _ state _; do
  [[ "$state" == "0A" && "${local%%:*}" != "0B00007F" ]] && echo "$((16#${local##*:}))"
done | sort -un | tr '\n' ' ')"
if [[ "$listening" != "8080 8443 " ]]; then
  echo "::error::The container listens on TCP ports: ${listening:-none}. Only 8080 and 8443 may."
  exit 1
fi
echo "TCP ports: $listening"

# The server must not announce itself.
if grep -qi '^server:.*[0-9]' <<<"$(curl --silent --insecure --max-time 10 --head "$base/")"; then
  echo "::error::The Server header reveals a version number."
  exit 1
fi
echo "Smoke test passed."
