# syntax=docker/dockerfile:1
#
# One container holds everything: nginx (TLS), the API, PostgreSQL 19 on a unix socket, and the
# whole pentest tool pack (recon, web, OSINT, deserialization and IaC-scan tools), supervised by
# s6. Built on Chainguard's Wolfi, which is rebuilt daily with fixes; every package is upgraded
# at build time, so nothing comes from a stale layer.
#
# The tool pack (BLI-72) was briefly 5 separate images (BLI-28); it is folded back into this one
# image so there is exactly one `blindspot` package to pull. The Docker tool runner still starts
# a fresh, throwaway container per tool call — the isolation boundary between a pentest tool and
# the app's own secrets and database — it just uses this image for that instead of a small one
# per pack. The real cost of folding it in: this image is now noticeably bigger and its Trivy/CVE
# surface is wider (a JDK, five separate Python venvs, a Ruby, global npm packages and the
# scanners that read imported code all live in it now, even though none of that runs during the
# app's own normal operation). The scanners and Nuclei's templates add well over a gigabyte (BLI-70).
#
# Build:  docker build --target runtime -t blindspot .
# Run:    see compose.yaml (or .github/scripts/run-container.sh for the hardened flags)

# The base image is pinned by digest; Dependabot's docker updates keep the digest current.
ARG WOLFI_IMAGE=cgr.dev/chainguard/wolfi-base@sha256:0832f44406b8c9adac5783a829e2cae1daa7a7f32f56e61135f13151995385fc

# The lowest versions the image may be built with (BLI-60). `apk add` refuses to install anything
# older, so a base image or repository that falls behind fails the build instead of shipping an
# old Python, nginx or PostgreSQL. CI uses the same Python and PostgreSQL, and
# .github/scripts/check-runtime-versions.sh checks they agree and that the running container has them.
ARG PYTHON_VERSION=3.15.3
ARG NGINX_VERSION=1.31.11
ARG POSTGRES_VERSION=19.0

# Tool pack versions (BLI-72, formerly BLI-28's 5 separate packs).
ARG GO_PACKAGE=go-1.27
ARG RUST_PACKAGE=rust-1.101
ARG NODE_PACKAGE=nodejs-26
ARG RUBY_PACKAGE=ruby-4.0
ARG JDK_PACKAGE=openjdk-11
# Java 8 on purpose: ysoserial reaches into the JDK's own classes to build its payloads, and newer
# releases refuse that or have changed those classes, so most gadget chains build nothing there.
ARG JRE_PACKAGE=openjdk-8-jre

ARG SUBFINDER_VERSION=v2.17.0
ARG DNSX_VERSION=v1.3.1
ARG HTTPX_VERSION=v1.13.1
ARG KATANA_VERSION=v1.9.0
ARG TLSX_VERSION=v1.5.4
ARG NAABU_VERSION=v2.8.0
ARG FFUF_VERSION=v2.3.0
ARG DALFOX_VERSION=v3.4.0
ARG TESTSSL_VERSION=v3.2.5
ARG WAFW00F_VERSION=2.4.2
ARG SCHEMATHESIS_VERSION=4.36.5
ARG RETIRE_VERSION=6.1.3
ARG COMMIX_VERSION=v4.2
ARG SSTIMAP_VERSION=v1.4
ARG GRAPHW00F_VERSION=1.2.1
ARG SQLMAP_VERSION=1.10.12
ARG THEHARVESTER_VERSION=4.11.1
# WhatWeb and the gems its Ruby does not come with, and Wapiti (from PyPI).
ARG WHATWEB_VERSION=v0.6.4
ARG ADDRESSABLE_VERSION=2.10.0
ARG PUBLIC_SUFFIX_VERSION=7.1.0
ARG GETOPTLONG_VERSION=0.2.1
ARG WAPITI_VERSION=3.3.8
ARG CHECKOV_VERSION=3.4.18
ARG YSOSERIAL_VERSION=v0.0.6
# The scanners that Wolfi stopped updating (it still packages Gitleaks, Grype, Nuclei, OSV-Scanner
# and Syft, so those come from there), and Nuclei's checks.
ARG TRIVY_VERSION=v0.77.0
ARG TRUFFLEHOG_VERSION=v3.101.0
ARG SEMGREP_VERSION=1.190.0
# Semgrep asks for exactly the MCP release with a known flaw (CVE-2026-115563); this one fixes it.
ARG SEMGREP_MCP_VERSION=1.30.0
ARG NUCLEI_TEMPLATES_VERSION=v10.5.5

