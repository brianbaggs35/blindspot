# syntax=docker/dockerfile:1
#
# The ysoserial pack: payload generator for the WSTG deserialization tests. ysoserial has had
# one tagged release (v0.0.6) since 2021, so there is nothing newer to pin to; it is built from
# that tag with Maven rather than trusting a prebuilt jar from anywhere. Built on Chainguard's
# Wolfi, the same base as the app image (BLI-6).
#
# ysoserial only generates a payload; it never deserializes one, so this pack carries no risk of
# the gadget chains it builds actually running inside Blindspot's own container.
#
# Build:  docker build -f docker/packs/ysoserial/Dockerfile -t blindspot-pack-ysoserial .
# Run:    docker run --rm blindspot-pack-ysoserial ysoserial --help

ARG WOLFI_IMAGE=cgr.dev/chainguard/wolfi-base@sha256:be019c1c74fe69204a42c4e10bc4d886a49bf5403ffa74374ef7baa408fc9a26
# The build needs an older JDK than the one it runs on: ysoserial's JenkinsListener class uses
# java.rmi.activation, which JEP 407 removed from the JDK entirely in 17. 11 is the newest JDK
# that still has it; the runtime JRE below stays current, since a JVM runs older bytecode fine.
ARG JDK_PACKAGE=openjdk-11
ARG JRE_PACKAGE=openjdk-21-jre
ARG YSOSERIAL_VERSION=v0.0.6

# ---- Build the jar from source ---------------------------------------------------------------
FROM ${WOLFI_IMAGE} AS builder
ARG APK_REFRESH=dev
ARG JDK_PACKAGE
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache "$JDK_PACKAGE" git maven-3.9

ARG YSOSERIAL_VERSION
WORKDIR /src
# Wolfi's openjdk packages do not put javac on PATH, so JAVA_HOME is found by searching the
# JVM's own install directory rather than `command -v javac`, which finds nothing.
#
# ysoserial's pom.xml pins javax.interceptor:javax.interceptor-api to "3.1", a version that was
# never published under that groupId on Maven Central or in the jenkins repo it also declares
# (Central's own metadata tops out at 1.2.2; this looks like a typo that has sat unnoticed in
# the one tagged release since 2021). 1.2.2 is the newest real release and the one the pom's
# other, Java-EE-6-era dependencies (weld-core, jboss-interceptor) were actually built against,
# so the first patch below repoints just that one dependency at it before building. The pom also
# tells the compiler plugin to target Java 6; the second patch raises it to 8, a target every
# modern JDK still accepts without needing the build to track which JDK removed support for
# which older one. The third patch rewrites the assembly plugin's config from the singular
# <descriptor> element to the plural <descriptors>: the plugin version Maven resolves here is
# unpinned (the pom never pins one) and modern maven-assembly-plugin releases (3.0.0+) reject
# <descriptor> outright ("parameter 'descriptor' has been removed from the plugin"), while
# <descriptors> has always been accepted, so this keeps the build working on whichever plugin
# version Maven picks without pinning an old, unmaintained one.
RUN git clone --branch "$YSOSERIAL_VERSION" --depth 1 https://github.com/frohoff/ysoserial.git . && \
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
    mvn --batch-mode --no-transfer-progress clean package -DskipTests -Dgpg.skip=true && \
    cp target/ysoserial-*-all.jar /opt/ysoserial.jar

# ---- Runtime: the JRE and the jar, nothing that built it --------------------------------------
FROM ${WOLFI_IMAGE} AS runtime
ARG APK_REFRESH=dev
ARG JRE_PACKAGE
# hadolint ignore=DL3018
RUN echo "$APK_REFRESH" > /dev/null && apk add --no-cache "$JRE_PACKAGE" ca-certificates

COPY --from=builder /opt/ysoserial.jar /opt/ysoserial.jar
# Nothing else COPYs into /usr/local/bin here (unlike the other packs, which get it for free from
# a COPY of built binaries), so wolfi-base's image has no such directory yet; mkdir it first.
RUN mkdir -p /usr/local/bin && \
    printf '#!/bin/sh\nexec java -jar /opt/ysoserial.jar "$@"\n' > /usr/local/bin/ysoserial && \
    chmod +x /usr/local/bin/ysoserial

ENV HOME=/tmp
USER 65532:65532
