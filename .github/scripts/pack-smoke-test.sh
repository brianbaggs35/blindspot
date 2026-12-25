#!/usr/bin/env bash
# Checks that every tool in a pack image starts and says something back: BLI-28's acceptance
# criterion that each Docker-mode tool is verified in CI. Given an image and a list of
# "binary:args..." probes (args space-separated, joined with a comma so this stays one shell
# word per probe), runs each as the pack's own Docker runner would (the image's entrypoint
# replaced by the binary, as app/tools/docker/runner.py does), and fails if a probe's container
# could not even be created, printed nothing at all or ended with 126 or 127 (something it needs
# cannot be run). A tool's own exit code is otherwise not checked:
# many of these print their version to stderr and still exit non-zero for an unrecognised flag,
# which is not the failure this check is for.
#
# Usage: pack-smoke-test.sh <image> <binary:arg,arg,...> [<binary:arg,arg,...> ...]
set -euo pipefail

image="${1:?image}"
shift
if [[ "$#" -eq 0 ]]; then
  echo "::error::No probes given."
  exit 1
fi

failed=0
for probe in "$@"; do
  binary="${probe%%:*}"
  rest="${probe#*:}"
  args=()
  if [[ "$rest" != "$probe" && -n "$rest" ]]; then
    IFS=',' read -r -a args <<<"$rest"
  fi
  echo "::group::$binary ${args[*]:-}"
  if output="$(docker run --rm --entrypoint "$binary" "$image" "${args[@]}" 2>&1)"; then
    status=0
  else
    status=$?
  fi
  echo "$output"
  echo "::endgroup::"
  if [[ -z "$output" ]]; then
    echo "::error::$binary printed nothing (exit $status)."
    failed=1
  elif [[ "$status" == 126 || "$status" == 127 ]]; then
    # What a shell or Docker answers when a program, or one it starts, cannot be run.
    echo "::error::$binary could not be started (exit $status)."
    failed=1
  fi
done

exit "$failed"
