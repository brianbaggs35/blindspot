"""What the CVE routes take and give."""

from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

CveId = Annotated[str, StringConstraints(pattern=r"^CVE-\d{4}-\d{4,19}$", max_length=24)]
# What a CPE name part, a package name or an ecosystem can hold. Nothing here is ever put into a
# shell or a path, but the parts go into a request to another service, so they are kept plain.
Part = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._+:@/-]{1,100}$")]
Version = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._+~:-]{1,60}$")]

MAX_FINDING_CVES = 50


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CvssOut(BaseModel):
    score: float
    vector: str
    version: str
    severity: str | None


class KevOut(BaseModel):
    vendor: str
    product: str
    name: str
    added: date | None
    due: date | None
    ransomware: bool
    action: str


class EpssOut(BaseModel):
    score: float
    percentile: float
    date: date | None


class CveOut(BaseModel):
    """One CVE with everything known about it. `known` is false when no source has described it
    (yet); `stale` is true when something shown is older than a day and could not be refreshed;
    `notes` say why in words."""

    id: str
    known: bool
    stale: bool
    notes: list[str]
    source: str | None
    description: str
    cvss: CvssOut | None
    published: datetime | None
    modified: datetime | None
    cpes: list[str]
    fetched_at: datetime | None
    kev: KevOut | None
    epss: EpssOut | None


class CveList(BaseModel):
    cves: list[CveOut]


class MatchIn(Strict):
    """A product and a version: a CPE name (vendor optional) and/or a package of an ecosystem."""

    product: Part
    version: Version
    vendor: Part | None = None
    ecosystem: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9.:-]{1,40}$")] | None = None


class FindingCvesIn(Strict):
    ids: Annotated[list[CveId], Field(max_length=MAX_FINDING_CVES)]


class FeedOut(BaseModel):
    name: str
    label: str
    refreshed_at: datetime | None
    checked_at: datetime | None
    rows: int
    error: str
    stale: bool


class SourceOut(BaseModel):
    name: str
    paused: bool


class StatusOut(BaseModel):
    feeds: list[FeedOut]
    sources: list[SourceOut]
    nvd_key: bool
    nvd_key_last4: str | None


class SettingsIn(Strict):
    """The NVD API key; null removes it."""

    nvd_api_key: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9-]{8,100}$")] | None
