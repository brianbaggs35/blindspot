#!/usr/bin/env bash
# Upserts one tool pack's entry into images.lock.json (schema in backend/app/tools/docker/lock.py):
# an existing entry with the same id is replaced, in place, so re-running this after a later
# publish keeps the file's own ordering. Run once per pack after its multi-platform image is
# pushed and its digest is known.
#
# Usage: pack-lock-update.sh <lock-file> <id> <registry> <repository> <digest>
set -euo pipefail

lock_file="${1:?lock file}"
id="${2:?id}"
registry="${3:?registry}"
repository="${4:?repository}"
digest="${5:?digest}"

tmp="$(mktemp)"
jq \
  --arg id "$id" \
  --arg registry "$registry" \
  --arg repository "$repository" \
  --arg digest "$digest" \
  '
  ($id | ascii_downcase) as $id |
  {id: $id, registry: $registry, repository: $repository, digest: $digest, third_party: true} as $entry |
  .images |= (map(select(.id != $id)) + [$entry] | sort_by(.id))
  ' \
  "$lock_file" >"$tmp"
mv "$tmp" "$lock_file"
