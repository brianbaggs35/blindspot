"""The dashboard route: what it counts, what it leaves out, and who may read it."""

import uuid
from typing import Any

import psycopg
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb
from tests.conftest import add_account, another_browser, app_of
from tests.pentest_helpers import make
from tests.test_ai_api import add_provider, admin_api
from tests.test_findings_api import write
from tests.test_pentest_gate import authorized, move

from app.db.events import connection_string
from app.tools.docker.own import OwnImage
from app.tools.settings import DockerState, Probe
from app.tools.settings_routes import get_probe

BUDGET = {"steps": 100, "tokens": 100000, "cost_usd": 5, "seconds": 3600}


class Machine:
    """A machine with no tools and no Docker, so every tool that needs a program cannot run."""

    def locate(self, binary: str) -> str | None:
        return None

    def docker(self) -> DockerState:
        return DockerState(False, "Docker is not connected.")

    def own_image(self) -> OwnImage:
        return OwnImage(None, "No image of its own.")


class Everything:
    """A machine where every program is found."""

    def locate(self, binary: str) -> str | None:
        return f"/usr/bin/{binary}"

    def docker(self) -> DockerState:
        return DockerState(True, "")

    def own_image(self) -> OwnImage:
        return OwnImage(None, "No image of its own.")


def use(admin: TestClient, probe: Probe) -> None:
    app_of(admin).dependency_overrides[get_probe] = lambda: probe


def dashboard(admin: TestClient) -> dict[str, Any]:
    answer = admin.get("/api/dashboard")
    assert answer.status_code == 200, answer.text
    return answer.json()


def sql(database_url: str, statement: str, *values: Any) -> None:
    with psycopg.connect(connection_string(database_url), autocommit=True) as connection:
        connection.execute(statement, values)  # type: ignore[arg-type]


def ledger(
    database_url: str, provider: dict[str, Any] | None, cost: Any, age: str = "0 days"
) -> None:
    sql(
        database_url,
        "INSERT INTO usage_ledger (id, provider_id, provider_name, model_id, input_tokens, "
        "output_tokens, cache_read_tokens, cache_write_tokens, cache_write_long_tokens, "
        "thinking_tokens, latency_ms, cost_usd, created_at) "
        "VALUES (%s, %s, %s, 'm', 100, 50, 0, 0, 0, 0, 10, %s, now() - %s::interval)",
        str(uuid.uuid4()),
        provider["id"] if provider else None,
        provider["name"] if provider else "Gone",
        cost,
        age,
    )


def mission(database_url: str, pentest_id: str, status: str, **extra: Any) -> str:
    made = str(uuid.uuid4())
    sql(
        database_url,
        "INSERT INTO mission (id, pentest_id, status, budget, spent, stop_reason) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        made,
        pentest_id,
        status,
        Jsonb(BUDGET),
        Jsonb(extra.get("spent", {})),
        extra.get("stop_reason", ""),
    )
    return made


def test_a_new_install_has_nothing_and_says_so(admin: TestClient) -> None:
    use(admin, Machine())
    shown = dashboard(admin)
    assert shown["pentests"] == {"total": 0, "draft": 0, "active": 0}
    assert shown["posture"] == {
        "open_total": 0,
        "by_severity": {"critical": 0, "high": 0, "medium": 0, "low": 0, "info": 0},
        "fixed": 0,
    }
    assert shown["recent_findings"] == []
    assert shown["coverage"] == {"pentests": 0, "covered": 0, "total": 0, "categories": []}
    assert shown["missions"] == {"running": [], "recent": []}
    assert shown["approvals"] == {"total": 0, "items": []}
    assert shown["spend"]["month_cost_usd"] == "0"
    assert shown["spend"]["providers"] == []
    # With no pentest yet, no provider is no problem; tools that need a program still are.
    assert not [one for one in shown["problems"]["items"] if one["kind"] == "provider"]
    assert shown["problems"]["tools_ready"] > 0  # the built-in tools need no program


def test_open_findings_are_counted_by_severity(admin: TestClient) -> None:
    first = make(admin, name="Shop")
    second = make(admin, name="Blog")
    write(admin, first, title="One", severity="critical")
    write(admin, first, title="Two", severity="low")
    two = write(admin, first, title="Three", severity="low")
    write(admin, second, title="Four", severity="high")
    done = write(admin, second, title="Five", severity="medium")
    admin.post(
        f"/api/pentests/{second['id']}/findings/{done['id']}/status", json={"status": "fixed"}
    )
    admin.delete(f"/api/pentests/{first['id']}/findings/{two['id']}")  # in the trash
    shown = dashboard(admin)
    assert shown["posture"]["by_severity"] == {
        "critical": 1,
        "high": 1,
        "medium": 0,
        "low": 1,
        "info": 0,
    }
    assert shown["posture"]["open_total"] == 3
    assert shown["posture"]["fixed"] == 1
    assert [(one["title"], one["pentest_name"]) for one in shown["recent_findings"]] == [
        ("Five", "Blog"),
        ("Four", "Blog"),
        ("Two", "Shop"),
        ("One", "Shop"),
    ]
    assert shown["pentests"] == {"total": 2, "draft": 2, "active": 0}


