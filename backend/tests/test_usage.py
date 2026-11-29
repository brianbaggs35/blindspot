"""The usage routes: what the ledger adds up to, by day and by who made the calls, the budgets,
and who may export."""

import csv
import io
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import psycopg
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb
from tests.conftest import add_account, another_browser
from tests.pentest_helpers import make
from tests.test_ai_api import add_provider

from app.db.events import connection_string
from app.usage.service import budget_state, hit_rate


def sql(database_url: str, statement: str, *values: Any) -> None:
    with psycopg.connect(connection_string(database_url), autocommit=True) as connection:
        connection.execute(statement, values)  # type: ignore[arg-type]


def call(  # noqa: PLR0913  # a call has this many facts; keywords keep the tests readable
    database_url: str,
    *,
    provider: str = "OpenAI",
    model: str = "gpt",
    agent: str | None = None,
    run_id: str | None = None,
    age: str = "0 days",
    tokens: tuple[int, int, int, int] = (100, 50, 0, 0),
    cost: str | None = "0.5",
    latency: int = 100,
    long_cache: int = 0,
) -> None:
    """One row in the ledger, `age` old."""
    fresh, produced, read, written = tokens
    sql(
        database_url,
        "INSERT INTO usage_ledger (id, provider_id, provider_name, model_id, agent, run_id, "
        "input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, "
        "cache_write_long_tokens, thinking_tokens, latency_ms, cost_usd, created_at) "
        "VALUES (%s, (SELECT id FROM ai_provider WHERE name = %s), %s, %s, %s, %s, %s, %s, "
        "%s, %s, %s, 7, %s, %s, now() - %s::interval)",
        str(uuid.uuid4()),
        provider,
        provider,
        model,
        agent,
        run_id,
        fresh,
        produced,
        read,
        written,
        long_cache,
        latency,
        cost,
        age,
    )


def mission(database_url: str, pentest_id: str) -> str:
    made = str(uuid.uuid4())
    sql(
        database_url,
        "INSERT INTO mission (id, pentest_id, status, budget, spent, stop_reason) "
        "VALUES (%s, %s, 'completed', %s, %s, '')",
        made,
        pentest_id,
        Jsonb({"steps": 1, "tokens": 1, "cost_usd": 1, "seconds": 1}),
        Jsonb({}),
    )
    return made


def usage(client: TestClient, days: int | None = None) -> dict[str, Any]:
    answer = client.get("/api/usage", params={} if days is None else {"days": days})
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_a_new_install_has_nothing_and_still_draws_every_day(admin: TestClient) -> None:
    shown = usage(admin)
    assert shown["days"] == 30
    assert shown["totals"]["calls"] == 0
    assert shown["totals"]["cost_usd"] == "0"
    assert shown["totals"]["cache_hit_rate"] is None
    assert len(shown["by_day"]) == 30
    assert {one["calls"] for one in shown["by_day"]} == {0}
    assert shown["by_provider"] == shown["by_model"] == shown["by_agent"] == []
    assert shown["by_pentest"] == []
    assert shown["budgets"] == []
    first = datetime.fromisoformat(shown["since"])
    last = datetime.fromisoformat(shown["until"])
    assert last - first == timedelta(days=30)
    assert shown["by_day"][-1]["day"] == (last - timedelta(days=1)).date().isoformat()


def test_the_totals_add_up_tokens_cache_cost_and_latency(
    admin: TestClient, database_url: str
) -> None:
    call(database_url, tokens=(100, 50, 300, 100), cost="1.25", latency=100)
    call(database_url, tokens=(200, 20, 0, 0), cost="0.75", latency=300)
    call(database_url, tokens=(10, 5, 0, 0), cost=None, latency=200)
    totals = usage(admin)["totals"]
    assert totals["calls"] == 3
    assert totals["input_tokens"] == 310
    assert totals["output_tokens"] == 75
    assert totals["thinking_tokens"] == 21
    assert totals["cache_read_tokens"] == 300
    assert totals["cache_write_tokens"] == 100
    assert Decimal(totals["cost_usd"]) == Decimal("2.00")
    assert totals["unpriced_calls"] == 1
    assert totals["avg_latency_ms"] == 200
    # Read from the cache / (new input + read + written) = 300 / 710.
    assert totals["cache_hit_rate"] == 300 / 710


