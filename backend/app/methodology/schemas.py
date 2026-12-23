"""What the methodology routes return and accept."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.methodology.diff import SpecDiff
from app.methodology.spec import RiskClass, Strict, Tag, Test, ToolId
from app.methodology.store import Origin

UpdateSource = Literal["origin", "upstream"]


class MethodologyOut(BaseModel):
    """A methodology in the list."""

    id: str
    name: str
    source_url: str
    license: str
    origin: Origin
    enabled: bool
    version_number: int
    version_label: str
    content_hash: str
    categories: int
    tests: int
    authored_playbooks: int
    custom_playbooks: int
    manual_review_tests: int
    imported_at: datetime
    can_update_from_upstream: bool


class TestSummary(BaseModel):
    """One test in the outline. The playbook is read with the test."""

    __test__ = False

    id: str
    name: str
    reference: str | None
    risk_class: RiskClass
    tags: list[Tag]
    requires: list[Tag]
    tools: list[ToolId]
    manual_review: bool
    playbook_source: Literal["generated", "authored", "custom"]


class CategoryOut(BaseModel):
    id: str
    name: str
    reporting_label: str | None
    tests: list[TestSummary]


class MethodologyDetail(MethodologyOut):
    """A methodology with its categories and the outline of every test."""

    category_list: list[CategoryOut]


class OrderedTest(BaseModel):
    id: str
    name: str


class OrderedCategory(BaseModel):
    id: str
    name: str
    tests: list[OrderedTest]


class OrderOut(BaseModel):
    """The categories and their tests in the order the agents work through them. `changed` says
    it is not the checklist's own."""

    changed: bool
    categories: list[OrderedCategory]


class TestDetail(BaseModel):
    """One test with its playbook."""

    __test__ = False

    methodology_id: str
    category_id: str
    category_name: str
    test: Test


class EnabledIn(Strict):
    enabled: bool


class VersionOut(BaseModel):
    number: int
    label: str
    content_hash: str
    source: str
    created_at: datetime
    tests: int


class UpdateCheck(BaseModel):
    """What applying an update would change. Nothing is applied by looking."""

    source: str
    # Where the candidate was read from, in words: an address, a folder or the release.
    location: str
    current_hash: str
    current_label: str
    current_number: int
    # Where the version in use came from: "bundled", "folder" or "upstream".
    current_source: str
    current_tests: int
    candidate_hash: str
    candidate_label: str
    candidate_tests: int
    changed: bool
    # The earlier version the candidate is the same as, when applying it would go back to it.
    restores: int | None
    # Whether the candidate is dated before the version in use.
    older: bool
    # Pentests already created, which keep the version they started with.
    pentests: int
    diff: SpecDiff


class ApplyIn(Strict):
    """Apply the candidate the administrator was shown. The hash says which one that was."""

    source: UpdateSource = "origin"
    candidate_hash: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    # The version in use that the changes were shown against.
    current_hash: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")


class ReloadOut(BaseModel):
    """What reading the packs folder found."""

    added: list[str]
    updates_available: list[str]
    problems: dict[str, str]
