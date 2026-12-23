"""The order the agents work through a methodology.

A methodology comes with its own order (the checklist's), and that is the order unless an
administrator sets another: which category runs first, and which test runs first inside each. What
the saved order does not name keeps the checklist's order after what it does name, so a test that an
update to the methodology adds still runs.
"""

import uuid
from typing import Annotated

from pydantic import Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import MethodologyOrder
from app.errors import AppError
from app.methodology.spec import MethodologySpec, Strict

Id = Annotated[str, StringConstraints(min_length=1, max_length=64)]
MAX_IDS = 500


class Order(Strict):
    """Category ids in the order they run, and for any category the order of its test ids."""

    categories: list[Id] = Field(default_factory=list[str], max_length=MAX_IDS)
    tests: dict[Id, Annotated[list[Id], Field(max_length=MAX_IDS)]] = Field(
        default_factory=dict[str, list[str]], max_length=MAX_IDS
    )


def _ranked[T](items: list[T], ids: list[str], key: list[str]) -> list[T]:
    """`items` (whose ids are `key`, in step) with the ones named in `ids` first, in that order,
    and the rest as they were."""
    rank = {one: place for place, one in enumerate(ids)}
    ordered = sorted(range(len(items)), key=lambda at: rank.get(key[at], len(rank) + at))
    return [items[at] for at in ordered]


def in_order(spec: MethodologySpec, order: Order) -> MethodologySpec:
    """A copy of the methodology with its categories and tests in the order to run them."""
    categories = [
        category.model_copy(
            update={
                "tests": _ranked(
                    category.tests,
                    order.tests.get(category.id, []),
                    [test.id for test in category.tests],
                )
            }
        )
        for category in spec.categories
    ]
    return spec.model_copy(
        update={
            "categories": _ranked(
                categories, order.categories, [category.id for category in categories]
            )
        }
    )


def _problem(given: list[str], known: set[str], what: str) -> str | None:
    if len(set(given)) != len(given):
        return f"A {what} is listed twice."
    unknown = next((one for one in given if one not in known), None)
    return f"There is no {what} {unknown} in this methodology." if unknown else None


def check(spec: MethodologySpec, order: Order) -> None:
    """Refuse an order that names something the methodology does not have, or names it twice."""
    tests = {category.id: {test.id for test in category.tests} for category in spec.categories}
    problem = _problem(order.categories, set(tests), "category")
    for category, listed in order.tests.items():
        if problem:
            break
        problem = (
            _problem(listed, tests[category], "test")
            if category in tests
            else f"There is no category {category} in this methodology."
        )
    if problem:
        raise AppError(422, "invalid_order", "That order cannot be used", problem)


def _ids(spec: MethodologySpec) -> list[tuple[str, list[str]]]:
    return [(category.id, [test.id for test in category.tests]) for category in spec.categories]


def changes(spec: MethodologySpec, order: Order) -> bool:
    """Whether the order runs anything differently from the checklist."""
    return _ids(in_order(spec, order)) != _ids(spec)


async def load_order(session: AsyncSession, methodology_id: str) -> Order:
    row = await session.get(MethodologyOrder, methodology_id)
    return Order.model_validate(row.sequence) if row else Order()


async def save_order(
    session: AsyncSession,
    methodology_id: str,
    spec: MethodologySpec,
    order: Order,
    user_id: uuid.UUID,
) -> None:
    """Keep the order, or forget it when it runs things as the checklist does anyway."""
    row = await session.get(MethodologyOrder, methodology_id)
    if not changes(spec, order):
        if row is not None:
            await session.delete(row)
        return
    if row is None:
        row = MethodologyOrder(methodology_id=methodology_id)
        session.add(row)
    row.sequence, row.updated_by = order.model_dump(mode="json"), user_id
