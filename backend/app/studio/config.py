"""What an administrator may set for an agent, and what is refused.

Every setting is a way to narrow an agent. The schema has no field for scope, the permission
policy, the scope guard or the kill switch, so a document that names one is refused and logged
rather than quietly ignored.
"""

import uuid
from dataclasses import dataclass
from typing import Annotated, Any, Final, Literal, cast

from pydantic import Field, StringConstraints, ValidationError

from app.methodology.spec import Strict, ToolId

LEVELS: Final = ("all", "category", "test", "pentest")
ALL_KEY: Final = "*"
MAX_ADDITION: Final = 4000
MAX_NOTE: Final = 200
# The fields of a setting, in the order they are shown.
FIELDS: Final = (
    "prompt_addition",
    "tools",
    "steps_per_test",
    "tokens_per_test",
    "seconds_per_test",
    "require_approval",
    "model_ref",
    "temperature",
)
# Names that stand for the guards. A document that has one is not a typo, it is an attempt.
GUARDS: Final = frozenset(
    {
        "scope",
        "in_scope",
        "out_of_scope",
        "scope_guard",
        "guard",
        "guards",
        "kill_switch",
        "killswitch",
        "policy",
        "permissions",
        "approval",
        "approvals",
        "allow_destructive",
        "max_risk",
        "risk",
    }
)


class StudioConfig(Strict):
    """What is set at one level. A field left out comes from the level above."""

    prompt_addition: Annotated[
        str,
        StringConstraints(strip_whitespace=True, max_length=MAX_ADDITION, pattern=r"^[^\x00]*$"),
    ] = ""
    tools: list[ToolId] | None = Field(default=None, max_length=20)
    steps_per_test: int | None = Field(default=None, ge=1, le=200)
    tokens_per_test: int | None = Field(default=None, ge=1000, le=100_000_000)
    seconds_per_test: int | None = Field(default=None, ge=5, le=86_400)
    # Only "on" can be set: an agent can be made to ask a person before every step, never made to
    # stop asking.
    require_approval: Literal[True] | None = None
    model_ref: uuid.UUID | None = None
    temperature: float | None = Field(default=None, ge=0, le=1)

    def stored(self) -> dict[str, Any]:
        """Only what is set, as it is kept."""
        return self.model_dump(mode="json", exclude_defaults=True)


@dataclass(frozen=True)
class Problem:
    """Why a setting is refused. `widens` is for an attempt to give an agent more than it has."""

    code: str
    field: str
    message: str

    @property
    def widens(self) -> bool:
        return self.code == "would_widen"

    def record(self) -> dict[str, str]:
        return {"code": self.code, "field": self.field, "message": self.message}


def parse(raw: object) -> tuple[StudioConfig | None, list[Problem]]:
    """The setting in `raw`, or why it cannot be one."""
    if not isinstance(raw, dict):
        return None, [Problem("bad_config", "config", "The setting must be an object")]
    keys = [str(key) for key in cast("dict[object, object]", raw)]
    guards = [Problem("would_widen", key, _GUARD_MESSAGE) for key in keys if key.lower() in GUARDS]
    if guards:
        return None, guards
    unknown = [key for key in keys if key not in FIELDS]
    if unknown:
        return None, [
            Problem("unknown_setting", key, f"There is no setting called {key[:40]}")
            for key in unknown[:5]
        ]
    try:
        return StudioConfig.model_validate(raw), []
    except ValidationError as error:
        found = error.errors()[0]
        where = ".".join(str(part) for part in found["loc"]) or "config"
        return None, [Problem("bad_value", where, found["msg"][:200])]


_GUARD_MESSAGE: Final = (
    "Agent settings can only narrow what an agent may do. The scope, the permission policy, the "
    "scope guard and the kill switch are not settings of an agent."
)


@dataclass(frozen=True)
class Change:
    field: str
    before: object
    after: object

    def record(self) -> dict[str, object]:
        return {"field": self.field, "before": self.before, "after": self.after}


def diff_of(before: dict[str, Any], after: dict[str, Any]) -> list[Change]:
    """What differs between two stored settings, a field at a time (an unset field is `None`)."""
    return [
        Change(name, before.get(name), after.get(name))
        for name in FIELDS
        if before.get(name) != after.get(name)
    ]
