# shellcheck shell=sh
# Which certificate nginx serves, and how it gets there. The entrypoint uses this at start and the
# certsync service while the container runs. It is sourced, never run.
#
# The first of these that is there is used: your own (fullchain.pem and privkey.pem in /certs); the
# one the setup wizard got from Let's Encrypt, in /data/certs/acme; or a self-signed one.

# The tests point these at their own folders once this is sourced.
OWN_CERTS=/certs
ACME_CERTS=/data/certs/acme
TLS=/run/blindspot/tls
TLS_OWNER=nginx:nginx
NGINX_PID=/run/nginx/nginx.pid
CHAIN_FILE=fullchain.pem
KEY_FILE=privkey.pem
# Kept beside nginx's copy, to say where that came from: own, acme or selfsigned.
SOURCE_FILE=source
LAST_NOTICE=

# 0 when the certificate in $1 has not expired.
not_expired() {
  chain="$1"
  openssl x509 -in "$chain" -noout -checkend 0 > /dev/null 2>&1
  return $?
}

# 0 when the key in $2 belongs to the certificate in $1. A key with a passphrase is refused, not
# asked for.
key_matches() {
  chain="$1"
  key="$2"
  from_cert="$(openssl x509 -in "$chain" -noout -pubkey 2> /dev/null)" || return 1
  from_key="$(openssl pkey -in "$key" -passin pass: -pubout 2> /dev/null)" || return 1
  [ "$from_cert" = "$from_key" ]
  return $?
}

# Says what is in the folder for your own certificate, as one word: none, ready, incomplete (one
# file is missing, or is a link that leads nowhere in here) or unusable.
own_certificate() {
  chain="$OWN_CERTS/$CHAIN_FILE"
  key="$OWN_CERTS/$KEY_FILE"
  if [ -r "$chain" ] && [ -r "$key" ]; then
    if key_matches "$chain" "$key"; then echo ready; else echo unusable; fi
  elif [ -e "$chain" ] || [ -L "$chain" ] || [ -e "$key" ] || [ -L "$key" ]; then
    echo incomplete
  else
    echo none
  fi
  return 0
}

# Says why the files in your own folder are not used; $1 is what own_certificate said.
own_problem() {
  state="$1"
  unused="the certificate in $OWN_CERTS is not used:"
  case "$state" in
    incomplete) echo "$unused it needs both $CHAIN_FILE and $KEY_FILE, as files and not as links" ;;
    unusable) echo "$unused $KEY_FILE must be the key of $CHAIN_FILE, both PEM, without a passphrase" ;;
    *) ;;
  esac
  return 0
}

# 0 when the setup wizard's certificate is there, has not expired and has its key.
acme_usable() {
  chain="$ACME_CERTS/$CHAIN_FILE"
  key="$ACME_CERTS/$KEY_FILE"
  [ -s "$chain" ] && [ -s "$key" ] && not_expired "$chain" && key_matches "$chain" "$key"
  return $?
}

# Puts the certificate $2 and the key $3, which came from $1, where nginx reads them. Each file is
# replaced in one step.
install_certificate() {
  from="$1"
  chain="$2"
  key="$3"
  new_chain="$TLS/$CHAIN_FILE.new"
  new_key="$TLS/$KEY_FILE.new"
  cp "$key" "$new_key" && cp "$chain" "$new_chain" \
    && chown "$TLS_OWNER" "$new_key" "$new_chain" && chmod 0600 "$new_key" "$new_chain" \
    && mv "$new_key" "$TLS/$KEY_FILE" && mv "$new_chain" "$TLS/$CHAIN_FILE" \
    && echo "$from" > "$TLS/$SOURCE_FILE"
  return $?
}

# 0 when nginx's copy is not the certificate in $1 and the key in $2.
differs() {
  chain="$1"
  key="$2"
  ! cmp -s "$chain" "$TLS/$CHAIN_FILE" || ! cmp -s "$key" "$TLS/$KEY_FILE"
  return $?
}

reload_nginx() {
  if [ -r "$NGINX_PID" ] && kill -HUP "$(cat "$NGINX_PID")" 2> /dev/null; then
    echo "certsync: nginx is using it"
  fi
  return 0
}

# One look at what should be served; certsync takes one every few seconds. It says something when
# what it finds changes, not at every look.
sync_certificate() {
  own="$(own_certificate)"
  notice="$(own_problem "$own")"
  from=
  folder=
  if [ "$own" = ready ]; then
    from=own
    folder="$OWN_CERTS"
    not_expired "$folder/$CHAIN_FILE" || notice="the certificate in $OWN_CERTS has expired"
  elif [ "$own" != none ] && [ "$(cat "$TLS/$SOURCE_FILE" 2> /dev/null)" = own ]; then
    : # Your files are being replaced, or are wrong: what is served stays until they are right.
  elif acme_usable; then
    from=acme
    folder="$ACME_CERTS"
  fi
  if [ "$notice" != "$LAST_NOTICE" ]; then
    LAST_NOTICE="$notice"
    [ -z "$notice" ] || echo "certsync: $notice"
  fi
  if [ -n "$from" ] && differs "$folder/$CHAIN_FILE" "$folder/$KEY_FILE"; then
    echo "certsync: installing the certificate in $folder"
    install_certificate "$from" "$folder/$CHAIN_FILE" "$folder/$KEY_FILE" && reload_nginx
  fi
  return 0
}
