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
FROM ${WOLFI_IMAGE} AS go-builder
ARG APK_REFRESH=dev
ARG GO_PACKAGE
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache "$GO_PACKAGE"
ENV GOPATH=/root/go GOBIN=/root/go/bin CGO_ENABLED=0 GOTOOLCHAIN=local
ARG FFUF_VERSION
ARG DALFOX_VERSION
RUN go install "github.com/ffuf/ffuf/v2@${FFUF_VERSION}" && \
    go install "github.com/hahwul/dalfox/v2@${DALFOX_VERSION}"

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
    apk add --no-cache "$PYTHON_PACKAGE" py3-pip "$NODE_PACKAGE" npm bash openssl ca-certificates procps

ARG WAFW00F_VERSION
ARG SCHEMATHESIS_VERSION
ARG RETIRE_VERSION
# A venv rather than --break-system-packages: Wolfi's python-3.14 marks the system install
# externally managed, same as the app image's own Python (Dockerfile, python stage).
RUN python3 -m venv /opt/pack-venv && \
    /opt/pack-venv/bin/pip install --no-cache-dir \
    "wafw00f==${WAFW00F_VERSION}" "schemathesis==${SCHEMATHESIS_VERSION}" && \
    npm install --global "retire@${RETIRE_VERSION}" && npm cache clean --force

COPY --from=go-builder /root/go/bin/ /usr/local/bin/
COPY --from=source-builder /opt/testssl /opt/testssl
COPY --from=source-builder /opt/commix /opt/commix
COPY --from=source-builder /opt/sstimap /opt/sstimap
COPY --from=source-builder /opt/graphw00f /opt/graphw00f
RUN /opt/pack-venv/bin/pip install --no-cache-dir -r /opt/sstimap/requirements.txt && \
    printf '#!/bin/sh\nexec /opt/pack-venv/bin/python3 /opt/commix/commix.py "$@"\n' > /usr/local/bin/commix && \
    printf '#!/bin/sh\nexec /opt/pack-venv/bin/python3 /opt/sstimap/sstimap.py "$@"\n' > /usr/local/bin/sstimap && \
    printf '#!/bin/sh\nexec /opt/pack-venv/bin/python3 /opt/graphw00f/main.py "$@"\n' > /usr/local/bin/graphw00f && \
    printf '#!/bin/sh\nexec /opt/testssl/testssl.sh "$@"\n' > /usr/local/bin/testssl.sh && \
    chmod +x /usr/local/bin/commix /usr/local/bin/sstimap /usr/local/bin/graphw00f /usr/local/bin/testssl.sh

ENV PATH=/opt/pack-venv/bin:$PATH HOME=/tmp
USER 65532:65532