# ---- The web app ---------------------------------------------------------------------------
FROM ${WOLFI_IMAGE} AS web
ARG APK_REFRESH=dev
ARG NODE_PACKAGE
# Wolfi keeps only the current version of each package, so versions cannot be pinned here; the
# build is repeatable through the daily refresh and the digest-pinned base instead.
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache "$NODE_PACKAGE" npm
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- The API's Python environment ---------------------------------------------------------
FROM ${WOLFI_IMAGE} AS python
ARG APK_REFRESH=dev
ARG PYTHON_VERSION
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache "python-3.15>=${PYTHON_VERSION}" uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON_PREFERENCE=only-system \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy
WORKDIR /src/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-build

# ---- Tool pack: Go binaries (recon + web) -------------------------------------------------
# Built from pinned tags against each one's own committed, pre-resolved go.mod/go.sum (see
# docker/toolpacks/gomod/<tool>): a version Sonar can call "locked", since nothing fixes what a
# live `go get`/`go mod tidy` would resolve to ahead of the build. `go mod download`+`go mod
# verify` then check every module against those files' recorded hashes before anything compiles.
FROM ${WOLFI_IMAGE} AS go-pack-builder
ARG APK_REFRESH=dev
ARG GO_PACKAGE
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache "$GO_PACKAGE" build-base git libpcap-dev
ENV GOPATH=/root/go GOBIN=/root/go/bin CGO_ENABLED=1 GOTOOLCHAIN=auto

ARG TLSX_VERSION
WORKDIR /src/tlsx
RUN git clone --branch "$TLSX_VERSION" --depth 1 https://github.com/projectdiscovery/tlsx.git .
COPY docker/toolpacks/gomod/tlsx/go.mod docker/toolpacks/gomod/tlsx/go.sum ./
RUN go mod download && \
    go mod verify && \
    go build -o /root/go/bin/tlsx ./cmd/tlsx

ARG SUBFINDER_VERSION
WORKDIR /src/subfinder
RUN git clone --branch "$SUBFINDER_VERSION" --depth 1 https://github.com/projectdiscovery/subfinder.git .
COPY docker/toolpacks/gomod/subfinder/go.mod docker/toolpacks/gomod/subfinder/go.sum ./
RUN go mod download && \
    go mod verify && \
    go build -o /root/go/bin/subfinder ./cmd/subfinder

ARG DNSX_VERSION
WORKDIR /src/dnsx
RUN git clone --branch "$DNSX_VERSION" --depth 1 https://github.com/projectdiscovery/dnsx.git .
COPY docker/toolpacks/gomod/dnsx/go.mod docker/toolpacks/gomod/dnsx/go.sum ./
RUN go mod download && \
    go mod verify && \
    go build -o /root/go/bin/dnsx ./cmd/dnsx

ARG HTTPX_VERSION
WORKDIR /src/httpx
RUN git clone --branch "$HTTPX_VERSION" --depth 1 https://github.com/projectdiscovery/httpx.git .
COPY docker/toolpacks/gomod/httpx/go.mod docker/toolpacks/gomod/httpx/go.sum ./
RUN go mod download && \
    go mod verify && \
    go build -o /root/go/bin/httpx ./cmd/httpx

ARG KATANA_VERSION
WORKDIR /src/katana
RUN git clone --branch "$KATANA_VERSION" --depth 1 https://github.com/projectdiscovery/katana.git .
COPY docker/toolpacks/gomod/katana/go.mod docker/toolpacks/gomod/katana/go.sum ./
RUN go mod download && \
    go mod verify && \
    go build -o /root/go/bin/katana ./cmd/katana

ARG NAABU_VERSION
WORKDIR /src/naabu
RUN git clone --branch "$NAABU_VERSION" --depth 1 https://github.com/projectdiscovery/naabu.git .
COPY docker/toolpacks/gomod/naabu/go.mod docker/toolpacks/gomod/naabu/go.sum ./
RUN go mod download && \
    go mod verify && \
    go build -o /root/go/bin/naabu ./cmd/naabu

ARG FFUF_VERSION
WORKDIR /src/ffuf
RUN git clone --branch "$FFUF_VERSION" --depth 1 https://github.com/ffuf/ffuf.git .
COPY docker/toolpacks/gomod/ffuf/go.mod docker/toolpacks/gomod/ffuf/go.sum ./
RUN go mod download && \
    go mod verify && \
    go build -ldflags "-X github.com/ffuf/ffuf/v2/pkg/ffuf.VERSION=${FFUF_VERSION#v} \
        -X github.com/ffuf/ffuf/v2/pkg/ffuf.VERSION_APPENDIX=" -o /root/go/bin/ffuf .

