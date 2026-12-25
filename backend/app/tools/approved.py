"""The images that may run besides the ones in the lock file.

An administrator approves an image by naming it, by its digest, on a tool (in the tool's settings
or in a custom tool's definition), which the audit log records. Blindspot's own image is approved
as well, because most tools ship inside it.
"""

import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import ToolSetting
from app.tools.docker import own
from app.tools.registry import load_registry


async def approved_images(
    sessions: async_sessionmaker[AsyncSession], docker_host: str
) -> frozenset[str]:
    """Read afresh for every run, so that an image taken out of the settings stops running."""
    async with sessions() as session:
        chosen = await session.scalars(
            select(ToolSetting.image).where(ToolSetting.image.is_not(None))
        )
        images = {image for image in chosen if image}
        registry = await load_registry(session)
    images.update(
        tool.manifest.image
        for tool in registry.all()
        if tool.origin == "custom" and tool.manifest.image
    )
    found = await asyncio.to_thread(own.find, docker_host)
    if found.reference:
        images.add(found.reference)
    return frozenset(images)
