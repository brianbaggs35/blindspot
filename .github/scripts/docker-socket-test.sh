#!/usr/bin/env bash
# Starts a Blindspot image with this machine's Docker socket mounted and the socket's group given
# with --group-add (compose's group_add), and checks that the API keeps that group and reaches
# Docker while everything the smoke test holds the container to still holds, and that the shipped
# tools run in Docker from the image's own.
# Usage: docker-socket-test.sh <image> <container-name> <https-port>
set -euo pipefail

image="${1:?image}"
name="${2:?container name}"
port="${3:?https port}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
socket=/var/run/docker.sock
address="unix://$socket"
gid="$(stat -c %g "$socket")"
trap 'docker rm --force "$name" >/dev/null 2>&1; docker volume rm --force "$name-data" >/dev/null 2>&1 || true' EXIT

"$here/run-container.sh" "$image" "$name" "$port" \
  --volume "$socket:$socket" --group-add "$gid" --env "BLINDSPOT_DOCKER_HOST=$address"
# Among other things: the programs the tool runner starts have no groups, so none has the socket's.
"$here/smoke-test.sh" "$name" "$port"

groups="$(docker exec "$name" sh -c 'grep "^Groups:" "/proc/$(pgrep -o -f "uvicorn --factory")/status"' \
  | cut -f 2- | xargs | tr ' ' ',')"
echo "The API's groups: $groups (the socket's group is $gid)"
for wanted in "$gid" 10001 10010; do
  if [[ ",$groups," != *",$wanted,"* ]]; then
    echo "::error::The API does not have group $wanted."
    exit 1
  fi
done
if [[ "$gid" != 0 && ",$groups," == *",0,"* ]]; then
  echo "::error::The API has root's group."
  exit 1
fi

# The app's own check of Docker, run as the API's user with exactly the groups its server has.
docker exec "$name" setpriv --reuid=blindspot --regid=blindspot --groups="$groups" --no-new-privs -- \
  python -c 'import sys; from app.tools.docker.probe import check; ok, why = check(sys.argv[1]); print(why or "Docker answers."); sys.exit(not ok)' \
  "$address"
echo "The API reaches Docker."

# The tools that ship in the image run in Docker from that image, which Blindspot finds by asking
# Docker about its own container.
docker exec -i "$name" setpriv --reuid=blindspot --regid=blindspot --groups="$groups" --no-new-privs -- \
  python - "$address" <"$here/own-image-check.py"