# Trivy and TruffleHog are built from their release tags, as the tools above are. Trivy's go.mod
# is replaced by one with patched libraries, and without the two modules only its tests need
# (testdocker, which pulls in the old github.com/docker/docker with flaws that have no fix);
# TruffleHog's needs no change.
ARG TRIVY_VERSION
WORKDIR /src/trivy
RUN git clone --branch "$TRIVY_VERSION" --depth 1 https://github.com/aquasecurity/trivy.git .
COPY docker/toolpacks/gomod/trivy/go.mod docker/toolpacks/gomod/trivy/go.sum ./
RUN go mod download && \
    go mod verify && \
    CGO_ENABLED=0 go build -ldflags "-s -w \
        -X github.com/aquasecurity/trivy/pkg/version/app.ver=${TRIVY_VERSION#v}" \
        -o /root/go/lib/trivy ./cmd/trivy

ARG TRUFFLEHOG_VERSION
WORKDIR /src/trufflehog
RUN git clone --branch "$TRUFFLEHOG_VERSION" --depth 1 \
        https://github.com/trufflesecurity/trufflehog.git . && \
    go mod download && \
    go mod verify && \
    CGO_ENABLED=0 go build -ldflags "-s -w \
        -X github.com/trufflesecurity/trufflehog/v3/pkg/version.BuildVersion=${TRUFFLEHOG_VERSION#v}" \
        -o /root/go/bin/trufflehog .

# ---- Tool pack: Dalfox (XSS), a Rust program since version 3 -------------------------------
# Built from the pinned tag with its own committed Cargo.lock, so --locked fixes every crate and
# its recorded checksum. Upstream's release profile optimises the whole program as one unit, which
# alone takes about twenty minutes on a CI runner, so Cargo's usual parallel units are used.
FROM ${WOLFI_IMAGE} AS dalfox-pack-builder
ARG APK_REFRESH=dev
ARG RUST_PACKAGE
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache "$RUST_PACKAGE" build-base git
ARG DALFOX_VERSION
WORKDIR /src/dalfox
RUN git clone --branch "$DALFOX_VERSION" --depth 1 https://github.com/hahwul/dalfox.git . && \
    CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16 \
    cargo build --release --locked --bin dalfox && \
    cp target/release/dalfox /opt/dalfox

# ---- Tool pack: tools fetched from a pinned tag, nothing left over to build them ----------
FROM ${WOLFI_IMAGE} AS source-pack-builder
ARG APK_REFRESH=dev
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache git
ARG TESTSSL_VERSION
ARG COMMIX_VERSION
ARG SSTIMAP_VERSION
ARG GRAPHW00F_VERSION
ARG SQLMAP_VERSION
ARG NUCLEI_TEMPLATES_VERSION
ARG WHATWEB_VERSION
RUN git clone --branch "$TESTSSL_VERSION" --depth 1 https://github.com/testssl/testssl.sh.git /opt/testssl && \
    git clone --branch "$COMMIX_VERSION" --depth 1 https://github.com/commixproject/commix.git /opt/commix && \
    git clone --branch "$SSTIMAP_VERSION" --depth 1 https://github.com/vladko312/SSTImap.git /opt/sstimap && \
    git clone --branch "$GRAPHW00F_VERSION" --depth 1 https://github.com/dolevf/graphw00f.git /opt/graphw00f && \
    git clone --branch "$SQLMAP_VERSION" --depth 1 https://github.com/sqlmapproject/sqlmap.git /opt/sqlmap && \
    git clone --branch "$NUCLEI_TEMPLATES_VERSION" --depth 1 \
        https://github.com/projectdiscovery/nuclei-templates.git /opt/nuclei-templates && \
    git clone --branch "$WHATWEB_VERSION" --depth 1 https://github.com/urbanadventurer/WhatWeb.git /opt/whatweb && \
    rm -rf /opt/whatweb/test /opt/whatweb/plugin-development /opt/whatweb/plugins-disabled && \
    find /opt/testssl /opt/commix /opt/sstimap /opt/graphw00f /opt/sqlmap /opt/nuclei-templates /opt/whatweb \
        -name .git -type d -prune -exec rm -rf {} +

# ---- Tool pack: the gems WhatWeb needs that its Ruby does not come with --------------------
FROM ${WOLFI_IMAGE} AS whatweb-gems-builder
ARG APK_REFRESH=dev
ARG RUBY_PACKAGE
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache "$RUBY_PACKAGE"
ARG ADDRESSABLE_VERSION
ARG PUBLIC_SUFFIX_VERSION
ARG GETOPTLONG_VERSION
# All three are plain Ruby. Each is named with its exact version, so none pulls in another.
RUN gem install --no-document --ignore-dependencies --install-dir=/opt/whatweb-gems \
    "public_suffix:${PUBLIC_SUFFIX_VERSION}" "addressable:${ADDRESSABLE_VERSION}" \
    "getoptlong:${GETOPTLONG_VERSION}"

