# syntax=docker/dockerfile:1
#
# The Checkov pack: static analysis of Terraform, CloudFormation, Kubernetes manifests and other
# infrastructure-as-code, for the WSTG configuration tests that cover a target's deployment
# definitions rather than its running endpoints. Installed from PyPI into a venv, pinned to a
# known version, rather than from Wolfi's own `checkov` package: that package's last build
# vendors an old GitPython, aiohttp and urllib3 with several known CVEs already fixed upstream,
# and Wolfi had not cut a new build as of this writing. pip resolves checkov's own dependencies
# fresh at build time, the same freshness the digest-pinned, daily-refreshed base gives every
# other package here.
#
# Build:  docker build -f docker/packs/checkov/Dockerfile -t blindspot-pack-checkov .
# Run:    docker run --rm blindspot-pack-checkov checkov --version

ARG WOLFI_IMAGE=cgr.dev/chainguard/wolfi-base@sha256:be019c1c74fe69204a42c4e10bc4d886a49bf5403ffa74374ef7baa408fc9a26
ARG PYTHON_PACKAGE=python-3.14
ARG CHECKOV_VERSION=3.4.11

# ---- Install Checkov into a venv ---------------------------------------------------------------
FROM ${WOLFI_IMAGE} AS builder
ARG APK_REFRESH=dev
ARG PYTHON_PACKAGE
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache "$PYTHON_PACKAGE" uv
ENV VIRTUAL_ENV=/opt/pack-venv UV_PYTHON_DOWNLOADS=never UV_PYTHON_PREFERENCE=only-system \
    UV_LINK_MODE=copy

# uv rather than Wolfi's py3-pip: py3-pip pulls in a second, unwanted Python (3.13) as a
# dependency, and the Trivy scan picks up the vulnerable setuptools wheel its ensurepip bundles
# (CVE-2025-47273). uv's venvs carry no pip or setuptools at all, so there is nothing to patch.
ARG CHECKOV_VERSION
RUN uv venv --python python3 "$VIRTUAL_ENV" && \
    uv pip install --no-cache --no-build "checkov==${CHECKOV_VERSION}"

# ---- Runtime: the venv and nothing that built it ------------------------------------------------
FROM ${WOLFI_IMAGE} AS runtime
ARG APK_REFRESH=dev
ARG PYTHON_PACKAGE
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache "$PYTHON_PACKAGE" ca-certificates

COPY --from=builder /opt/pack-venv /opt/pack-venv
ENV PATH=/opt/pack-venv/bin:$PATH HOME=/tmp
USER 65532:65532
