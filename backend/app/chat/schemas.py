"""What the chat takes and gives. A model's words are never trusted: the answer is text and one
typed action at most, and everything in it that points at a row is checked against the rows the
question was answered from."""

import uuid
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_TURN = 4000
MAX_TURNS = 20
MAX_TOTAL = 16_000
MAX_ANSWER = 6000


class Turn(BaseModel):
    """One message of the conversation. The page keeps the conversation and sends it again each
    time, so everything in it is treated as something a person typed, even the assistant's turns."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: Annotated[str, Field(min_length=1, max_length=MAX_TURN)]


class ChatIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pentest_id: uuid.UUID | None = None
    messages: Annotated[list[Turn], Field(min_length=1, max_length=MAX_TURNS)]

    @model_validator(mode="after")
    def _ends_with_a_question(self) -> ChatIn:
        if self.messages[-1].role != "user":
            raise ValueError("the last message must be the person's question")
        if sum(len(one.content) for one in self.messages) > MAX_TOTAL:
            raise ValueError("the conversation is too long; start a new one")
        return self


class ActionKind(StrEnum):
    """The only things the chat can offer to do. Each is an existing, audited action that an
    administrator already has a button for; the chat never does one itself."""

    PAUSE_MISSION = "pause_mission"
    RESUME_MISSION = "resume_mission"
    CANCEL_MISSION = "cancel_mission"
    RETEST_FINDING = "retest_finding"


class ProposedAction(BaseModel):
    """What a model may ask for instead of answering: one action on one row it was shown."""

    model_config = ConfigDict(extra="forbid")

    kind: ActionKind
    source_id: Annotated[str, Field(max_length=16, description="The id of the source it is about")]
    reason: Annotated[str, Field(max_length=300, description="Why, in a sentence for the person")]


class Citation(BaseModel):
    id: str
    label: str
    href: str


class ActionOut(BaseModel):
    """A proposed action as the page shows it: what it would do and the request that does it,
    sent only when the person confirms."""

    kind: ActionKind
    label: str
    reason: str
    method: Literal["POST"]
    path: str
    body: dict[str, object]


class Done(BaseModel):
    """The end of an answer: the text as it will be kept (markers that point at nothing are taken
    out), the rows it rests on, and the action on offer."""

    text: str
    citations: list[Citation]
    action: ActionOut | None
    tokens: int
    truncated: bool