# ---- Tool pack: ysoserial, built from source at its one tagged release --------------------
# The build needs an older JDK than the one it runs on: ysoserial's JenkinsListener class uses
# java.rmi.activation, which JEP 407 removed from the JDK entirely in 17. 11 is the newest JDK
# that still has it; it targets Java 8 bytecode, which is what runs it (JRE_PACKAGE).
# ysoserial only generates a payload; it never deserializes one, so this build carries no risk of
# the gadget chains it builds actually running inside Blindspot's own container.
FROM ${WOLFI_IMAGE} AS ysoserial-pack-builder
ARG APK_REFRESH=dev
ARG JDK_PACKAGE
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache "$JDK_PACKAGE" git maven-3.10
ARG YSOSERIAL_VERSION
WORKDIR /src
# Wolfi's openjdk packages do not put javac on PATH, so JAVA_HOME is found by searching the JVM's
# own install directory rather than `command -v javac`, which finds nothing.
#
# ysoserial's pom.xml pins javax.interceptor:javax.interceptor-api to "3.1", a version that was
# never published under that groupId on Maven Central or in the jenkins repo it also declares
# (Central's own metadata tops out at 1.2.2; this looks like a typo that has sat unnoticed in the
# one tagged release since 2021). 1.2.2 is the newest real release and the one the pom's other,
# Java-EE-6-era dependencies (weld-core, jboss-interceptor) were actually built against, so the
# first patch below repoints just that one dependency at it before building. The pom also tells
# the compiler plugin to target Java 6; the second patch raises it to 8, a target every modern JDK
# still accepts. The third patch rewrites the assembly plugin's config from the singular
# <descriptor> element to the plural <descriptors>: the plugin version Maven resolves here is
# unpinned, and modern maven-assembly-plugin releases (3.0.0+) reject <descriptor> outright, while
# <descriptors> has always been accepted.
#
# Several of ysoserial's old dependencies (javassist 3.18, jboss-marshalling, xnio) declare a
# system-scoped dependency on ${java.home}/../lib/tools.jar, a file only JDK 8 has. Maven checks
# the path while it collects dependencies and prints a "[WARNING] 1 problem was encountered while
# building the effective model" line for each, a screenful of alarming but harmless noise (BLI-74).
# Nothing here uses tools.jar, so an empty one is put where they look for it; it exists only in
# this build stage and never reaches the image.
#
# settings.xml mirrors Central through Google's read-through cache, which doesn't impose
# Central's own per-IP rate limit; the "jenkins" repo ysoserial's pom declares separately (it
# hosts org.jenkins-ci.main:remoting, which Central never carried) is excluded, so it still
# resolves from repo.jenkins-ci.org directly. The cache mount keeps already-downloaded artifacts
# across retries and across builds, so a rate limit or a network blip only costs the artifacts it
# actually failed on, not the whole tree.
RUN mkdir -p /root/.m2 && \
    printf '%s\n' \
    '<settings>' \
    '  <mirrors>' \
    '    <mirror>' \
    '      <id>google-maven-central</id>' \
    '      <mirrorOf>*,!jenkins</mirrorOf>' \
    '      <url>https://maven-central.storage-download.googleapis.com/maven2</url>' \
    '    </mirror>' \
    '  </mirrors>' \
    '</settings>' \
    > /root/.m2/settings.xml
RUN --mount=type=cache,target=/root/.m2/repository,sharing=locked \
    git clone --branch "$YSOSERIAL_VERSION" --depth 1 https://github.com/frohoff/ysoserial.git . && \
    sed -i \
    -e '\#<artifactId>javax.interceptor-api</artifactId>#,+1 s#<version>3.1</version>#<version>1.2.2</version>#' \
    pom.xml && \
    sed -i \
    -e '\#<artifactId>maven-compiler-plugin</artifactId>#,\#</plugin>#{' \
    -e 's#<source>1.6</source>#<source>8</source>#' \
    -e 's#<target>1.6</target>#<target>8</target>#' \
    -e '}' \
    pom.xml && \
    sed -i \
    -e 's#<descriptor>assembly.xml</descriptor>#<descriptors><descriptor>assembly.xml</descriptor></descriptors>#' \
    pom.xml && \
    javac_path="$(find /usr/lib/jvm -maxdepth 3 -name javac -type f -print -quit)" && \
    test -n "$javac_path" && \
    java_home="$(dirname "$(dirname "$javac_path")")" && \
    export JAVA_HOME="$java_home" PATH="$java_home/bin:$PATH" && \
    tools_jar="$(dirname "$java_home")/lib/tools.jar" && \
    mkdir -p "$(dirname "$tools_jar")" /tmp/no-classes && \
    jar cf "$tools_jar" -C /tmp/no-classes . && \
    built=0 && \
    for attempt in 1 2 3 4 5; do \
        if mvn --batch-mode --no-transfer-progress -U clean package -DskipTests -Dgpg.skip=true; then \
            built=1; \
            break; \
        fi; \
        echo "mvn build failed (attempt $attempt/5), likely Maven Central rate-limiting; retrying" >&2; \
        sleep $((attempt * 45)); \
    done && \
    test "$built" = 1 && \
    cp target/ysoserial-*-all.jar /opt/ysoserial.jar

