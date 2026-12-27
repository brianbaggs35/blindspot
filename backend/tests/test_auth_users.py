"""Accounts, the audit trail, the read-only role, the cross-site check and the route policies."""

import uuid

import psycopg
import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from tests.conftest import GOOD_PASSWORD, SAME_SITE, add_account, another_browser, app_of, set_up

from app.auth.deps import Policy
from app.db.events import connection_string
from app.routers import ROUTERS


def routes() -> list[APIRoute]:
    return [route for router in ROUTERS for route in router.routes if isinstance(route, APIRoute)]


def test_an_administrator_adds_lists_and_changes_accounts(api: TestClient) -> None:
    set_up(api)
    ann = add_account(api, "Ann", "viewer")
    listed = api.get("/api/users").json()
    assert [one["username"] for one in listed] == ["admin", "ann"]
    assert all("password" not in key for one in listed for key in one)

    changed = api.patch(f"/api/users/{ann}", json={"display_name": "Ann A.", "role": "admin"})
    assert changed.json()["display_name"] == "Ann A."
    assert changed.json()["role"] == "admin"
    blank = api.patch(f"/api/users/{ann}", json={"display_name": ""})
    assert blank.json()["display_name"] == "ann"


def test_usernames_and_passwords_are_checked_when_adding(api: TestClient) -> None:
    set_up(api)
    add_account(api, "ann")
    taken = api.post("/api/users", json={"username": "ANN", "password": GOOD_PASSWORD})
    assert (taken.status_code, taken.json()["code"]) == (409, "username_taken")
    bad = api.post("/api/users", json={"username": "a", "password": GOOD_PASSWORD})
    assert bad.json()["code"] == "username_invalid"
    weak = api.post("/api/users", json={"username": "bob", "password": "weak"})
    assert weak.json()["code"] == "password_rejected"
    extra = api.post(
        "/api/users", json={"username": "bob", "password": GOOD_PASSWORD, "is_admin": True}
    )
    assert extra.status_code == 422
    assert len(api.get("/api/users").json()) == 2  # the failed attempts left nothing behind


def test_an_account_that_does_not_exist_is_not_found(api: TestClient) -> None:
    set_up(api)
    missing = uuid.uuid4()
    assert api.patch(f"/api/users/{missing}", json={"is_active": False}).status_code == 404
    assert api.delete(f"/api/users/{missing}").status_code == 404
    assert api.post(f"/api/users/{missing}/sign-out").status_code == 404
    reset = api.post(f"/api/users/{missing}/password", json={"password": GOOD_PASSWORD})
    assert reset.status_code == 404


def test_you_cannot_lock_yourself_out(api: TestClient) -> None:
    set_up(api)
    me = api.get("/api/auth/me").json()["id"]
    for change in ({"role": "viewer"}, {"is_active": False}):
        answer = api.patch(f"/api/users/{me}", json=change)
        assert (answer.status_code, answer.json()["code"]) == (409, "own_account")
    assert api.delete(f"/api/users/{me}").status_code == 409
    renamed = api.patch(f"/api/users/{me}", json={"display_name": "The Boss"})
    assert renamed.json()["display_name"] == "The Boss"


def test_a_password_reset_signs_the_account_out(api: TestClient) -> None:
    set_up(api)
    ann = add_account(api, "ann")
    browser = another_browser(api, "ann")
    weak = api.post(f"/api/users/{ann}/password", json={"password": "weak"})
    assert weak.json()["code"] == "password_rejected"
    assert (
        api.post(
            f"/api/users/{ann}/password", json={"password": "a different passphrase"}
        ).status_code
        == 204
    )
    assert browser.get("/api/auth/me").status_code == 401
    assert (
        another_browser(api, "ann", "a different passphrase").get("/api/auth/me").status_code == 200
    )