def test_the_long_cache_counts_as_written_too(admin: TestClient, database_url: str) -> None:
    call(database_url, tokens=(0, 0, 0, 5), long_cache=7)
    assert usage(admin)["totals"]["cache_write_tokens"] == 12


def test_each_day_is_its_own_row_and_the_range_is_respected(
    admin: TestClient, database_url: str
) -> None:
    call(database_url, age="0 days", cost="1")
    call(database_url, age="0 days", cost="2")
    call(database_url, age="2 days", cost="4")
    call(database_url, age="40 days", cost="8")  # out of the 30 days
    shown = usage(admin, 7)
    assert len(shown["by_day"]) == 7
    by_day = [Decimal(one["cost_usd"]) for one in shown["by_day"]]
    assert by_day[-1] == 3
    assert by_day[-3] == 4
    assert sum(by_day) == 7
    assert Decimal(shown["totals"]["cost_usd"]) == 7
    wide = usage(admin, 90)
    assert Decimal(wide["totals"]["cost_usd"]) == 15
    assert len(wide["by_day"]) == 90


def test_a_provider_a_model_and_an_agent_each_get_their_rows_dearest_first(
    admin: TestClient, database_url: str
) -> None:
    call(database_url, provider="A", model="small", agent="recon", cost="1")
    call(database_url, provider="A", model="big", agent=None, cost="5")
    call(database_url, provider="B", model="big", agent="recon", cost="2")
    shown = usage(admin)
    assert [(one["key"], one["calls"]) for one in shown["by_provider"]] == [("A", 2), ("B", 1)]
    assert [one["key"] for one in shown["by_model"]] == ["big", "small"]
    assert Decimal(shown["by_model"][0]["cost_usd"]) == 7
    assert [(one["key"], one["label"]) for one in shown["by_agent"]] == [
        ("none", "No agent"),
        ("recon", "recon"),
    ]
    recon = next(one for one in shown["by_agent"] if one["key"] == "recon")
    assert recon["calls"] == 2
    assert Decimal(recon["cost_usd"]) == 3


def test_a_breakdown_stops_at_fifty_rows(admin: TestClient, database_url: str) -> None:
    for number in range(55):
        call(database_url, model=f"model-{number:02d}", cost="0.01")
    assert len(usage(admin)["by_model"]) == 50


def test_calls_are_traced_to_the_pentest_through_their_mission(
    admin: TestClient, database_url: str
) -> None:
    shop = make(admin, name="Shop")
    blog = make(admin, name="Blog")
    one, two = mission(database_url, shop["id"]), mission(database_url, shop["id"])
    other = mission(database_url, blog["id"])
    call(database_url, run_id=one, cost="1")
    call(database_url, run_id=two, cost="2")
    call(database_url, run_id=other, cost="0.5")
    call(database_url, run_id=None, cost="0.25")  # a chat answer: no mission
    call(database_url, run_id=str(uuid.uuid4()), cost="0.1")  # a mission that is gone
    rows = {one["label"]: one for one in usage(admin)["by_pentest"]}
    assert Decimal(rows["Shop"]["cost_usd"]) == 3
    assert rows["Shop"]["calls"] == 2
    assert rows["Shop"]["key"] == shop["id"]
    assert Decimal(rows["Blog"]["cost_usd"]) == Decimal("0.5")
    assert rows["Not tied to a pentest"]["calls"] == 2
    assert rows["Not tied to a pentest"]["key"] == "none"


def test_budgets_say_ok_warning_or_over_by_this_months_spend(
    admin: TestClient, database_url: str
) -> None:
    add_provider(admin, name="Calm", monthly_budget_usd="100")
    add_provider(admin, name="Close", monthly_budget_usd="10", hard_stop=True)
    add_provider(admin, name="Spent", monthly_budget_usd="1")
    add_provider(admin, name="Free")  # no budget: not listed
    call(database_url, provider="Calm", cost="1")
    call(database_url, provider="Close", cost="8")
    call(database_url, provider="Spent", cost="1")
    sql(  # last month's spend does not count
        database_url,
        "UPDATE usage_ledger SET created_at = now() - interval '70 days' "
        "WHERE provider_name = 'Calm'",
    )
    shown = usage(admin)["budgets"]
    by_name = {one["name"]: one for one in shown}
    assert list(by_name) == ["Calm", "Close", "Spent"]
    assert (by_name["Calm"]["state"], by_name["Calm"]["percent"]) == ("ok", 0)
    assert (by_name["Close"]["state"], by_name["Close"]["percent"]) == ("warning", 80)
    assert by_name["Close"]["hard_stop"] is True
    assert (by_name["Spent"]["state"], by_name["Spent"]["percent"]) == ("over", 100)
    assert Decimal(by_name["Spent"]["budget_usd"]) == 1