def test_what_is_archived_or_in_the_trash_is_left_out(admin: TestClient) -> None:
    kept = make(admin, name="Kept")
    gone = make(admin, name="Gone")
    old = make(admin, name="Old")
    for one in (kept, gone, old):
        write(admin, one, title=f"Finding of {one['name']}", severity="high")
    assert admin.post(f"/api/pentests/{old['id']}/archive").status_code == 200
    assert admin.delete(f"/api/pentests/{gone['id']}").status_code == 204
    shown = dashboard(admin)
    assert shown["posture"]["open_total"] == 1
    assert [one["pentest_name"] for one in shown["recent_findings"]] == ["Kept"]
    assert shown["pentests"]["total"] == 1


def test_coverage_counts_tests_that_were_done_in_pentests_past_the_draft(
    admin: TestClient,
) -> None:
    draft = make(admin, name="Draft")  # a draft is not counted
    assert draft
    made = authorized(admin, name="Running")
    assert move(admin, made, "running").status_code == 200
    checklist = admin.get(f"/api/pentests/{made['id']}/checklist").json()
    category = checklist["categories"][0]
    tests = category["tests"]
    for one in tests[:2]:
        assert (
            admin.put(
                f"/api/pentests/{made['id']}/checklist/{one['test_id']}", json={"status": "passed"}
            ).status_code
            == 200
        )
    assert (
        admin.put(
            f"/api/pentests/{made['id']}/checklist/{tests[2]['test_id']}",
            json={"status": "in_progress"},
        ).status_code
        == 200
    )
    shown = dashboard(admin)["coverage"]
    assert shown["pentests"] == 1
    applicable = [
        test
        for one in checklist["categories"]
        for test in one["tests"]
        if test["status"] != "not_applicable"
    ]
    assert shown["total"] == len(applicable)
    assert shown["covered"] == 2
    first = next(one for one in shown["categories"] if one["id"] == category["id"])
    assert (first["name"], first["covered"]) == (category["name"], 2)
    assert first["total"] == len([one for one in tests if one["status"] != "not_applicable"])


def test_missions_that_run_and_missions_that_ended(admin: TestClient, database_url: str) -> None:
    made = authorized(admin, name="Running pentest")
    assert move(admin, made, "running").status_code == 200
    live = mission(database_url, made["id"], "running", spent={"cost_usd": 0.5})
    paused = mission(database_url, made["id"], "paused")
    ended = mission(database_url, made["id"], "completed", stop_reason="All tests were done.")
    failed = mission(database_url, made["id"], "failed")
    shown = dashboard(admin)["missions"]
    assert {one["id"] for one in shown["running"]} == {live, paused}
    assert {one["id"] for one in shown["recent"]} == {ended, failed}
    card = next(one for one in shown["running"] if one["id"] == live)
    assert card["pentest_name"] == "Running pentest"
    assert card["spent_usd"] == "0.5"
    done = next(one for one in shown["recent"] if one["id"] == ended)
    assert done["stop_reason"] == "All tests were done."
    assert done["status"] == "completed"


def test_steps_that_wait_for_a_person_are_listed(admin: TestClient, database_url: str) -> None:
    made = authorized(admin, name="Shop")
    assert move(admin, made, "running").status_code == 200
    live = mission(database_url, made["id"], "running")
    ended = mission(database_url, made["id"], "completed")
    task = str(uuid.uuid4())
    other = str(uuid.uuid4())
    sql(
        database_url,
        "INSERT INTO mission_task (id, mission_id, kind, ref, name) VALUES (%s, %s, 'test', 'T-1', "
        "'Scan the open ports'), (%s, %s, 'test', 'T-2', 'Old test')",
        task,
        live,
        other,
        ended,
    )
    for seq, status, mission_id, task_id in (
        (1, "awaiting_approval", live, task),
        (2, "done", live, task),
        (3, "awaiting_approval", ended, other),  # its mission is over: nobody is waiting
    ):
        sql(
            database_url,
            "INSERT INTO mission_step (id, mission_id, task_id, seq, status, tool, request) "
            "VALUES (%s, %s, %s, %s, %s, 'c.nmap', %s)",
            str(uuid.uuid4()),
            mission_id,
            task_id,
            seq,
            status,
            Jsonb({"values": {}}),
        )
    shown = dashboard(admin)["approvals"]
    assert shown["total"] == 1
    [item] = shown["items"]
    assert (item["pentest_name"], item["tool"], item["task"], item["mission_id"]) == (
        "Shop",
        "c.nmap",
        "Scan the open ports",
        live,
    )