def test_an_administrator_can_sign_an_account_out(api: TestClient) -> None:
    set_up(api)
    ann = add_account(api, "ann")
    browser = another_browser(api, "ann")
    assert api.post(f"/api/users/{ann}/sign-out").status_code == 204
    assert browser.get("/api/auth/me").status_code == 401


def test_removing_an_account_keeps_what_it_did_in_the_audit_trail(api: TestClient) -> None:
    set_up(api)
    ann = add_account(api, "ann")
    another_browser(api, "ann")
    assert api.delete(f"/api/users/{ann}").status_code == 204
    assert [one["username"] for one in api.get("/api/users").json()] == ["admin"]
    events = api.get("/api/audit", params={"actor": "ann"}).json()["items"]
    assert [one["action"] for one in events] == ["auth.login"]


def test_a_viewer_can_look_but_not_change(api: TestClient) -> None:
    set_up(api)
    add_account(api, "vera", "viewer")
    vera = another_browser(api, "vera")
    assert vera.get("/api/auth/me").json()["role"] == "viewer"
    for answer in (
        vera.get("/api/users"),
        vera.post("/api/users", json={"username": "x" * 5, "password": GOOD_PASSWORD}),
        vera.get("/api/audit"),
    ):
        assert (answer.status_code, answer.json()["code"]) == (403, "read_only")
    # What a person does to their own account is allowed to everyone.
    assert vera.get("/api/auth/sessions").status_code == 200
    assert vera.post("/api/auth/logout").status_code == 204


def test_the_audit_trail_filters_and_pages(api: TestClient) -> None:
    set_up(api)
    for name in ("ann", "bob", "cat"):
        add_account(api, name)
    everything = api.get("/api/audit", params={"limit": 200}).json()["items"]
    assert [one["action"] for one in everything][-1] == "auth.setup"  # newest first
    first = api.get("/api/audit", params={"limit": 2}).json()
    assert len(first["items"]) == 2
    second = api.get("/api/audit", params={"limit": 2, "before": first["next_before"]}).json()
    assert [one["id"] for one in first["items"] + second["items"]] == [
        one["id"] for one in everything[:4]
    ]
    last = api.get("/api/audit", params={"limit": 200, "before": everything[-1]["id"]}).json()
    assert last == {"items": [], "next_before": None}
    created = api.get("/api/audit", params={"action": "user.create"}).json()["items"]
    assert len(created) == 3
    assert created[0]["detail"] == {"username": "cat", "role": "viewer"}
    assert api.get("/api/audit", params={"outcome": "failure"}).json()["items"] == []
    assert len(api.get("/api/audit", params={"since": "2999-01-01T00:00:00Z"}).json()["items"]) == 0
    assert len(api.get("/api/audit", params={"since": "2000-01-01T00:00:00Z"}).json()["items"]) == 4
    assert api.get("/api/audit", params={"outcome": "maybe"}).status_code == 422


def test_the_audit_trail_records_the_address_and_browser(api: TestClient) -> None:
    set_up(api)
    event = api.get("/api/audit").json()["items"][0]
    assert event["ip_address"] == "testclient"
    assert event["user_agent"] == "testclient"
    assert event["actor_name"] == "admin"


def test_a_request_from_another_site_is_refused(api: TestClient) -> None:
    set_up(api)
    cookie = api.cookies
    hostile = TestClient(app_of(api), base_url="https://testserver", raise_server_exceptions=False)
    hostile.cookies = cookie
    for headers in (
        {},  # the cookie but nothing to show where the request is from
        {"Origin": "https://evil.test"},
        {"Sec-Fetch-Site": "cross-site", "Origin": "https://testserver"},
    ):
        answer = hostile.post("/api/auth/logout", headers=headers)
        assert (answer.status_code, answer.json()["code"]) == (403, "cross_site_request")
    assert api.get("/api/auth/me").status_code == 200  # nothing was done
    assert answer.headers["x-request-id"]


