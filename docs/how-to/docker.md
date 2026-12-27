# Docker

A tool can run in a Docker container instead of directly in the Blindspot container (see [Tools](tools.md#the-tools-page-where-a-tool-runs-and-its-limits)). This page covers how to connect Docker, which images may run, what a tool's container is allowed to be, and what happens when something goes wrong.

Docker is optional. With no Docker address set, tools set to **Local** keep running in the container, and tools set to **Docker** say that Docker is not connected instead of silently running somewhere else.

## Connecting Docker

The Tools page shows these steps in a **Connect Docker** card while no Docker answers. Blindspot runs in a container, so it cannot do them itself.

Set `BLINDSPOT_DOCKER_HOST` to one of:

- `unix:///var/run/docker.sock`: the Docker socket, mounted into the Blindspot container.
- `tcp://socket-proxy:2375`: a restricted socket proxy, such as Tecnativa's `docker-socket-proxy`. This is the better choice: the proxy allows only the calls Blindspot needs. It has to let Blindspot inspect containers as well as create and run them (`CONTAINERS=1` and `POST=1` in Tecnativa's), because that is how Blindspot finds its own image. To add a [custom tool](tools.md#custom-tools) by the name of its image, it also has to allow asking a registry for a digest (`DISTRIBUTION=1`).

### Mounting the socket

The API runs as an unprivileged user, so it also needs the group that owns the socket. Find its number on the machine that runs Docker (it differs from one machine to another):

```sh
stat -c %g /var/run/docker.sock
```

Then give Blindspot the socket, its address and that group in `compose.yaml`, with your number in place of `987`, and run `docker compose up -d`:

```yaml
services:
  blindspot:
    environment:
      BLINDSPOT_DOCKER_HOST: unix:///var/run/docker.sock
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
    group_add:
      - "987"
```

These lines go beside the ones already there. With `docker run`, the same is `--group-add 987`. The API keeps the added group next to the ones it needs itself; the security tools Blindspot starts get none of them. Root's group is never passed on, so a socket owned by `root:root`, as with Docker Desktop, cannot be used this way: use a socket proxy.

Mounting the socket gives whoever controls the container control of the host. Blindspot never asks Docker for more than the allow-list below, and a socket proxy that enforces the same list means a bug in Blindspot cannot widen it. The address never goes through a proxy from the environment and redirects are never followed.

| Setting                         | Default                              | What it does                                  |
| ------------------------------- | ------------------------------------ | --------------------------------------------- |
| `BLINDSPOT_DOCKER_HOST`         | empty (Docker not connected)         | Where Docker is.                              |
| `BLINDSPOT_DOCKER_LOCK_FILE`    | `backend/app/tools/images.lock.json` | The images tools may run in, by digest.       |
| `BLINDSPOT_DOCKER_PULL_MISSING` | `true`                               | Pull an image the first time a tool needs it. |

## Which images may run

Three kinds of image may run, and nothing else is ever pulled or run.

- **Blindspot's own.** Most tools ship inside the image Blindspot itself runs ([below](#the-tool-pack)), so a tool set to Docker runs in a new container of that image, at the version you have installed. Blindspot finds it by asking Docker which image its own container runs, and names it by its id (`sha256:...`). That works for a pulled image and for one you built. It needs the Docker that runs tools to be the one that runs Blindspot, and Blindspot to be running in Docker; otherwise the Tools page says what is in the way.
- **One an administrator names.** A tool's settings, and a custom tool's definition, can name an image by its digest, `registry/repository@sha256:...`, never by a tag that can move (the form for a [custom tool](tools.md#a-tool-in-a-docker-image) pins a tag to its digest before saving; an image that is only on the Docker machine is named by its id). Naming it approves it: Blindspot will pull and run it, and the audit log records who did. Blindspot has not built or checked such an image, so name only one you trust. Taking it out of the settings stops it from running.
- **One in the lock file.** `images.lock.json` lists images by registry, repository and digest, and optionally their size, whether they come from a third party, the checksum of a `docker save` archive (kept for importing an image without a network) and where their signature and SBOM are. A lock file that is malformed, names an unknown registry or uses a tag is refused with the entry and the reason. This release lists two, both from the tool's maker ([below](#images-from-a-tools-maker)).

After a pull, Blindspot asks Docker for the image it received and compares the digest. A mismatch is refused and the image is not used.

## Images from a tool's maker

OWASP ZAP and Nikto are not in Blindspot's image. `images.lock.json` pins the official image of each by digest, so a tag that moves changes nothing:

| Tool      | Image                          | Download     |
| --------- | ------------------------------ | ------------ |
| OWASP ZAP | `docker.io/zaproxy/zap-stable` | about 1.1 GB |
| Nikto     | `ghcr.io/sullo/nikto`          | about 16 MB  |

Each has a **Download image** button on the Tools page for an administrator, which shows how far it has got and goes on if you leave the page. Without it the image is pulled the first time the tool runs. Blindspot has not built these images; their makers have.

## What a tool's container may be

Each container is checked before it is created, and anything not on the list is refused:

- not privileged, no added capabilities (all dropped), `no-new-privileges`;
- runs as the unprivileged user `65532:65532`, with a read-only root file system and memory-backed `tmpfs` for its working folders;
- no host mounts, devices, volumes from other containers, host PID or IPC namespaces, or published ports;
- the network is `bridge` or `none`, never the host's or another container's;
- memory, process and CPU limits are always set.

The only calls Blindspot makes to Docker are: ping and version, inspect its own container, inspect and pull an image, ask a registry for the digest of a name, create, start, wait for, kill, read the logs of and remove a container. It never runs a command inside a running container, builds an image or reads anything else.

A run is killed when it reaches its time limit or its output cap, and its container is always removed. Input on stdin is not offered in Docker mode.

## Pulling images

Pulling streams its progress, so the page shows a percentage rather than a spinner. A failure is classified and said in words, with what to do about it: no network, the registry cannot be reached, rate limited, not signed in, no disk space, the digest does not match, the image is not found, or refused by the allow-list. Transient failures are retried with a growing, randomised delay; the others are not.

## The tool pack

Most Docker-mode tools do not have their own image: they ship inside the same `blindspot` image the app itself runs in, built from the root `Dockerfile`'s own extra stages:

| Group       | Tools                                                                               |
| ----------- | ----------------------------------------------------------------------------------- |
| `recon`     | subfinder, dnsx, httpx, katana, tlsx, naabu                                         |
| `web`       | ffuf, dalfox, testssl.sh, wafw00f, commix, SSTImap, retire, graphw00f, schemathesis |
| `osint`     | theHarvester                                                                        |
| `ysoserial` | ysoserial                                                                           |
| `checkov`   | Checkov                                                                             |

A pack tool's build stage pins every upstream tool to an exact version or tag, the same as the rest of the image; the Docker tool runner starts a fresh, throwaway `blindspot` container per tool call and runs the tool as its entrypoint, as `65532:65532` with `HOME=/tmp`, under the same container rules as any other Docker-mode tool above, so a pack tool adds no capability the runner does not already grant A tool that reads the imported source code or a word list stays Local, because a new container cannot see Blindspot's files. (naabu's SYN scan needs `CAP_NET_RAW`, which the runner never grants, so only its connect-scan mode works here). That throwaway container is still the isolation boundary between a pentest tool and the app's own secrets and database — folding the tools into one image changed which image the runner uses, not that isolation.

Since the tools live in the main image now, there is no separate pack build or release pipeline: CI's `container` job builds, Trivy-scans and smoke-tests the one image on every pull request (a smoke test runs each tool and fails only if it printed nothing at all, not on its exit code, since several of these print a version and still exit non-zero for an unrecognised flag), and `release.yml` publishes it. The one cost of folding everything in: the image carries the scanners, a Go toolchain, a JDK, several Python venvs and global npm packages that never run during the app's own normal operation, so it is several GB and has a wider Trivy/CVE surface than an image with only the app in it.