def test_spend_this_month_and_today_by_provider(api: TestClient, database_url: str) -> None:
    admin_api(api)
    openai = add_provider(api, name="OpenAI", monthly_budget_usd="10", hard_stop=True)
    other = add_provider(api, kind="anthropic", name="Claude")
    for provider, cost, age in (
        (openai, "2.5", "0 days"),
        (openai, "1.5", "3 days"),
        (other, None, "0 days"),  # a call with no known price
        (None, "0.25", "0 days"),  # a call to a provider that was removed since
    ):
        ledger(database_url, provider, cost, age)
    shown = dashboard(api)["spend"]
    by_name = {one["name"]: one for one in shown["providers"]}
    assert float(by_name["OpenAI"]["cost_usd"]) in (2.5, 4.0)  # 3 days ago may be last month
    assert by_name["OpenAI"]["budget_usd"] == "10.0000"
    assert by_name["OpenAI"]["hard_stop"] is True
    assert by_name["Claude"]["calls"] == 1
    assert by_name["Removed providers"]["id"] is None
    assert shown["unpriced_calls"] == 1
    assert shown["month_calls"] >= 3
    assert float(shown["today_cost_usd"]) == 2.75
    assert shown["month_tokens"] >= 160


def test_a_provider_near_or_over_its_budget_is_a_problem(
    api: TestClient, database_url: str
) -> None:
    admin_api(api)
    near = add_provider(api, name="Near", monthly_budget_usd="10")
    over = add_provider(api, kind="anthropic", name="Over", monthly_budget_usd="10", hard_stop=True)
    fine = add_provider(api, kind="openai", name="Fine", monthly_budget_usd="10")
    off = add_provider(api, kind="openai", name="Off", monthly_budget_usd="1", enabled=False)
    free = add_provider(api, kind="ollama-local", name="Free", api_key=None)
    for provider, cost in ((near, "8.5"), (over, "12"), (fine, "1"), (off, "5"), (free, "5")):
        ledger(database_url, provider, cost)
    titles = [
        one["title"] for one in dashboard(api)["problems"]["items"] if one["kind"] == "provider"
    ]
    assert titles == [
        "Near is close to its monthly budget",
        "Over is over its monthly budget",
    ]
    over_one = next(one for one in dashboard(api)["problems"]["items"] if "Over" in one["title"])
    assert "stopped" in over_one["detail"]
    assert over_one["href"] == "/ai-providers"


def test_agents_need_a_model_once_there_is_a_pentest(api: TestClient) -> None:
    admin_api(api)
    use(api, Everything())
    assert dashboard(api)["problems"]["items"] == []
    make(api)
    shown = dashboard(api)["problems"]
    assert [one["title"] for one in shown["items"]] == ["No AI model is switched on"]
    provider = add_provider(api)
    api.post(f"/api/providers/{provider['id']}/models", json={"model_id": "gpt-6-luna"})
    assert dashboard(api)["problems"]["items"] == []
    assert dashboard(api)["problems"]["providers_enabled"] == 1


def test_tools_that_cannot_run_are_listed_but_those_switched_off_are_not(
    admin: TestClient,
) -> None:
    use(admin, Machine())
    shown = dashboard(admin)["problems"]
    tools = [one for one in shown["items"] if one["kind"] == "tool"]
    assert tools
    assert shown["tools_ready"] < shown["tools_total"]
    assert all(one["href"] == "/tools" and one["detail"] for one in tools)
    first = tools[0]["title"].removesuffix(" cannot run")
    tool_id = next(one["id"] for one in admin.get("/api/tools").json() if one["name"] == first)
    admin.put(f"/api/tools/settings/{tool_id}", json={"enabled": False})
    after = dashboard(admin)["problems"]
    assert first not in [one["title"].removesuffix(" cannot run") for one in after["items"]]
    assert after["total"] == shown["total"] - 1
    use(admin, Everything())
    assert (
        dashboard(admin)["problems"]["tools_ready"]
        == dashboard(admin)["problems"]["tools_total"] - 1
    )


def test_the_list_of_problems_is_capped_but_counted(admin: TestClient) -> None:
    use(admin, Machine())
    shown = dashboard(admin)["problems"]
    assert len(shown["items"]) <= 12
    assert shown["total"] >= len(shown["items"])


def test_anyone_signed_in_can_read_it_and_nobody_else(admin: TestClient) -> None:
    add_account(admin, "vic")
    vic = another_browser(admin, "vic")
    assert vic.get("/api/dashboard").status_code == 200
    anonymous = TestClient(app_of(admin))
    assert anonymous.get("/api/dashboard").status_code == 401
