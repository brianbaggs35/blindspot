# syntax=docker/dockerfile:1
#
# The web pack: the tools most WSTG web-application tests call out to, on one Wolfi base
# (BLI-6's). Go binaries are built from pinned tags with `go install`; the rest are installed
# from their own pinned release, since none of them has an upstream Wolfi package:
#
#   ffuf        fuzzer                     go install, pinned tag
#   dalfox      XSS scanner                go install, pinned tag
#   testssl.sh  TLS/cipher audit           pinned tag, it is a shell script + openssl
#   wafw00f     WAF fingerprinting         pinned release from PyPI
#   schemathesis OpenAPI/Schema fuzzing    pinned release from PyPI
#   retire      JS library vulnerabilities pinned release from npm
#   commix      command-injection probe    pinned tag, pure-stdlib Python
#   sstimap     SSTI probe                 pinned tag (not on PyPI: the PyPI name is quarantined)
#   graphw00f   GraphQL engine fingerprint pinned tag
#
# Build:  docker build -f docker/packs/web/Dockerfile -t blindspot-pack-web .
# Run:    docker run --rm blindspot-pack-web ffuf -V

ARG WOLFI_IMAGE=cgr.dev/chainguard/wolfi-base@sha256:be019c1c74fe69204a42c4e10bc4d886a49bf5403ffa74374ef7baa408fc9a26
ARG GO_PACKAGE=go-1.27
ARG PYTHON_PACKAGE=python-3.14
ARG NODE_PACKAGE=nodejs-24

ARG FFUF_VERSION=v2.3.0
ARG DALFOX_VERSION=v2.13.1
ARG TESTSSL_VERSION=v3.2.5
ARG WAFW00F_VERSION=2.4.2
ARG SCHEMATHESIS_VERSION=4.34.4
ARG RETIRE_VERSION=6.1.2
ARG COMMIX_VERSION=v4.1
ARG SSTIMAP_VERSION=v1.4
ARG GRAPHW00F_VERSION=1.2.1

# ---- Go binaries ----------------------------------------------------------------------------
# Built from their pinned tags, with their vulnerable transitive modules raised past their fixed
# version: neither project has refreshed its own go.mod recently enough to clear what Trivy flags
# in the tagged release's go.sum. Rather than run `go get`/`go mod tidy` live at build time (a
# version Sonar can't call "locked", since nothing fixes what they will resolve to ahead of the
# build), this repo commits each one's already-resolved go.mod/go.sum under gomod/<tool>,
# generated once by running that same `go get`+`go mod tidy` outside the build and copying its
# result here. `go mod download`+`go mod verify` then check every module against those files'
# recorded hashes before anything compiles.
FROM ${WOLFI_IMAGE} AS go-builder
ARG APK_REFRESH=dev
ARG GO_PACKAGE
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache "$GO_PACKAGE" git
ENV GOPATH=/root/go GOBIN=/root/go/bin CGO_ENABLED=0 GOTOOLCHAIN=auto

ARG FFUF_VERSION
WORKDIR /src/ffuf
RUN git clone --branch "$FFUF_VERSION" --depth 1 https://github.com/ffuf/ffuf.git .
COPY docker/packs/web/gomod/ffuf/go.mod docker/packs/web/gomod/ffuf/go.sum ./
RUN go mod download && \
    go mod verify && \
    go build -o /root/go/bin/ffuf .

ARG DALFOX_VERSION
WORKDIR /src/dalfox
RUN git clone --branch "$DALFOX_VERSION" --depth 1 https://github.com/hahwul/dalfox.git .
COPY docker/packs/web/gomod/dalfox/go.mod docker/packs/web/gomod/dalfox/go.sum ./
RUN go mod download && \
    go mod verify && \
    go build -o /root/go/bin/dalfox .

