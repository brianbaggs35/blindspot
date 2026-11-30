# syntax=docker/dockerfile:1
#
# The recon pack: subfinder, dnsx, httpx, katana, tlsx and naabu, the ProjectDiscovery tools most
# WSTG reconnaissance tests call out to. Each binary is built from a pinned upstream tag, cloned
# and built with `go build` against its own verified go.sum, never pulled as someone else's
# prebuilt image, so the pack's own supply chain is this Dockerfile and nothing else. Built on
# Chainguard's Wolfi, the same base as the app image (BLI-6).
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
ENV GOPATH=/root/go GOBIN=/root/go/bin CGO_ENABLED=1 GOTOOLCHAIN=auto

# tlsx has nothing Trivy flags, so its own go.sum needs no module bumped past it; it is still
# built from a clone with an explicit `go mod verify` rather than a bare `go install @tag`, so
# every binary here is built the same, auditable way: the modules it links are checked against
# go.sum's recorded hashes before anything compiles. The other five are built from their pinned
# tag with their vulnerable transitive modules raised past their fixed version: none of their
# upstreams has refreshed its own go.mod recently enough to clear what Trivy flags in the tagged
# release's go.sum.
ARG TLSX_VERSION
WORKDIR /src/tlsx
RUN git clone --branch "$TLSX_VERSION" --depth 1 https://github.com/projectdiscovery/tlsx.git . && \
    go mod download && \
    go mod verify && \
    go build -o /root/go/bin/tlsx ./cmd/tlsx

ARG SUBFINDER_VERSION
WORKDIR /src/subfinder
RUN git clone --branch "$SUBFINDER_VERSION" --depth 1 https://github.com/projectdiscovery/subfinder.git . && \
    go get github.com/klauspost/compress@v1.20.5 golang.org/x/net@v0.63.0 && \
    go mod tidy && \
    go mod verify && \
    go build -o /root/go/bin/subfinder ./cmd/subfinder

ARG DNSX_VERSION
WORKDIR /src/dnsx
RUN git clone --branch "$DNSX_VERSION" --depth 1 https://github.com/projectdiscovery/dnsx.git . && \
    go get github.com/klauspost/compress@v1.20.5 golang.org/x/crypto@v0.59.0 golang.org/x/net@v0.63.0 \
    golang.org/x/text@v0.44.0 && \
    go mod tidy && \
    go mod verify && \
    go build -o /root/go/bin/dnsx ./cmd/dnsx

ARG HTTPX_VERSION
WORKDIR /src/httpx
RUN git clone --branch "$HTTPX_VERSION" --depth 1 https://github.com/projectdiscovery/httpx.git . && \
    go get github.com/klauspost/compress@v1.20.5 golang.org/x/net@v0.63.0 && \
    go mod tidy && \
    go mod verify && \
    go build -o /root/go/bin/httpx ./cmd/httpx

ARG KATANA_VERSION
WORKDIR /src/katana
RUN git clone --branch "$KATANA_VERSION" --depth 1 https://github.com/projectdiscovery/katana.git . && \
    go get github.com/jackc/pgx/v5@v5.13.0 github.com/klauspost/compress@v1.20.5 golang.org/x/net@v0.63.0 && \
    go mod tidy && \
    go mod verify && \
    go build -o /root/go/bin/katana ./cmd/katana

ARG NAABU_VERSION
WORKDIR /src/naabu
RUN git clone --branch "$NAABU_VERSION" --depth 1 https://github.com/projectdiscovery/naabu.git . && \
    go get golang.org/x/net@v0.63.0 && \
    go mod tidy && \
    go mod verify && \
    go build -o /root/go/bin/naabu ./cmd/naabu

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
