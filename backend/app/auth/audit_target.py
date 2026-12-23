"""What an audit event points at, by name. The trail keeps only ids, and what it points at may
since have been renamed or removed."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AiModel, AiProvider, Finding, Methodology, Passkey, Pentest, Report, User
from app.tools.registry import load_registry

_NAMED = {
    "user": (User, "username"),
    "pentest": (Pentest, "name"),
    "provider": (AiProvider, "name"),
    "model": (AiModel, "model_id"),
    "finding": (Finding, "title"),
    "report": (Report, "title"),
    "passkey": (Passkey, "name"),
}


async def target_name(session: AsyncSession, kind: str | None, key: str | None) -> str | None:
    """The current name of what the event was about, or None when it has none or is gone."""
    if kind is None or key is None:
        return None
    if kind == "methodology":
        methodology = await session.get(Methodology, key)
        return methodology.name if methodology else None
    if kind == "tool":
        tool = (await load_registry(session)).get(key)
        return tool.manifest.name if tool else None
    named = _NAMED.get(kind)
    if named is None:
        return None
    model, attribute = named
    try:
        found = await session.get(model, uuid.UUID(key))
    except ValueError:
        return None
    return str(getattr(found, attribute)) if found else None
