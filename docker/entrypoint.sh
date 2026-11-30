#!/bin/sh
# Prepares the container and hands over to s6, which keeps nginx, the API and PostgreSQL running.
# It runs as root, and every step is safe to repeat: a restart, or a crash half way through, leaves
# nothing that stops the next start. Services never run as root (see docker/s6/*/run).
set -eu

log() { echo "entrypoint: $(date +%T) $*"; }

DATA=/data
PGDATA="$DATA/postgres"
CERTS="$DATA/certs"
TLS=/run/blindspot/tls
HTTPS_PORT="${BLINDSPOT_PUBLIC_HTTPS_PORT:-443}"

case "$HTTPS_PORT" in
  '' | *[!0-9]*) log "BLINDSPOT_PUBLIC_HTTPS_PORT must be a port number, not '$HTTPS_PORT'"; exit 64 ;;
  *) ;;
esac

# --- Directories --------------------------------------------------------------------------
umask 077
mkdir -p "$PGDATA" "$CERTS" "$DATA/acme" "$DATA/evidence" "$DATA/reports" "$DATA/backups" "$DATA/letters" "$DATA/source"
chown postgres:postgres "$PGDATA"
chmod 0700 "$PGDATA"
chown blindspot:blindspot "$DATA/acme" "$DATA/evidence" "$DATA/reports" "$DATA/backups" "$DATA/letters" "$DATA/source"
# The API writes the certificate it gets from Let's Encrypt here; certsync (root) reads it.
mkdir -p "$CERTS/acme"
chown blindspot:blindspot "$CERTS/acme"
chmod 0700 "$CERTS/acme"

# --- Secret key -----------------------------------------------------------------------------
# The key that seals every stored credential. When it is supplied (BLINDSPOT_SECRET_KEY, or
# BLINDSPOT_SECRET_KEY_FILE for a Docker secret) nothing is made here. Otherwise one is made the
# first time and kept in /data/secrets, readable only by the API. That copy sits next to the data
# it protects, so a backup of /data holds both: supply the key, and keep it apart from backups.
if [ -z "${BLINDSPOT_SECRET_KEY:-}" ] && [ -z "${BLINDSPOT_SECRET_KEY_FILE:-}" ]; then
  SECRETS="$DATA/secrets"
  mkdir -p "$SECRETS"
  if [ ! -s "$SECRETS/secret.key" ]; then
    log "creating the secret key"
    head -c 48 /dev/urandom | od -An -v -tx1 | tr -d ' \n' > "$SECRETS/secret.key.new"
    mv "$SECRETS/secret.key.new" "$SECRETS/secret.key"
  fi
  chown -R blindspot:blindspot "$SECRETS"
  chmod 0700 "$SECRETS"
  chmod 0400 "$SECRETS/secret.key"
fi

# /run is a tmpfs, so these are rebuilt on every start.
mkdir -p /run/postgresql /run/blindspot /run/nginx /run/s6 "$TLS"
chown postgres:pgsock /run/postgresql
chmod 0770 /run/postgresql
chown blindspot:blindspot /run/blindspot
chmod 0750 /run/blindspot
chown nginx:nginx /run/nginx
chmod 0700 /run/nginx
chown nginx:nginx "$TLS"
chmod 0700 "$TLS"

# --- TLS certificate ------------------------------------------------------------------------
# The first of these that is there is used: the certificate in /certs (your own, or one you manage
# with Let's Encrypt yourself); the one the setup wizard got from Let's Encrypt and installed in
# /data/certs/acme (the certsync service swaps in a renewed one while the container runs); or a
# self-signed one that lasts a year and is made again when it has less than 30 days left.
ACME_CERTS="$CERTS/acme"
acme_usable=0
if [ -s "$ACME_CERTS/fullchain.pem" ] && [ -s "$ACME_CERTS/privkey.pem" ] \
  && openssl x509 -in "$ACME_CERTS/fullchain.pem" -noout -checkend 0 > /dev/null 2>&1 \
  && [ "$(openssl x509 -in "$ACME_CERTS/fullchain.pem" -noout -pubkey 2> /dev/null | sha256sum)" \
    = "$(openssl pkey -in "$ACME_CERTS/privkey.pem" -pubout 2> /dev/null | sha256sum)" ]; then
  acme_usable=1
fi
if [ -r /certs/fullchain.pem ] && [ -r /certs/privkey.pem ]; then
  log "using the certificate in /certs"
  cert=/certs/fullchain.pem
  key=/certs/privkey.pem
elif [ "$acme_usable" = 1 ]; then
  log "using the Let's Encrypt certificate from the setup wizard"
  cert="$ACME_CERTS/fullchain.pem"
  key="$ACME_CERTS/privkey.pem"
else
  cert="$CERTS/selfsigned.pem"
  key="$CERTS/selfsigned.key"
  if [ ! -s "$cert" ] || [ ! -s "$key" ] || ! openssl x509 -in "$cert" -noout -checkend 2592000 > /dev/null; then
    log "making a self-signed certificate (browsers will warn; see docs/how-to/container.md)"
    names="DNS:localhost,IP:127.0.0.1,IP:::1"
    if [ -n "${BLINDSPOT_HOSTNAMES:-}" ]; then
      for name in $(echo "$BLINDSPOT_HOSTNAMES" | tr ',' ' '); do
        case "$name" in
          *[!A-Za-z0-9.:-]* | '') log "ignoring '$name' in BLINDSPOT_HOSTNAMES"; continue ;;
          *) ;;
        esac
        if echo "$name" | grep -Eq '^[0-9.]+$|:'; then names="$names,IP:$name"; else names="$names,DNS:$name"; fi
      done
    fi
    openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 365 \
      -subj "/CN=Blindspot" -addext "subjectAltName=$names" -keyout "$key.new" -out "$cert.new" 2> /dev/null
    mv "$key.new" "$key"
    mv "$cert.new" "$cert"
  fi
