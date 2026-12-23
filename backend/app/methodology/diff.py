"""What differs between two snapshots of a methodology, with the value before and after for
everything that differs, so an update can be reviewed exactly before it is applied."""

from datetime import date

from pydantic import BaseModel

from app.methodology.spec import Category, MethodologySpec, Test, hash_of

Value = str | list[str] | None

_DETAILS = ("name", "version", "source_url", "license", "upstream_url")
_CATEGORY_FIELDS = ("name", "reporting_label")
_TEST_FIELDS = (
    "name",
    "reference",
    "objectives",
    "tags",
    "risk_class",
    "requires",
    "approach",
    "playbook_source",
)
_PLAYBOOK_FIELDS = (
    "summary",
    "instructions",
    "tools",
    "manual_review",
    "safe_steps",
    "active_steps",
    "intrusive_steps",
    "evidence",
    "success",
    "failure",
    "not_applicable",
)
_SNAPSHOT_PREFIX = "snapshot "


class FieldChange(BaseModel):
    """One value that differs. `before` is None for something new, `after` for something gone."""

    field: str
    before: Value = None
    after: Value = None


class TestDiff(BaseModel):
    """A test that is added, removed or changed."""

    __test__ = False

    id: str
    name: str
    category: str
    changes: list[FieldChange]
    # An administrator replaced this test's playbook, so the playbook's own changes are not used.
    own_playbook: bool = False


class CategoryRef(BaseModel):
    """A category that is added or removed."""

    id: str
    name: str
    tests: int


class CategoryChange(BaseModel):
    """A category that is in both but is described differently."""

    id: str
    name: str
    changes: list[FieldChange]


class SpecDiff(BaseModel):
    """Everything that differs between the snapshot in use and another."""

    details: list[FieldChange] = []
    categories_added: list[CategoryRef] = []
    categories_removed: list[CategoryRef] = []
    categories_changed: list[CategoryChange] = []
    added: list[TestDiff] = []
    removed: list[TestDiff] = []
    changed: list[TestDiff] = []
    # The order of what is in both: the categories, then the tests of each category (`field` is the
    # category's id).
    category_order: FieldChange | None = None
    test_order: list[FieldChange] = []

    @property
    def is_empty(self) -> bool:
        return not any(dict(self).values())


def _value(raw: object) -> Value:
    if raw is None:
        return None
    if isinstance(raw, bool):
        return "Yes" if raw else "No"
    if isinstance(raw, list):
        return [str(item) for item in raw]  # pyright: ignore[reportUnknownVariableType,reportUnknownArgumentType]
    return str(raw)


def _values(test: Test) -> dict[str, Value]:
    """A test as the named values it is compared by."""
    plain = {name: _value(getattr(test, name)) for name in _TEST_FIELDS}
    playbook = {
        f"playbook.{name}": _value(getattr(test.playbook, name)) for name in _PLAYBOOK_FIELDS
    }
    return plain | playbook


def _changes(before: dict[str, Value], after: dict[str, Value]) -> list[FieldChange]:
    return [
        FieldChange(field=name, before=before.get(name), after=after.get(name))
        for name in (before or after)
        if before.get(name) != after.get(name) and (before.get(name) or after.get(name))
    ]


def _tests(spec: MethodologySpec) -> dict[str, tuple[str, Test]]:
    return {test.id: (category.id, test) for category in spec.categories for test in category.tests}


def _test_diff(category: str, test: Test, changes: list[FieldChange]) -> TestDiff:
    return TestDiff(id=test.id, name=test.name, category=category, changes=changes)


def _ref(category: Category) -> CategoryRef:
    return CategoryRef(id=category.id, name=category.name, tests=len(category.tests))


def _category_values(category: Category) -> dict[str, Value]:
    return {name: _value(getattr(category, name)) for name in _CATEGORY_FIELDS}


def _reordered(field: str, before: list[str], after: list[str]) -> FieldChange | None:
    """A change of order among what both have; what was added or removed is listed on its own."""
    kept_before = [one for one in before if one in after]
    kept_after = [one for one in after if one in before]
    if kept_before == kept_after:
        return None
    return FieldChange(field=field, before=kept_before, after=kept_after)


def diff_specs(old: MethodologySpec, new: MethodologySpec) -> SpecDiff:
    """Compare two snapshots: every detail, category, test and order."""
    before, after = _tests(old), _tests(new)
    old_categories = {category.id: category for category in old.categories}
    new_categories = {category.id: category for category in new.categories}

    changed: list[TestDiff] = []
    for test_id, (category, test) in after.items():
        if test_id not in before:
            continue
        differing = _changes(_values(before[test_id][1]), _values(test))
        if differing:
            changed.append(_test_diff(category, test, differing))

    categories_changed: list[CategoryChange] = []
    test_order: list[FieldChange] = []
    for category_id, category in new_categories.items():
        previous = old_categories.get(category_id)
        if previous is None:
            continue
        differing = _changes(_category_values(previous), _category_values(category))
        if differing:
            categories_changed.append(
                CategoryChange(id=category_id, name=category.name, changes=differing)
            )
        order = _reordered(
            category_id,
            [test.id for test in previous.tests],
            [test.id for test in category.tests],
        )
        if order:
            test_order.append(order)

    return SpecDiff(
        details=_changes(
            {name: _value(getattr(old, name)) for name in _DETAILS},
            {name: _value(getattr(new, name)) for name in _DETAILS},
        ),
        categories_added=[
            _ref(category) for key, category in new_categories.items() if key not in old_categories
        ],
        categories_removed=[
            _ref(category) for key, category in old_categories.items() if key not in new_categories
        ],
        categories_changed=categories_changed,
        added=[
            _test_diff(category, test, _changes({}, _values(test)))
            for test_id, (category, test) in after.items()
            if test_id not in before
        ],
        removed=[
            _test_diff(category, test, _changes(_values(test), {}))
            for test_id, (category, test) in before.items()
            if test_id not in after
        ],
        changed=changed,
        category_order=_reordered("categories", list(old_categories), list(new_categories)),
        test_order=test_order,
    )


def unversioned_hash(spec: MethodologySpec) -> str:
    """A fingerprint of everything but the version label. A checklist fetched from upstream is
    labelled with the day it was fetched, which says nothing about whether it differs."""
    return hash_of(spec.model_dump(mode="json", exclude={"version"}))


def snapshot_day(label: str) -> date | None:
    """The day in a "snapshot YYYY-MM-DD" label, or None for any other version label."""
    if not label.startswith(_SNAPSHOT_PREFIX):
        return None
    try:
        return date.fromisoformat(label.removeprefix(_SNAPSHOT_PREFIX))
    except ValueError:
        return None


def is_older(candidate: str, current: str) -> bool:
    """Whether a dated version label is earlier than the dated label in use."""
    theirs, ours = snapshot_day(candidate), snapshot_day(current)
    return theirs is not None and ours is not None and theirs < ours