def test_a_foreign_origin_is_refused_even_without_a_cookie(api: TestClient) -> None:
    bare = TestClient(app_of(api), base_url="https://testserver", raise_server_exceptions=False)
    answer = bare.post(
        "/api/auth/login",
        json={"username": "admin", "password": GOOD_PASSWORD},
        headers={"Origin": "https://evil.test"},
    )
    assert answer.status_code == 403


def test_reading_needs_no_proof_of_origin(api: TestClient) -> None:
    set_up(api)
    plain = TestClient(app_of(api), base_url="https://testserver")
    plain.cookies = api.cookies
    assert plain.get("/api/auth/me").status_code == 200


def test_every_route_says_who_may_use_it(api: TestClient) -> None:
    """A route with no policy would be open to everyone by accident."""
    found: dict[tuple[str, str], str] = {}
    for route in routes():
        policies = {
            dependency.call.name
            for dependency in route.dependant.dependencies
            if isinstance(dependency.call, Policy)
        }
        assert len(policies) == 1, f"{route.path} needs exactly one policy, has {policies}"
        for method in route.methods or set():
            found[method, route.path] = policies.pop()
    assert found == {
        ("GET", "/api/health"): "public",
        ("GET", "/api/ready"): "public",
        ("GET", "/api/status"): "user",
        ("GET", "/api/auth/status"): "public",
        ("POST", "/api/auth/setup"): "public",
        ("POST", "/api/setup/check"): "public",
        ("POST", "/api/setup/tls/verify"): "public",
        ("POST", "/api/setup/tls/status"): "public",
        ("GET", "/api/certificates"): "admin",
        ("POST", "/api/certificates/issue"): "admin",
        ("PUT", "/api/certificates/renewal"): "admin",
        ("POST", "/api/certificates/renew"): "admin",
        ("GET", "/api/certificates/jobs/{job_id}"): "admin",
        ("POST", "/api/auth/login"): "public",
        ("POST", "/api/auth/logout"): "user",
        ("GET", "/api/auth/me"): "user",
        ("POST", "/api/auth/password"): "user",
        ("GET", "/api/auth/sessions"): "user",
        ("DELETE", "/api/auth/sessions/{session_id}"): "user",
        ("GET", "/api/auth/passkeys"): "user",
        ("POST", "/api/auth/passkeys/register/options"): "user",
        ("POST", "/api/auth/passkeys/register"): "user",
        ("PATCH", "/api/auth/passkeys/{passkey_id}"): "user",
        ("DELETE", "/api/auth/passkeys/{passkey_id}"): "user",
        ("POST", "/api/auth/passkeys/login/options"): "public",
        ("POST", "/api/auth/passkeys/login"): "public",
        ("GET", "/api/ai/kinds"): "user",
        ("GET", "/api/ai/catalog"): "user",
        ("GET", "/api/providers"): "user",
        ("POST", "/api/providers"): "admin",
        ("GET", "/api/providers/{provider_id}"): "user",
        ("PATCH", "/api/providers/{provider_id}"): "admin",
        ("DELETE", "/api/providers/{provider_id}"): "admin",
        ("GET", "/api/providers/{provider_id}/models"): "user",
        ("POST", "/api/providers/{provider_id}/models"): "admin",
        ("PATCH", "/api/providers/{provider_id}/models/{model_ref}"): "admin",
        ("DELETE", "/api/providers/{provider_id}/models/{model_ref}"): "admin",
        ("GET", "/api/ai/role-defaults"): "user",
        ("PUT", "/api/ai/role-defaults/{role}"): "admin",
        ("DELETE", "/api/ai/role-defaults/{role}"): "admin",
        ("POST", "/api/providers/{provider_id}/test"): "admin",
        ("POST", "/api/providers/{provider_id}/models/fetch"): "admin",
        ("GET", "/api/methodologies"): "user",
        ("POST", "/api/methodologies/reload"): "admin",
        ("GET", "/api/methodologies/{methodology_id}"): "user",
        ("PATCH", "/api/methodologies/{methodology_id}"): "admin",
        ("GET", "/api/methodologies/{methodology_id}/versions"): "user",
        ("GET", "/api/methodologies/{methodology_id}/tests/{test_id}"): "user",
        ("PUT", "/api/methodologies/{methodology_id}/tests/{test_id}/playbook"): "admin",
        ("DELETE", "/api/methodologies/{methodology_id}/tests/{test_id}/playbook"): "admin",
        ("GET", "/api/methodologies/{methodology_id}/order"): "user",
        ("PUT", "/api/methodologies/{methodology_id}/order"): "admin",
        ("GET", "/api/methodologies/{methodology_id}/updates"): "admin",
        ("POST", "/api/methodologies/{methodology_id}/updates"): "admin",
        ("GET", "/api/pentests"): "user",
        ("POST", "/api/pentests"): "admin",
        ("POST", "/api/pentests/import"): "admin",
        ("GET", "/api/pentests/{pentest_id}"): "user",
        ("PATCH", "/api/pentests/{pentest_id}"): "admin",
        ("DELETE", "/api/pentests/{pentest_id}"): "admin",
        ("POST", "/api/pentests/{pentest_id}/archive"): "admin",
        ("POST", "/api/pentests/{pentest_id}/unarchive"): "admin",
        ("POST", "/api/pentests/{pentest_id}/restore"): "admin",
        ("DELETE", "/api/pentests/{pentest_id}/permanent"): "admin",
        ("POST", "/api/pentests/{pentest_id}/clone"): "admin",
        ("GET", "/api/pentests/attestation-text"): "user",
        ("GET", "/api/terms"): "user",
        ("POST", "/api/terms/accept"): "user",
        ("GET", "/api/tools/policy"): "user",
        ("PUT", "/api/tools/policy/grants"): "admin",
        ("DELETE", "/api/tools/policy/grants/{grant_id}"): "admin",
        ("PUT", "/api/tools/policy/kill-switch"): "admin",
        ("GET", "/api/dashboard"): "user",
        ("POST", "/api/chat"): "user",
        ("GET", "/api/usage"): "user",
        ("GET", "/api/events/missions/{mission_id}"): "user",
        ("GET", "/api/usage/export"): "admin",
        ("GET", "/api/cve/status"): "user",
        ("POST", "/api/cve/refresh"): "admin",
        ("PUT", "/api/cve/settings"): "admin",
        ("POST", "/api/cve/match"): "user",
        ("GET", "/api/cve/{cve_id}"): "user",
        ("GET", "/api/pentests/{pentest_id}/findings/{finding_id}/cves"): "user",
        ("PUT", "/api/pentests/{pentest_id}/findings/{finding_id}/cves"): "admin",
        ("GET", "/api/tools/settings"): "user",
        ("GET", "/api/tools/settings/images"): "user",
        ("POST", "/api/tools/settings/{tool_id}/image"): "admin",
        ("PUT", "/api/tools/settings/default"): "admin",
        ("PUT", "/api/tools/settings/{tool_id}"): "admin",
        ("DELETE", "/api/tools/settings/{tool_id}"): "admin",
        ("POST", "/api/tools/settings/{tool_id}/test"): "admin",
        ("GET", "/api/tools"): "user",
        ("GET", "/api/tools/planned"): "user",
        ("GET", "/api/tools/{tool_id}"): "user",
        ("POST", "/api/tools/{tool_id}/preview"): "admin",
        ("GET", "/api/tools/custom/parsers"): "admin",
        ("POST", "/api/tools/custom/image"): "admin",
        ("POST", "/api/tools/custom"): "admin",
        ("PUT", "/api/tools/custom/{tool_id}"): "admin",
        ("DELETE", "/api/tools/custom/{tool_id}"): "admin",
        ("POST", "/api/pentests/{pentest_id}/attest"): "admin",
        ("DELETE", "/api/pentests/{pentest_id}/attest"): "admin",
        ("POST", "/api/pentests/{pentest_id}/status"): "admin",
        ("PUT", "/api/pentests/{pentest_id}/letter"): "admin",
        ("GET", "/api/pentests/{pentest_id}/letter"): "user",
        ("DELETE", "/api/pentests/{pentest_id}/letter"): "admin",
        ("PUT", "/api/pentests/{pentest_id}/source"): "admin",
        ("GET", "/api/pentests/{pentest_id}/source"): "user",
        ("DELETE", "/api/pentests/{pentest_id}/source"): "admin",
        ("PUT", "/api/pentests/{pentest_id}/source/ai-consent"): "admin",
        ("GET", "/api/pentests/{pentest_id}/source/excerpt"): "user",
        ("GET", "/api/pentests/{pentest_id}/checklist"): "user",
        ("POST", "/api/pentests/{pentest_id}/checklist/custom"): "admin",
        ("PUT", "/api/pentests/{pentest_id}/checklist/{test_id}"): "admin",
        ("DELETE", "/api/pentests/{pentest_id}/checklist/{test_id}"): "admin",
        ("POST", "/api/pentests/{pentest_id}/missions"): "admin",
        ("POST", "/api/pentests/{pentest_id}/missions/preview"): "admin",
        ("GET", "/api/agents/studio/agent"): "user",
        ("GET", "/api/agents/studio/config/{level}/{key}"): "user",
        ("POST", "/api/agents/studio/config/{level}/{key}/preview"): "admin",
        ("PUT", "/api/agents/studio/config/{level}/{key}"): "admin",
        ("POST", "/api/agents/studio/config/{level}/{key}/rollback"): "admin",
        ("GET", "/api/agents/studio/config/{level}/{key}/compare"): "user",
        ("POST", "/api/agents/studio/dry-run"): "user",
        ("GET", "/api/agents/overview"): "user",
        ("GET", "/api/agents/settings"): "user",
        ("PUT", "/api/agents/settings/budget"): "admin",
        ("PUT", "/api/agents/settings/techniques"): "admin",
        ("GET", "/api/agents/evaluation-targets"): "user",
        ("POST", "/api/agents/evaluations"): "admin",
        ("GET", "/api/agents/prompts/{agent}/{version}"): "user",
        ("POST", "/api/agents/prompts/{agent}"): "admin",
        ("POST", "/api/agents/prompts/{agent}/activate"): "admin",
        ("GET", "/api/pentests/{pentest_id}/missions"): "user",
        ("GET", "/api/pentests/{pentest_id}/missions/{mission_id}"): "user",
        ("GET", "/api/pentests/{pentest_id}/missions/{mission_id}/steps"): "user",
        ("GET", "/api/pentests/{pentest_id}/missions/{mission_id}/events"): "user",
        ("POST", "/api/pentests/{pentest_id}/missions/{mission_id}/pause"): "admin",
        ("POST", "/api/pentests/{pentest_id}/missions/{mission_id}/resume"): "admin",
        ("POST", "/api/pentests/{pentest_id}/missions/{mission_id}/review/approve"): "admin",
        ("POST", "/api/pentests/{pentest_id}/missions/{mission_id}/cancel"): "admin",
        (
            "POST",
            "/api/pentests/{pentest_id}/missions/{mission_id}/steps/{step_id}/approve",
        ): "admin",
        ("POST", "/api/pentests/{pentest_id}/missions/{mission_id}/steps/{step_id}/deny"): "admin",
        ("GET", "/api/cvss/score"): "user",
        ("GET", "/api/findings/reference"): "user",
        ("GET", "/api/pentests/{pentest_id}/findings"): "user",
        ("POST", "/api/pentests/{pentest_id}/findings"): "admin",
        ("GET", "/api/pentests/{pentest_id}/findings/export"): "user",
        ("POST", "/api/pentests/{pentest_id}/findings/import"): "admin",
        ("POST", "/api/pentests/{pentest_id}/findings/bulk"): "admin",
        ("GET", "/api/pentests/{pentest_id}/findings/{finding_id}"): "user",
        ("PATCH", "/api/pentests/{pentest_id}/findings/{finding_id}"): "admin",
        ("DELETE", "/api/pentests/{pentest_id}/findings/{finding_id}"): "admin",
        ("POST", "/api/pentests/{pentest_id}/findings/{finding_id}/restore"): "admin",
        ("POST", "/api/pentests/{pentest_id}/findings/{finding_id}/status"): "admin",
        ("POST", "/api/pentests/{pentest_id}/findings/{finding_id}/verification"): "admin",
        ("POST", "/api/pentests/{pentest_id}/findings/{finding_id}/retest"): "admin",
        ("POST", "/api/pentests/{pentest_id}/findings/{finding_id}/comments"): "admin",
        ("POST", "/api/pentests/{pentest_id}/findings/{finding_id}/merge"): "admin",
        ("POST", "/api/pentests/{pentest_id}/findings/{finding_id}/evidence"): "admin",
        (
            "PATCH",
            "/api/pentests/{pentest_id}/findings/{finding_id}/evidence/{evidence_id}",
        ): "admin",
        (
            "DELETE",
            "/api/pentests/{pentest_id}/findings/{finding_id}/evidence/{evidence_id}",
        ): "admin",
        (
            "POST",
            "/api/pentests/{pentest_id}/findings/{finding_id}/evidence/{evidence_id}/reveal",
        ): "admin",
        (
            "GET",
            "/api/pentests/{pentest_id}/findings/{finding_id}/evidence/{evidence_id}/image",
        ): "user",
        ("POST", "/api/pentests/{pentest_id}/results/{result_id}/promote"): "admin",
        ("GET", "/api/pentests/{pentest_id}/results"): "user",
        ("POST", "/api/pentests/{pentest_id}/results"): "admin",
        ("POST", "/api/pentests/{pentest_id}/results/import"): "admin",
        ("POST", "/api/pentests/{pentest_id}/results/bulk"): "admin",
        ("GET", "/api/pentests/{pentest_id}/results/{result_id}"): "user",
        ("GET", "/api/pentests/{pentest_id}/results/{result_id}/raw"): "user",
        ("PATCH", "/api/pentests/{pentest_id}/results/{result_id}"): "admin",
        ("DELETE", "/api/pentests/{pentest_id}/results/{result_id}"): "admin",
        ("POST", "/api/pentests/{pentest_id}/results/{result_id}/restore"): "admin",
        (
            "POST",
            "/api/pentests/{pentest_id}/results/{result_id}/credentials/{index}/reveal",
        ): "admin",
        ("GET", "/api/pentests/{pentest_id}/export"): "user",
        ("POST", "/api/pentests/{pentest_id}/reports"): "admin",
        ("GET", "/api/pentests/{pentest_id}/reports"): "user",
        ("GET", "/api/reports/{report_id}"): "user",
        ("PATCH", "/api/reports/{report_id}"): "admin",
        ("DELETE", "/api/reports/{report_id}"): "admin",
        ("POST", "/api/reports/{report_id}/versions"): "admin",
        ("GET", "/api/reports/{report_id}/versions/{number}"): "user",
        ("GET", "/api/reports/{report_id}/versions/{number}/export"): "user",
        ("POST", "/api/pentests/{pentest_id}/accounts"): "admin",
        ("PATCH", "/api/pentests/{pentest_id}/accounts/{account_id}"): "admin",
        ("DELETE", "/api/pentests/{pentest_id}/accounts/{account_id}"): "admin",
        ("GET", "/api/users"): "admin",
        ("POST", "/api/users"): "admin",
        ("PATCH", "/api/users/{user_id}"): "admin",
        ("POST", "/api/users/{user_id}/password"): "admin",
        ("POST", "/api/users/{user_id}/sign-out"): "admin",
        ("DELETE", "/api/users/{user_id}"): "admin",
        ("GET", "/api/audit"): "admin",
        ("GET", "/api/audit/{event_id}"): "admin",
    }