# ---- Tool pack: Checkov, in its own venv ---------------------------------------------------
# From PyPI, pinned, rather than Wolfi's own `checkov` package: that package's last build vendors
# an old GitPython, aiohttp and urllib3 with several known CVEs already fixed upstream, and Wolfi
# had not cut a new build as of this writing.
FROM ${WOLFI_IMAGE} AS checkov-pack-builder
ARG APK_REFRESH=dev
ARG PYTHON_VERSION
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache "python-3.15>=${PYTHON_VERSION}" uv
ENV UV_PYTHON_DOWNLOADS=never UV_PYTHON_PREFERENCE=only-system UV_LINK_MODE=copy
ARG CHECKOV_VERSION
# uv rather than Wolfi's py3-pip: py3-pip pulls in a second, unwanted Python as a dependency, and
# the Trivy scan picks up the vulnerable setuptools wheel its ensurepip bundles (CVE-2025-47273).
# uv's venvs carry no pip or setuptools at all, so there is nothing to patch. Each tool pack gets
# its own venv rather than sharing one, since their pinned transitive dependencies (requests,
# urllib3, aiohttp) don't all agree on the same exact version.
RUN uv venv --python python3 /opt/venvs/checkov && \
    VIRTUAL_ENV=/opt/venvs/checkov uv pip install --no-cache --no-build "checkov==${CHECKOV_VERSION}"

# ---- Semgrep, in its own venv -------------------------------------------------------------
FROM ${WOLFI_IMAGE} AS semgrep-pack-builder
ARG APK_REFRESH=dev
ARG PYTHON_VERSION
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache "python-3.15>=${PYTHON_VERSION}" uv
ENV UV_PYTHON_DOWNLOADS=never UV_PYTHON_PREFERENCE=only-system UV_LINK_MODE=copy
ARG SEMGREP_VERSION
ARG SEMGREP_MCP_VERSION
RUN uv venv --python python3 /opt/venvs/semgrep && \
    echo "mcp==${SEMGREP_MCP_VERSION}" > /tmp/overrides.txt && \
    VIRTUAL_ENV=/opt/venvs/semgrep uv pip install --no-cache --no-build \
        --override /tmp/overrides.txt "semgrep==${SEMGREP_VERSION}"

# ---- Tool pack: theHarvester (OSINT), in its own venv --------------------------------------
# Its Playwright-backed sources are not usable here: installing a Chromium alongside it would
# roughly double this already large image for sources most engagements don't need, so only
# theHarvester's own Python dependencies are installed. A source that needs a browser fails with
# its own message instead of silently returning nothing; the rest of theHarvester's sources (DNS,
# certificate transparency, search engines, Shodan, Censys) work normally.
FROM ${WOLFI_IMAGE} AS osint-pack-builder
ARG APK_REFRESH=dev
ARG PYTHON_VERSION
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache git "python-3.15>=${PYTHON_VERSION}" uv
ENV UV_PYTHON_DOWNLOADS=never UV_PYTHON_PREFERENCE=only-system UV_LINK_MODE=copy
ARG THEHARVESTER_VERSION
# theHarvester 4.11.1 pins exact versions, so the ones named here replace its pins: aiohttp,
# dnspython and certifi with their current, already-patched releases, and lxml, ujson, uvloop and
# PyYAML with releases that have wheels for this Python. theHarvester itself has no published
# wheel (PyPI's "theHarvester" name is an unrelated 0.0.1 placeholder), so it is installed from
# its own git tag; that install can't use uv's --no-build, since one of its own transitive
# dependencies (shodan) also has no wheel on PyPI and needs its own sdist build.
RUN printf '%s\n' 'aiohttp==3.14.5' 'dnspython==2.9.2' 'certifi==2026.11.20' 'lxml==6.2.1' \
        'ujson==6.1.0' 'uvloop==0.24.0' 'pyyaml==6.0.5' > /tmp/overrides.txt && \
    uv venv --python python3 /opt/venvs/osint && \
    VIRTUAL_ENV=/opt/venvs/osint uv pip install --no-cache --override /tmp/overrides.txt \
    "theHarvester @ git+https://github.com/laramies/theHarvester.git@${THEHARVESTER_VERSION}"

