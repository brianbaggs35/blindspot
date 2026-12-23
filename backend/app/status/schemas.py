"""What GET /api/status answers."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel


class State(StrEnum):
    """How one part of the installation is doing. `off` is a part nobody switched on."""

    OK = "ok"
    WARNING = "warning"
    DOWN = "down"
    OFF = "off"


class Fact(BaseModel):
    label: str
    value: str


class Component(BaseModel):
    id: str
    name: str
    state: State
    summary: str
    facts: list[Fact] = []
    # Where in the app a person can do something about it.
    href: str | None = None


class Version(BaseModel):
    name: str
    version: str


class SystemStatus(BaseModel):
    overall: State
    checked_at: datetime
    release: str
    uptime_seconds: int
    components: list[Component]
    versions: list[Version]