def test_a_budget_of_nothing_is_over_at_once() -> None:
    assert budget_state(Decimal(0), Decimal(0)) == "over"
    assert budget_state(Decimal("0.79"), Decimal(1)) == "ok"
    assert budget_state(Decimal("0.8"), Decimal(1)) == "warning"
    assert budget_state(Decimal(1), Decimal(1)) == "over"
    assert hit_rate(0, 0, 0) is None
    assert hit_rate(1, 1, 2) == 0.25


def test_a_zero_budget_shows_as_fully_used(admin: TestClient) -> None:
    add_provider(admin, name="Locked", monthly_budget_usd="0")
    shown = usage(admin)["budgets"][0]
    assert (shown["state"], shown["percent"]) == ("over", 100)


def test_a_huge_overspend_is_capped_for_the_bar(admin: TestClient, database_url: str) -> None:
    add_provider(admin, name="Tiny", monthly_budget_usd="0.01")
    call(database_url, provider="Tiny", cost="500")
    assert usage(admin)["budgets"][0]["percent"] == 999


def test_the_range_is_checked(admin: TestClient) -> None:
    for days in (0, 367, -1):
        assert admin.get("/api/usage", params={"days": days}).status_code == 422
    assert admin.get("/api/usage", params={"days": "x"}).status_code == 422
    assert admin.get("/api/usage", params={"days": 1}).json()["by_day"][0]["calls"] == 0


def test_anyone_signed_in_reads_the_page_but_only_an_administrator_exports(
    admin: TestClient,
) -> None:
    add_account(admin, "viewer1", "viewer")
    viewer = another_browser(admin, "viewer1")
    assert viewer.get("/api/usage").status_code == 200
    assert viewer.get("/api/usage/export").status_code == 403
    assert TestClient(admin.app).get("/api/usage").status_code == 401


def rows_of(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


def test_the_export_is_a_csv_of_the_calls_that_a_spreadsheet_will_not_run(
    admin: TestClient, database_url: str
) -> None:
    shop = make(admin, name="Shop")
    run = mission(database_url, shop["id"])
    call(database_url, agent="=HYPERLINK(1)", run_id=run, cost="1.5", age="1 day")
    call(database_url, provider="+Other", cost=None, tokens=(1, 2, 3, 4))
    answer = admin.get("/api/usage/export", params={"days": 7})
    assert answer.status_code == 200
    assert answer.headers["content-type"].startswith("text/csv")
    assert answer.headers["x-content-type-options"] == "nosniff"
    assert answer.headers["content-disposition"].startswith(
        'attachment; filename="blindspot-usage-'
    )
    rows = rows_of(answer.text)
    assert [one["provider"] for one in rows] == ["'+Other", "OpenAI"]  # newest first
    assert rows[0]["cost_usd"] == ""
    assert rows[0]["cache_read_tokens"] == "3"
    assert rows[1]["agent"] == "'=HYPERLINK(1)"
    assert rows[1]["mission"] == run
    assert rows[1]["pentest"] == shop["id"]
    assert rows[1]["cost_usd"] == "1.50000000"
    assert datetime.fromisoformat(rows[1]["time"]).tzinfo == UTC


def test_the_export_leaves_a_trace_and_respects_the_range(
    admin: TestClient, database_url: str
) -> None:
    call(database_url, age="0 days")
    call(database_url, age="20 days")
    assert len(rows_of(admin.get("/api/usage/export", params={"days": 3}).text)) == 1
    assert len(rows_of(admin.get("/api/usage/export").text)) == 2
    with psycopg.connect(connection_string(database_url)) as connection:
        found = connection.execute(
            "SELECT detail FROM audit_event WHERE action = 'usage.export' ORDER BY id"
        ).fetchall()
    assert [row[0] for row in found] == [
        {"days": 3, "count": 1},
        {"days": 30, "count": 2},
    ]