# ---- Tool pack: wafw00f, schemathesis and sstimap's own pinned dependencies, in their own venv
FROM ${WOLFI_IMAGE} AS web-pack-venv-builder
ARG APK_REFRESH=dev
ARG PYTHON_VERSION
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache "python-3.15>=${PYTHON_VERSION}" uv
ENV UV_PYTHON_DOWNLOADS=never UV_PYTHON_PREFERENCE=only-system UV_LINK_MODE=copy
ARG WAFW00F_VERSION
ARG SCHEMATHESIS_VERSION
RUN uv venv --python python3 /opt/venvs/web-tools && \
    VIRTUAL_ENV=/opt/venvs/web-tools uv pip install --no-cache --no-build \
    "wafw00f==${WAFW00F_VERSION}" "schemathesis==${SCHEMATHESIS_VERSION}"
# SSTImap's own requirements.txt pins its 5 dependencies with "~=" ranges, which resolve fine but
# aren't exact, locked versions; its requests/urllib3 floors are also old and already fixed
# upstream. Installing the same 5 packages directly, each pinned exact, replaces both: argparse,
# mechanize and html5lib at SSTImap's own tested versions, requests and urllib3 at their current,
# already-patched release (commix and graphw00f use all five through ordinary, stable HTTP APIs,
# nothing that needs them pinned any tighter than that).
RUN VIRTUAL_ENV=/opt/venvs/web-tools uv pip install --no-cache --no-build \
    "argparse==1.4.0" "mechanize==0.4.11" "html5lib==1.1" "requests==2.34.2" "urllib3==2.8.1"

# ---- Tool pack: Wapiti, in its own venv ----------------------------------------------------
FROM ${WOLFI_IMAGE} AS wapiti-pack-builder
ARG APK_REFRESH=dev
ARG PYTHON_VERSION
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache "python-3.15>=${PYTHON_VERSION}" uv
ENV UV_PYTHON_DOWNLOADS=never UV_PYTHON_PREFERENCE=only-system UV_LINK_MODE=copy
ARG WAPITI_VERSION
# Playwright's driver (a whole Node.js, about 150 MB) only starts the headless browser, which the
# tool's arguments never ask for.
RUN uv venv --python python3 /opt/venvs/wapiti && \
    VIRTUAL_ENV=/opt/venvs/wapiti uv pip install --no-cache --no-build "wapiti3==${WAPITI_VERSION}" && \
    rm -rf /opt/venvs/wapiti/lib/python3.*/site-packages/playwright/driver

# ---- The image that runs ------------------------------------------------------------------
FROM ${WOLFI_IMAGE} AS runtime
# Empty unless a release or CI stamps it: the app then says the version of its own code.
ARG RELEASE=
ARG COMMIT=unknown
ARG BUILT_AT=unknown
ARG APK_REFRESH=dev
ARG IMAGE_REFRESH=dev
ARG PYTHON_VERSION
ARG NGINX_VERSION
ARG POSTGRES_VERSION
ARG NODE_PACKAGE
ARG JRE_PACKAGE
ARG RUBY_PACKAGE

# python: the API, and every Python-based pack tool's venv. nodejs/npm: the web app, and retire
# (a pack tool). nginx: TLS and the web app. postgresql-19: the database; its client (pg_dump)
# copies the database before a migration. s6: supervises the three. setpriv: drops each service
# to its own user. tini: the first process. openssl: the first-start certificate, and testssl.sh.
# acme.sh: gets a Let's Encrypt certificate for the setup wizard (docs/how-to/setup.md). curl: the
# health check. gitleaks, grype, nuclei, osv-scanner and syft: scanners Wolfi keeps current. coreutils:
# testssl.sh refuses busybox's dd and friends. libcap-utils: only to take
# the file capabilities off nmap, and removed again (below). nmap, bind-tools (dig) and whois: the core tools that are small enough to
# install directly from Wolfi's own packages (sqlmap is not one: Wolfi's needs an older Python than the
# API's, and the two cannot be installed together). bash: testssl.sh is a shell script. procps,
# libpcap: shared libraries some pack tools need at runtime. ruby: WhatWeb. (sqlite-libs also
# lands in the image, but only as a dependency of python and of libldap through curl and
# postgresql; Wapiti keeps its crawl in it.) openjdk-8-jre: ysoserial (see JRE_PACKAGE and
# the ysoserial-pack-builder stage). All upgraded at build time.
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH $IMAGE_REFRESH" > /dev/null \
    && apk upgrade --no-cache \
    && apk add --no-cache "nginx-mainline>=${NGINX_VERSION}" "postgresql-19>=${POSTGRES_VERSION}" \
        "python-3.15>=${PYTHON_VERSION}" \
    && apk add --no-cache "$JRE_PACKAGE" "$NODE_PACKAGE" "$RUBY_PACKAGE" acme.sh bash bind-tools \
        ca-certificates-bundle coreutils curl gitleaks grype libcap-utils libpcap \
        nginx-mainline-mime-types nmap npm nuclei openssl "openssl-4.0-libcrypto>=4.0.4-r0" \
        "openssl-4.0-libssl>=4.0.4-r0" osv-scanner postgresql-19-client procps s6 setpriv \
        syft tini uv whois \
    # Wolfi gives nmap file capabilities (raw sockets and more). The container drops them, and
    # the kernel then refuses to start the program at all, so they come off: it scans as an
    # ordinary user, like every other tool.
    && setcap -r /usr/bin/nmap && apk del --no-cache libcap-utils \
    # One user per service. nginx reaches the API's socket through the blindspot group; the
    # API and the database share the pgsock group, which owns the database socket. The tools run
    # as blindspot-tools, which owns nothing and belongs to no other group.
    && addgroup -S -g 10001 blindspot \
    && addgroup -S -g 10002 postgres \
    && addgroup -S -g 10003 nginx \
    && addgroup -S -g 10010 pgsock \
    && addgroup -S -g 10020 blindspot-tools \
    && adduser -S -D -H -u 10001 -G blindspot -h /nonexistent -s /sbin/nologin blindspot \
    && adduser -S -D -H -u 10002 -G postgres -h /data/postgres -s /sbin/nologin postgres \
    && adduser -S -D -H -u 10003 -G nginx -h /nonexistent -s /sbin/nologin nginx \
    && adduser -S -D -H -u 10020 -G blindspot-tools -h /nonexistent -s /sbin/nologin blindspot-tools \
    && adduser blindspot pgsock \
    && adduser postgres pgsock \
    && adduser nginx blindspot

