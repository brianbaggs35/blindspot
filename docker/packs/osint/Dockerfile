# syntax=docker/dockerfile:1
#
# The OSINT pack: theHarvester, for the WSTG information-gathering tests that need to query
# public sources (search engines, certificate transparency, DNS) rather than the target itself.
# Built on Chainguard's Wolfi, the same base as the app image (BLI-6).
#
# theHarvester's browser-backed sources (Playwright) are not usable here: installing a Chromium
# alongside it would roughly double the image for sources most engagements don't need, so this
# pack installs theHarvester's own Python dependencies only. A source that needs a browser fails
# with its own message instead of silently returning nothing; the rest of theHarvester's sources
# (DNS, certificate transparency, search engines, Shodan, Censys) work normally.
#
# Build:  docker build -f docker/packs/osint/Dockerfile -t blindspot-pack-osint .
# Run:    docker run --rm blindspot-pack-osint theHarvester --help

ARG WOLFI_IMAGE=cgr.dev/chainguard/wolfi-base@sha256:be019c1c74fe69204a42c4e10bc4d886a49bf5403ffa74374ef7baa408fc9a26
ARG PYTHON_PACKAGE=python-3.14
ARG THEHARVESTER_VERSION=4.11.1

# ---- Install theHarvester and its dependencies into a venv ---------------------------------
FROM ${WOLFI_IMAGE} AS builder
ARG APK_REFRESH=dev
ARG PYTHON_PACKAGE
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache "$PYTHON_PACKAGE" py3-pip git

ARG THEHARVESTER_VERSION
# A venv rather than --break-system-packages: Wolfi's python-3.14 marks the system install
# externally managed, same as the app image's own Python (Dockerfile, python stage).
# theHarvester 4.11.1 pins exact, already-fixed versions of aiohttp, dnspython and certifi;
# the upgrade afterwards is a plain patch/minor bump of libraries theHarvester uses through
# their ordinary, stable APIs, not a dependency theHarvester itself needs pinned tightly.
RUN python3 -m venv /opt/pack-venv && \
    /opt/pack-venv/bin/pip install --no-cache-dir \
    "theHarvester @ git+https://github.com/laramies/theHarvester.git@${THEHARVESTER_VERSION}" && \
    /opt/pack-venv/bin/pip install --no-cache-dir --upgrade \
    "aiohttp>=3.14.5" "dnspython>=2.9.2" "certifi>=2026.11.20"

# ---- Runtime: the venv and nothing that built it --------------------------------------------
FROM ${WOLFI_IMAGE} AS runtime
ARG APK_REFRESH=dev
ARG PYTHON_PACKAGE
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache "$PYTHON_PACKAGE" ca-certificates

COPY --from=builder /opt/pack-venv /opt/pack-venv
ENV PATH=/opt/pack-venv/bin:$PATH HOME=/tmp
USER 65532:65532
