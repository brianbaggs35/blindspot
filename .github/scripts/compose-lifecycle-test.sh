#!/usr/bin/env bash
# Tests `make up`, `make down` and `make delete` on an image that is already built: the data a
# first start made survives `down` and `up`, and `delete` removes the container, the volume and
# the image. A certificate dropped into ./certs is picked up without a restart. The image is run
# through compose.yaml, the way people run it, on ports 8443 and 8080 chosen in a .env file.
# Usage: compose-lifecycle-test.sh <image>
set -euo pipefail

image="${1:?image}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$here/../.."

# The ports come from a .env file next to compose.yaml, the way people choose them.
if [[ -e .env ]]; then
  echo "::error::A .env file is already here; this test writes its own."
  exit 1
fi
# The certificate this test drops into ./certs must never replace one that someone put there.
if [[ -e certs/fullchain.pem || -e certs/privkey.pem ]]; then
  echo "::error::A certificate is already in ./certs; this test writes its own."
  exit 1
fi
own="$(mktemp -d)"
chain="$own/fullchain.pem"
key="$own/privkey.pem"
trap 'rm -rf ./.env ./certs/fullchain.pem ./certs/privkey.pem "$own"' EXIT
printf 'BLINDSPOT_HTTPS_PORT=8443\nBLINDSPOT_HTTP_PORT=8080\n' > .env
# compose.yaml names the image it runs; give it the one that was built.
compose_image="$(docker compose config --images)"
docker tag "$image" "$compose_image"

container() { docker compose ps --quiet blindspot; }

# Succeeds once https answers with the dropped-in certificate, which only that certificate verifies.
serves_own_certificate() {
  for _ in $(seq 1 30); do
    if curl --silent --fail --max-time 5 --cacert "$chain" --output /dev/null \
      https://localhost:8443/api/health; then
      return 0
    fi
    sleep 2
  done
  echo "::error::The certificate in ./certs is not the one being served."
  docker compose logs --tail 50 blindspot
  return 1
}

echo "make up"
announced="$(make up COMPOSE_UP_FLAGS=)"
echo "$announced"
if [[ "$announced" != *"https://localhost:8443"* ]]; then
  echo "::error::make up did not announce the port from .env."
  exit 1
fi
"$here/smoke-test.sh" "$(container)" 8443
docker compose exec -T blindspot sh -c 'echo kept > /data/lifecycle-marker'

echo "a certificate dropped into ./certs is used without a restart"
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 2 -subj "/CN=localhost" \
  -addext "subjectAltName=DNS:localhost" -keyout "$key" -out "$chain" 2>/dev/null
cp "$key" "$chain" certs/
serves_own_certificate

echo "make down keeps the data"
make down
if [[ -n "$(docker compose ps --all --quiet)" ]]; then
  echo "::error::make down left a container behind."
  exit 1
fi
docker volume inspect blindspot_data >/dev/null

echo "make up again finds the data"
make up COMPOSE_UP_FLAGS=
kept="$(docker compose exec -T blindspot cat /data/lifecycle-marker)"
if [[ "$kept" != "kept" ]]; then
  echo "::error::The data written before make down is gone."
  exit 1
fi
"$here/smoke-test.sh" "$(container)" 8443
echo "and the certificate in ./certs is used from the start"
serves_own_certificate

echo "make delete removes everything"
make delete CONFIRM=yes
if docker volume inspect blindspot_data >/dev/null 2>&1; then
  echo "::error::make delete left the data volume."
  exit 1
fi
if docker image inspect "$compose_image" >/dev/null 2>&1; then
  echo "::error::make delete left the image."
  exit 1
fi
echo "The lifecycle works."