COPY --from=python /opt/venv /opt/venv
COPY --from=web /src/frontend/dist /usr/share/blindspot/web
COPY backend/app /opt/blindspot/app
COPY backend/pyproject.toml /opt/blindspot/pyproject.toml
COPY backend/alembic.ini /opt/blindspot/alembic.ini
COPY backend/migrations /opt/blindspot/migrations
COPY docker/nginx/nginx.conf /etc/nginx/nginx.conf
COPY docker/nginx/security-headers.conf /etc/nginx/security-headers.conf
COPY docker/pg_hba.conf /etc/blindspot/pg_hba.conf
COPY --chmod=0755 docker/s6 /etc/s6/services
COPY --chmod=0755 docker/entrypoint.sh /usr/local/bin/blindspot-entrypoint
COPY --chmod=0644 docker/tls.sh /usr/local/lib/blindspot/tls.sh
COPY --chmod=0755 docker/healthcheck.sh /usr/local/bin/blindspot-healthcheck

# ---- The tool pack (BLI-72): copied in from each builder above, nothing that built it ------
COPY --from=go-pack-builder /root/go/bin/ /usr/local/bin/
COPY --from=dalfox-pack-builder /opt/dalfox /usr/local/bin/dalfox
# Reached through a wrapper (below), so it is not on the search path itself.
COPY --from=go-pack-builder /root/go/lib/trivy /usr/local/libexec/trivy
COPY --from=ysoserial-pack-builder /opt/ysoserial.jar /opt/ysoserial.jar
COPY --from=checkov-pack-builder /opt/venvs/checkov /opt/venvs/checkov
COPY --from=osint-pack-builder /opt/venvs/osint /opt/venvs/osint
COPY --from=web-pack-venv-builder /opt/venvs/web-tools /opt/venvs/web-tools
COPY --from=source-pack-builder /opt/testssl /opt/testssl
COPY --from=source-pack-builder /opt/commix /opt/commix
COPY --from=source-pack-builder /opt/sstimap /opt/sstimap
COPY --from=source-pack-builder /opt/graphw00f /opt/graphw00f
COPY --from=source-pack-builder /opt/sqlmap /opt/sqlmap
COPY --from=source-pack-builder /opt/nuclei-templates /opt/nuclei-templates
COPY --from=source-pack-builder /opt/whatweb /opt/whatweb
COPY --from=whatweb-gems-builder /opt/whatweb-gems /opt/whatweb-gems
COPY --from=wapiti-pack-builder /opt/venvs/wapiti /opt/venvs/wapiti
COPY --from=semgrep-pack-builder /opt/venvs/semgrep /opt/venvs/semgrep

