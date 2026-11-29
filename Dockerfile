# syntax=docker/dockerfile:1
#
# One container holds everything: nginx (TLS), the API, and PostgreSQL 18 on a unix socket,
# supervised by s6. Built on Chainguard's Wolfi, which is rebuilt daily with fixes; every
# package is upgraded at build time, so nothing comes from a stale layer.
#
# Build:  docker build --target runtime -t blindspot .
# Run:    see compose.yaml (or .github/scripts/run-container.sh for the hardened flags)

# The base image is pinned by digest; Dependabot's docker updates keep the digest current.
ARG WOLFI_IMAGE=cgr.dev/chainguard/wolfi-base@sha256:be019c1c74fe69204a42c4e10bc4d886a49bf5403ffa74374ef7baa408fc9a26

# The lowest versions the image may be built with (BLI-60). `apk add` refuses to install anything
# older, so a base image or repository that falls behind fails the build instead of shipping an
# old Python, nginx or PostgreSQL. CI uses the same Python and PostgreSQL, and
# .github/scripts/check-runtime-versions.sh checks they agree and that the running container has them.
ARG PYTHON_VERSION=3.14.10
ARG NGINX_VERSION=1.31.10
ARG POSTGRES_VERSION=18.7

# ---- The web app ---------------------------------------------------------------------------
FROM ${WOLFI_IMAGE} AS web
ARG APK_REFRESH=dev
# Wolfi keeps only the current version of each package, so versions cannot be pinned here; the
# build is repeatable through the daily refresh and the digest-pinned base instead.
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache nodejs-24 npm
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
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache "python-3.14>=${PYTHON_VERSION}" uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON_PREFERENCE=only-system \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy
WORKDIR /src/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-build

# ---- The image that runs ------------------------------------------------------------------
FROM ${WOLFI_IMAGE} AS runtime
ARG RELEASE=dev
ARG COMMIT=unknown
ARG BUILT_AT=unknown
ARG APK_REFRESH=dev
ARG IMAGE_REFRESH=dev
ARG PYTHON_VERSION
ARG NGINX_VERSION
ARG POSTGRES_VERSION

# python: the API. nginx: TLS and the web app. postgresql-18: the database; its client (pg_dump)
# copies the database before a migration. s6: supervises the three. setpriv: drops each service
# to its own user. tini: the first process. openssl: the first-start certificate. acme.sh: gets a
# Let's Encrypt certificate for the setup wizard (docs/how-to/setup.md). curl: the health check.
# nmap, sqlmap, bind-tools (dig) and whois: the core tools that are small enough to ship in the
# image (the rest of the tool pack is in docs/how-to/tools.md). All upgraded at build time.
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH $IMAGE_REFRESH" > /dev/null \
    && apk upgrade --no-cache \
    && apk add --no-cache "nginx-mainline>=${NGINX_VERSION}" "postgresql-18>=${POSTGRES_VERSION}" \
        "python-3.14>=${PYTHON_VERSION}" \
    && apk add --no-cache acme.sh bind-tools ca-certificates-bundle curl nginx-mainline-mime-types nmap \
        openssl postgresql-18-client s6 setpriv sqlmap tini whois \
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
COPY backend/alembic.ini /opt/blindspot/alembic.ini
COPY backend/migrations /opt/blindspot/migrations
COPY docker/nginx/nginx.conf /etc/nginx/nginx.conf
COPY docker/nginx/security-headers.conf /etc/nginx/security-headers.conf
COPY docker/pg_hba.conf /etc/blindspot/pg_hba.conf
COPY --chmod=0755 docker/s6 /etc/s6/services
COPY --chmod=0755 docker/entrypoint.sh /usr/local/bin/blindspot-entrypoint
COPY --chmod=0755 docker/healthcheck.sh /usr/local/bin/blindspot-healthcheck

RUN /opt/venv/bin/python -m compileall -q /opt/blindspot/app

ENV BLINDSPOT_RELEASE=${RELEASE} \
    BLINDSPOT_ENVIRONMENT=production \
    PATH=/opt/venv/bin:/usr/local/bin:/usr/bin:/bin \
    PYTHONPATH=/opt/blindspot \
    BLINDSPOT_TOOLS_SOCKET=/run/blindspot-tools/launcher.sock \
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
