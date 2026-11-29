#!/bin/sh
# A stand-in for acme.sh in the tests: it prints what acme.sh prints, in the same order, and makes
# a self-signed certificate where --install-cert is told to put one. How it behaves comes from the
# provider key it is given (IONOS_SECRET, or CF_Token): a key that starts with "fail" makes the run
# fail, "slow" makes it take 30 seconds, "otherhost" installs a certificate for another name,
# "installfail" fails when asked to install, and anything else works.
set -eu

mode="${IONOS_SECRET:-${CF_Token:-ok}}"
action=""
domain=""
fullchain=""
key=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --issue | --renew | --install-cert | --version) action="$1" ;;
    -d) shift; domain="$1" ;;
    --fullchain-file) shift; fullchain="$1" ;;
    --key-file) shift; key="$1" ;;
    --home | --dns | --server | --accountemail) shift ;;
    *) ;;
  esac
  shift
done

say() { echo "[Sat Nov 29 16:00:00 UTC 2026] $*"; }

case "$action" in
  --version) echo "v3.1.7"; exit 0 ;;
  --install-cert)
    case "$mode" in
      installfail*)
        say "Error installing the certificate"
        exit 1
        ;;
      *) ;;
    esac
    name="$domain"
    case "$mode" in otherhost*) name="other.example.net" ;; *) ;; esac
    openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 90 \
      -subj "/CN=$name" -addext "subjectAltName=DNS:$name" -keyout "$key" -out "$fullchain" 2> /dev/null
    say "Installing cert to: $fullchain"
    exit 0
    ;;
  *) ;;
esac

say "Using CA: https://acme-staging-v02.api.letsencrypt.org/directory"
say "Calling the DNS API with the key $mode"
say "Creating domain key"
say "Single domain='$domain'"
say "Getting domain auth token for each domain"
say "Adding TXT value: Zm9v for domain: _acme-challenge.$domain"
say "The TXT record has been successfully added."
say "Let's check each DNS record now. Sleep 20 seconds first."
say "Checking $domain for _acme-challenge.$domain"
case "$mode" in
  fail*)
    say "Error add txt for domain:_acme-challenge.$domain"
    exit 1
    ;;
  slow*) sleep 30 ;;
  *) ;;
esac
say "Verifying: $domain"
say "Pending, The CA is processing your order, please wait. (1/30)"
say "Success"
say "Verification finished, beginning signing."
say "Downloading cert."
say "Cert success."
say "-----BEGIN CERTIFICATE-----"
say "Removing DNS records."
say "Removed: Success"