ARG RETIRE_VERSION
# The variables in single quotes below are for the wrapper scripts to expand, not this build.
# hadolint ignore=SC2016
RUN npm install --global --ignore-scripts "retire@${RETIRE_VERSION}" && npm cache clean --force && \
    printf '#!/bin/sh\nexec /opt/venvs/web-tools/bin/python3 /opt/commix/commix.py "$@"\n' \
        > /usr/local/bin/commix && \
    printf '#!/bin/sh\nexec /opt/venvs/web-tools/bin/python3 /opt/sstimap/sstimap.py "$@"\n' \
        > /usr/local/bin/sstimap && \
    printf '#!/bin/sh\nexec /opt/venvs/web-tools/bin/python3 /opt/graphw00f/main.py "$@"\n' \
        > /usr/local/bin/graphw00f && \
    printf '#!/bin/sh\nexec /opt/venvs/web-tools/bin/python3 /opt/sqlmap/sqlmap.py "$@"\n' \
        > /usr/local/bin/sqlmap && \
    # theHarvester and Schemathesis are venv scripts, in venvs that are on the API server's own
    # PATH but not the tool runner's (BLI-114): wrapped the same way as the tools above.
    printf '#!/bin/sh\nexec /opt/venvs/osint/bin/theHarvester "$@"\n' \
        > /usr/local/bin/theHarvester && \
    printf '#!/bin/sh\nexec /opt/venvs/web-tools/bin/schemathesis "$@"\n' \
        > /usr/local/bin/schemathesis && \
    printf '#!/bin/sh\nexport GEM_PATH=/opt/whatweb-gems:\nexec /usr/bin/ruby /opt/whatweb/whatweb "$@"\n' \
        > /usr/local/bin/whatweb && \
    ln -s /opt/venvs/wapiti/bin/wapiti /usr/local/bin/wapiti && \
    printf '#!/bin/sh\nexec /opt/testssl/testssl.sh "$@"\n' > /usr/local/bin/testssl.sh && \
    java_bin="$(find /usr/lib/jvm -path '*/bin/java' -print -quit)" && test -n "$java_bin" && \
    printf '#!/bin/sh\nexec %s -jar /opt/ysoserial.jar "$@"\n' "$java_bin" \
        > /usr/local/bin/ysoserial && \
    printf '#!/bin/sh\nexec /usr/bin/nuclei -ud /opt/nuclei-templates "$@"\n' \
        > /usr/local/bin/nuclei && \
    # Trivy and Grype download their databases to temporary files first. /run is small and held in
    # memory, so where they have a cache folder their temporary files go inside it.
    printf '%s\n' '#!/bin/sh' '[ -n "$TRIVY_CACHE_DIR" ] && export TMPDIR="$TRIVY_CACHE_DIR/tmp"' \
        'exec /usr/local/libexec/trivy "$@"' > /usr/local/bin/trivy && \
    printf '%s\n' '#!/bin/sh' '[ -n "$GRYPE_DB_CACHE_DIR" ] && export TMPDIR="$GRYPE_DB_CACHE_DIR/tmp"' \
        'exec /usr/bin/grype "$@"' > /usr/local/bin/grype && \
    chmod +x /usr/local/bin/commix /usr/local/bin/sstimap /usr/local/bin/graphw00f /usr/local/bin/sqlmap \
        /usr/local/bin/testssl.sh /usr/local/bin/ysoserial /usr/local/bin/nuclei \
        /usr/local/bin/trivy /usr/local/bin/grype /usr/local/bin/whatweb \
        /usr/local/bin/theHarvester /usr/local/bin/schemathesis && \
    /opt/venv/bin/python -m compileall -q /opt/blindspot/app

ENV BLINDSPOT_RELEASE=${RELEASE} \
    BLINDSPOT_ENVIRONMENT=production \
    PATH=/opt/venv/bin:/opt/venvs/checkov/bin:/opt/venvs/osint/bin:/opt/venvs/web-tools/bin:\
/opt/venvs/semgrep/bin:/usr/local/bin:/usr/bin:/bin \
    PYTHONPATH=/opt/blindspot \
    BLINDSPOT_TOOLS_SOCKET=/run/blindspot-tools/launcher.sock \
    BLINDSPOT_TOOL_CACHE_DIR=/data/tool-cache \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

LABEL org.opencontainers.image.revision=${COMMIT} \
      org.opencontainers.image.created=${BUILT_AT}

# 8080 redirects to https; 8443 is the app. Both are above 1024, so no capability is needed to
# bind them; publish them as 80 and 443 (compose.yaml does).
EXPOSE 8080 8443
VOLUME /data

HEALTHCHECK --interval=15s --timeout=8s --start-period=60s --retries=3 \
    CMD ["/usr/local/bin/blindspot-healthcheck"]

# The entrypoint and s6 run as root, and so does nginx's master process (which is how nginx works):
# the entrypoint prepares /data, then the API and PostgreSQL are started as their own unprivileged
# users with setpriv, and nginx's workers run as the nginx user. The container is run with every
# capability dropped except the five that takes (see compose.yaml).
# hadolint ignore=DL3002
USER 0:0
STOPSIGNAL SIGTERM
# tini is the first process: it passes SIGTERM to the entrypoint and reaps whatever is orphaned.
ENTRYPOINT ["tini", "--", "/usr/local/bin/blindspot-entrypoint"]
