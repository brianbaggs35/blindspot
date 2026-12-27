"""Downloading a tool's image when an administrator asks, instead of on its first run.

Some of these images are a gigabyte or more, so a download goes on by itself after the request
that started it and the page asks how far it is. Only one download of an image runs at a time.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass

import structlog

from app.tools.docker.engine import DockerEngine, DockerError
from app.tools.docker.pull import PullProgress, pull_image

log = structlog.get_logger()

FAILED = "The download failed for a reason Docker did not make clear."


@dataclass
class Download:
    """One download, as far as it has got. `problem` says why it failed once it has stopped."""

    running: bool = True
    percent: int = 0
    problem: str = ""


class ImageDownloads:
    """The downloads of one installation. `engine` makes a connection to Docker, which whoever
    asked for it closes."""

    def __init__(self, engine: Callable[[], DockerEngine]) -> None:
        self._engine = engine
        self._downloads: dict[str, Download] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    def get(self, reference: str) -> Download | None:
        return self._downloads.get(reference)

    def start(self, reference: str, *, approved: bool = False) -> Download:
        """Start downloading the image, or answer with the download that is already running.
        `approved` is for an image an administrator named, which the lock file does not list."""
        current = self._downloads.get(reference)
        if current is not None and current.running:
            return current
        download = self._downloads[reference] = Download()
        task = asyncio.create_task(self._pull(reference, download, approved))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return download

    async def present(self, references: list[str]) -> set[str]:
        """Which of these images Docker already has. None of them when Docker cannot say."""
        engine = self._engine()
        try:
            found = [await engine.has_image(one) for one in references]
        except DockerError:
            return set()
        finally:
            await engine.aclose()
        return {one for one, there in zip(references, found, strict=True) if there}

    async def _pull(self, reference: str, download: Download, approved: bool) -> None:
        def report(progress: PullProgress) -> None:
            download.percent = progress.percent

        engine = self._engine()
        if approved:
            engine.allow_list |= {reference}
        try:
            result = await pull_image(engine, reference, report)
            download.problem = "" if result.ok else result.detail
        except Exception:  # nothing awaits this task, so a surprise is logged and said here
            log.exception("image_download_failed", image=reference)
            download.problem = FAILED
        finally:
            download.running = False
            await engine.aclose()

    async def aclose(self) -> None:
        """Stop what is still downloading."""
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