def test_every_route_that_changes_something_needs_an_administrator_or_is_about_yourself(
    api: TestClient,
) -> None:
    """Viewers are read-only: a write that a viewer can make must be on this short list."""
    about_yourself = {
        "/api/auth/logout",
        "/api/auth/password",
        "/api/auth/sessions/{session_id}",
        "/api/auth/login",
        "/api/auth/setup",
        "/api/setup/check",
        "/api/setup/tls/verify",
        "/api/setup/tls/status",
        "/api/auth/passkeys/register/options",
        "/api/auth/passkeys/register",
        "/api/auth/passkeys/{passkey_id}",
        "/api/auth/passkeys/login/options",
        "/api/auth/passkeys/login",
        "/api/terms/accept",
        "/api/chat",  # a question; what it proposes is done through routes with their own policy
        "/api/cve/match",  # a lookup by product and version (a body, so a POST); it changes nothing
        "/api/agents/studio/dry-run",  # builds a test agent's first request; changes nothing
    }
    for route in routes():
        if (route.methods or set()) & {"POST", "PUT", "PATCH", "DELETE"}:
            names = {
                dependency.call.name
                for dependency in route.dependant.dependencies
                if isinstance(dependency.call, Policy)
            }
            assert names == {"admin"} or route.path in about_yourself, route.path


