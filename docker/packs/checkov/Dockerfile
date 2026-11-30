# syntax=docker/dockerfile:1
#
# The Checkov pack: static analysis of Terraform, CloudFormation, Kubernetes manifests and other
# infrastructure-as-code, for the WSTG configuration tests that cover a target's deployment
# definitions rather than its running endpoints. Wolfi packages Checkov itself, so unlike the
# other packs there is no upstream build here; the daily-refreshed, digest-pinned base
# (BLI-6's own convention) is what keeps the build repeatable, since Wolfi keeps only the
# current version of each package.
#
# Build:  docker build -f docker/packs/checkov/Dockerfile -t blindspot-pack-checkov .
# Run:    docker run --rm blindspot-pack-checkov checkov --version

ARG WOLFI_IMAGE=cgr.dev/chainguard/wolfi-base@sha256:be019c1c74fe69204a42c4e10bc4d886a49bf5403ffa74374ef7baa408fc9a26

FROM ${WOLFI_IMAGE} AS runtime
ARG APK_REFRESH=dev
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache checkov ca-certificates

ENV HOME=/tmp
USER 65532:65532