# ---- Tools fetched from a pinned tag, with nothing left over to build them --------------------
FROM ${WOLFI_IMAGE} AS source-builder
ARG APK_REFRESH=dev
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache git
ARG TESTSSL_VERSION
ARG COMMIX_VERSION
ARG SSTIMAP_VERSION
ARG GRAPHW00F_VERSION
RUN git clone --branch "$TESTSSL_VERSION" --depth 1 https://github.com/testssl/testssl.sh.git /opt/testssl && \
    git clone --branch "$COMMIX_VERSION" --depth 1 https://github.com/commixproject/commix.git /opt/commix && \
    git clone --branch "$SSTIMAP_VERSION" --depth 1 https://github.com/vladko312/SSTImap.git /opt/sstimap && \
    git clone --branch "$GRAPHW00F_VERSION" --depth 1 https://github.com/dolevf/graphw00f.git /opt/graphw00f && \
    find /opt/testssl /opt/commix /opt/sstimap /opt/graphw00f -name .git -type d -prune -exec rm -rf {} +

# ---- Runtime ---------------------------------------------------------------------------------
FROM ${WOLFI_IMAGE} AS runtime
ARG APK_REFRESH=dev
ARG PYTHON_PACKAGE
ARG NODE_PACKAGE
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && \
    apk add --no-cache "$PYTHON_PACKAGE" uv "$NODE_PACKAGE" npm bash openssl ca-certificates procps
ENV VIRTUAL_ENV=/opt/pack-venv UV_PYTHON_DOWNLOADS=never UV_PYTHON_PREFERENCE=only-system \
    UV_LINK_MODE=copy

ARG WAFW00F_VERSION
ARG SCHEMATHESIS_VERSION
ARG RETIRE_VERSION
# uv rather than Wolfi's py3-pip: py3-pip pulls in a second, unwanted Python (3.13) as a
# dependency, and the Trivy scan picks up the vulnerable setuptools wheel its ensurepip bundles
# (CVE-2025-47273). uv's venvs carry no pip or setuptools at all, so there is nothing to patch.
RUN uv venv --python python3 "$VIRTUAL_ENV" && \
    uv pip install --no-cache --no-build \
    "wafw00f==${WAFW00F_VERSION}" "schemathesis==${SCHEMATHESIS_VERSION}" && \
    npm install --global --ignore-scripts "retire@${RETIRE_VERSION}" && npm cache clean --force

COPY --from=go-builder /root/go/bin/ /usr/local/bin/
COPY --from=source-builder /opt/testssl /opt/testssl
COPY --from=source-builder /opt/commix /opt/commix
COPY --from=source-builder /opt/sstimap /opt/sstimap
COPY --from=source-builder /opt/graphw00f /opt/graphw00f
# SSTImap's own requirements.txt pins its 5 dependencies with "~=" ranges, which resolve fine but
# aren't exact, locked versions; its requests/urllib3 floors are also old and already fixed
# upstream. Installing the same 5 packages directly, each pinned exact, replaces both: argparse,
# mechanize and html5lib at SSTImap's own tested versions, requests and urllib3 at their current,
# already-patched release (commix and graphw00f use all five through ordinary, stable HTTP APIs,
# nothing that needs them pinned any tighter than that).
RUN uv pip install --no-cache --no-build \
    "argparse==1.4.0" "mechanize==0.4.11" "html5lib==1.1" "requests==2.34.2" "urllib3==2.8.0" && \
    printf '#!/bin/sh\nexec /opt/pack-venv/bin/python3 /opt/commix/commix.py "$@"\n' > /usr/local/bin/commix && \
    printf '#!/bin/sh\nexec /opt/pack-venv/bin/python3 /opt/sstimap/sstimap.py "$@"\n' > /usr/local/bin/sstimap && \
    printf '#!/bin/sh\nexec /opt/pack-venv/bin/python3 /opt/graphw00f/main.py "$@"\n' > /usr/local/bin/graphw00f && \
    printf '#!/bin/sh\nexec /opt/testssl/testssl.sh "$@"\n' > /usr/local/bin/testssl.sh && \
    chmod +x /usr/local/bin/commix /usr/local/bin/sstimap /usr/local/bin/graphw00f /usr/local/bin/testssl.sh

ENV PATH=/opt/pack-venv/bin:$PATH HOME=/tmp
USER 65532:65532