def test_api_responses_are_not_cached(api: TestClient) -> None:
    assert api.get("/api/health").headers["cache-control"] == "no-store"
    assert SAME_SITE  # the client sends the headers a browser would


def test_a_visitor_after_setup_is_just_told_nobody_is_signed_in(api: TestClient) -> None:
    set_up(api)
    visitor = TestClient(app_of(api), base_url="https://testserver", headers=SAME_SITE)
    assert visitor.get("/api/auth/status").json() == {"setup_required": False, "user": None}


def test_an_account_can_be_switched_off_and_on_again(api: TestClient, database_url: str) -> None:
    set_up(api)
    ann = add_account(api, "ann")
    browser = another_browser(api, "ann")
    # Switched off in the database, as if the session had not been revoked.
    with psycopg.connect(connection_string(database_url), autocommit=True) as connection:
        connection.execute("UPDATE app_user SET is_active = false WHERE username = 'ann'")
    assert browser.get("/api/auth/me").status_code == 401
    assert api.patch(f"/api/users/{ann}", json={"is_active": True}).json()["is_active"] is True
    assert another_browser(api, "ann").get("/api/auth/me").status_code == 200


def test_accounts_can_have_an_email_address_that_is_kept_in_lower_case(api: TestClient) -> None:
    set_up(api)
    made = api.post(
        "/api/users",
        json={"username": "ann", "password": GOOD_PASSWORD, "email": " Ann@Example.COM "},
    )
    assert made.status_code == 201, made.text
    assert made.json()["email"] == "ann@example.com"
    ann = made.json()["id"]

    changed = api.patch(f"/api/users/{ann}", json={"email": "ann@work.example.org"})
    assert changed.json()["email"] == "ann@work.example.org"
    cleared = api.patch(f"/api/users/{ann}", json={"email": ""})
    assert cleared.json()["email"] is None
    untouched = api.patch(f"/api/users/{ann}", json={"display_name": "Ann"})
    assert untouched.json()["email"] is None


@pytest.mark.parametrize(
    "email",
    [
        "ann",
        "ann@",
        "@example.com",
        "ann@example",
        "ann@@example.com",
        "a nn@example.com",
        "ann@.com",
    ],
)
def test_an_email_address_that_cannot_be_one_is_refused(api: TestClient, email: str) -> None:
    set_up(api)
    made = api.post(
        "/api/users", json={"username": "ann", "password": GOOD_PASSWORD, "email": email}
    )
    assert made.status_code == 422