fi
cp "$cert" "$TLS/fullchain.pem"
cp "$key" "$TLS/privkey.pem"
chown nginx:nginx "$TLS/fullchain.pem" "$TLS/privkey.pem"
chmod 0600 "$TLS/fullchain.pem" "$TLS/privkey.pem"

# --- nginx settings that depend on the environment --------------------------------------------
if [ "$HTTPS_PORT" = 443 ]; then
  # shellcheck disable=SC2016 # $host and $request_uri are nginx's variables, not the shell's
  echo 'return 308 https://$host$request_uri;' > /run/nginx/redirect.conf
else
  echo "return 308 https://\$host:$HTTPS_PORT\$request_uri;" > /run/nginx/redirect.conf
fi
# HSTS covers the whole host name, including other sites on it, so it is off unless asked for.
if [ "${BLINDSPOT_HSTS:-0}" = 1 ]; then
  echo 'add_header Strict-Transport-Security "max-age=31536000" always;' > /run/nginx/hsts.conf
else
  : > /run/nginx/hsts.conf
fi
chown nginx:nginx /run/nginx/redirect.conf /run/nginx/hsts.conf
chmod 0644 /run/nginx/redirect.conf /run/nginx/hsts.conf

# --- PostgreSQL ----------------------------------------------------------------------------
# The cluster is made in a side directory and moved into place when it is complete, so a crash
# half way through leaves nothing that looks finished. It has no TCP port and no passwords: see
# /etc/blindspot/pg_hba.conf.
if [ ! -f "$PGDATA/PG_VERSION" ]; then
  log "creating the database"
  tmp="$DATA/postgres.initializing"
  rm -rf "$tmp"
  mkdir -p "$tmp"
  chown postgres:postgres "$tmp"
  chmod 0700 "$tmp"
  as_postgres() { setpriv --reuid=postgres --regid=postgres --init-groups --no-new-privs -- "$@"; }
  as_postgres initdb --pgdata="$tmp" --username=postgres --auth-local=peer --encoding=UTF8 \
    --locale-provider=builtin --builtin-locale=C.UTF-8 --locale=C.UTF-8 --data-checksums > /dev/null
  # The application's role and database. Single-user mode runs these without a server or a port.
  printf '%s\n%s\n' \
    "CREATE ROLE blindspot LOGIN;" \
    "CREATE DATABASE blindspot OWNER blindspot;" \
    | as_postgres postgres --single -D "$tmp" -c "hba_file=/etc/blindspot/pg_hba.conf" postgres > /dev/null
  if ! rmdir "$PGDATA"; then
    log "$PGDATA has files in it but no database. Move them away and start again."
    exit 1
  fi
  mv "$tmp" "$PGDATA"
fi

# --- Hand over to s6 -------------------------------------------------------------------------
# s6 needs a place to write its supervision state, and the image's file system is read-only.
# Each service's settings are copied to /run, but its run script is linked to the one in the
# image, because /run is mounted noexec.
rm -rf /run/s6/services
mkdir -p /run/s6/services
for dir in /etc/s6/services/*/; do
  name="$(basename "$dir")"
  mkdir "/run/s6/services/$name"
  for file in "$dir"*; do
    if [ "$(basename "$file")" = run ]; then
      ln -s "$file" "/run/s6/services/$name/run"
    else
      cp "$file" "/run/s6/services/$name/"
    fi
  done
done
log "starting"
s6-svscan /run/s6/services &
svscan=$!

# On SIGTERM (docker stop) stop the services one at a time, nginx first and the database last, and
# wait for each to be down before going on. What is still running when this process ends is killed,
# which for PostgreSQL means crash recovery at the next start. Then s6 itself is told to finish.
stopping=0

# Stops one service and waits for it. After the time given (milliseconds) it says what the process
# was doing and kills it, so a service that ignores the request cannot use up the whole grace period
# and leave the database to be killed in the middle of its own shutdown.
stop_service() {
  service="$1"
  patience="$2"
  dir="/run/s6/services/$service"
  s6-svc -d "$dir" || log "could not signal $service ($?)"
  if ! s6-svwait -d -t "$patience" "$dir"; then
    pid="$(s6-svstat -o pid "$dir" 2> /dev/null || true)"
    log "$service did not stop in time: $(s6-svstat "$dir" 2>&1)"
    if [ -n "$pid" ] && [ -r "/proc/$pid/status" ]; then
      log "$service signals: $(grep -E '^Sig(Blk|Ign|Cgt)' "/proc/$pid/status" | tr '\n' ' ')"
    fi
    s6-svc -k "$dir" || true
  fi
  log "$service is down"
}

stop() {
  stopping=1
  log "stopping"
  stop_service nginx 8000
  stop_service api 8000
  stop_service postgres 20000
  s6-svscanctl -t /run/s6/services || log "could not stop s6 ($?)"
}
trap stop TERM INT

while kill -0 "$svscan" 2> /dev/null; do
  wait "$svscan" || true
done

if [ "$stopping" -ne 1 ]; then
  log "s6 stopped by itself"
  exit 1
fi

waited=0
while [ "$waited" -lt 400 ] \
  && { [ -e "$PGDATA/postmaster.pid" ] || [ -e /run/nginx/nginx.pid ] || [ -S /run/blindspot/api.sock ]; }; do
  sleep 0.1
  waited=$((waited + 1))
done
log "stopped"
