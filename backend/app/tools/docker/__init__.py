"""Running tools in ephemeral Docker containers. `lock` knows which images may be used (by digest),
`policy` refuses every Docker call and container shape that is not on its allow-list, `engine`
speaks to the Docker Engine API through that policy, `pull` pulls an image with progress, retries
and named failures, and `runner` is the Docker `Runner`. See docs/how-to/docker.md."""
