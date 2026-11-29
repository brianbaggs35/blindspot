"""What the source-code routes send and take."""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StrictBool

from app.methodology.spec import Strict


class ConsentOut(BaseModel):
    by: str
    at: datetime


class SourceOut(BaseModel):
    filename: str
    sha256: str
    archive_bytes: int
    file_count: int
    unpacked_bytes: int
    skipped: int
    languages: list[str]
    imported_at: datetime
    imported_by: uuid.UUID | None
    ai_consent: ConsentOut | None


class ConsentIn(Strict):
    """Whether pieces of the code may be sent to an AI provider. Turning it on is a decision
    about the client's code, so it is never the default."""

    allow: StrictBool


class ExcerptOut(BaseModel):
    path: str
    start: int
    lines: list[str]
    hidden: bool


Filename = Annotated[str, Field(min_length=1, max_length=200)]
