# syntax=docker/dockerfile:1
#
# The recon pack: subfinder, dnsx, httpx, katana, tlsx and naabu, the ProjectDiscovery tools most
# WSTG reconnaissance tests call out to. Each binary is built from a pinned upstream tag with `go
# install`, never pulled as someone else's prebuilt image, so the pack's own supply chain is this
# Dockerfile and nothing else. Built on Chainguard's Wolfi, the same base as the app image (BLI-6).
#
# naabu's SYN scan needs CAP_NET_RAW. Blindspot's Docker runner never grants any capability
# (docs/how-to/docker.md), so only naabu's TCP/UDP connect scan (`-scan-type connect`, its
# default when it cannot open a raw socket) works here.
#
# Build:  docker build -f docker/packs/recon/Dockerfile -t blindspot-pack-recon .
# Run:    docker run --rm blindspot-pack-recon subfinder -version

ARG WOLFI_IMAGE=cgr.dev/chainguard/wolfi-base@sha256:be019c1c74fe69204a42c4e10bc4d886a49bf5403ffa74374ef7baa408fc9a26
ARG GO_PACKAGE=go-1.27

ARG SUBFINDER_VERSION=v2.17.0
ARG DNSX_VERSION=v1.3.1
ARG HTTPX_VERSION=v1.12.0
ARG KATANA_VERSION=v1.8.0
ARG TLSX_VERSION=v1.5.1
ARG NAABU_VERSION=v2.7.0

# ---- Build each binary from its pinned tag -------------------------------------------------
FROM ${WOLFI_IMAGE} AS builder
ARG APK_REFRESH=dev
ARG GO_PACKAGE
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache "$GO_PACKAGE" git libpcap-dev build-base
ENV GOPATH=/root/go GOBIN=/root/go/bin CGO_ENABLED=1 GOTOOLCHAIN=local

ARG SUBFINDER_VERSION
ARG DNSX_VERSION
ARG HTTPX_VERSION
ARG KATANA_VERSION
ARG TLSX_VERSION
ARG NAABU_VERSION
RUN go install "github.com/projectdiscovery/subfinder/v2/cmd/subfinder@${SUBFINDER_VERSION}" && \
    go install "github.com/projectdiscovery/dnsx/cmd/dnsx@${DNSX_VERSION}" && \
    go install "github.com/projectdiscovery/httpx/cmd/httpx@${HTTPX_VERSION}" && \
    go install "github.com/projectdiscovery/katana/cmd/katana@${KATANA_VERSION}" && \
    go install "github.com/projectdiscovery/tlsx/cmd/tlsx@${TLSX_VERSION}" && \
    go install "github.com/projectdiscovery/naabu/v2/cmd/naabu@${NAABU_VERSION}"

# ---- Runtime: the binaries and nothing that built them -----------------------------------
FROM ${WOLFI_IMAGE} AS runtime
ARG APK_REFRESH=dev
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache libpcap ca-certificates

COPY --from=builder /root/go/bin/ /usr/local/bin/

# The runner always runs as this user with a read-only root filesystem (docs/how-to/docker.md);
# HOME points at the one writable path a tool might default to for its own cache or config.
ENV HOME=/tmp
USER 65532:65532
