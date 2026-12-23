"""Every router the app serves. The tests walk this list to check each route has a policy, so a
router that is added to the app must be added here (it is the only place the app reads from)."""

from fastapi import APIRouter

from app.agents.live_routes import router as live_router
from app.agents.routes import router as missions_router
from app.agents.settings_routes import router as agents_router
from app.ai.connect import router as connect_router
from app.ai.routes import router as ai_router
from app.auth.audit_routes import router as audit_router
from app.auth.passkey_routes import router as passkey_router
from app.auth.routes import router as auth_router
from app.auth.users import router as users_router
from app.chat.routes import router as chat_router
from app.cve.routes import router as cve_router
from app.dashboard.routes import router as dashboard_router
from app.findings.routes import router as findings_router
from app.health import router as health_router
from app.methodology.routes import router as methodology_router
from app.pentests.checklist import router as checklist_router
from app.pentests.gate import router as gate_router
from app.pentests.routes import router as pentests_router
from app.reports.routes import router as reports_router
from app.results.routes import router as results_router
from app.setup.routes import router as certificates_router
from app.setup.routes import setup_router
from app.source.routes import router as source_router
from app.status.routes import router as status_router
from app.studio.routes import router as studio_router
from app.terms.routes import router as terms_router
from app.tools.policy_routes import router as tool_policy_router
from app.tools.routes import router as tools_router
from app.tools.settings_routes import router as tool_settings_router
from app.usage.routes import router as usage_router

ROUTERS: list[APIRouter] = [
    health_router,
    dashboard_router,
    status_router,
    chat_router,
    live_router,
    usage_router,
    auth_router,
    passkey_router,
    users_router,
    audit_router,
    ai_router,
    connect_router,
    methodology_router,
    gate_router,
    checklist_router,
    pentests_router,
    source_router,
    results_router,
    findings_router,
    reports_router,
    cve_router,
    missions_router,
    studio_router,
    agents_router,
    terms_router,
    setup_router,
    certificates_router,
    tool_policy_router,
    tool_settings_router,
    tools_router,
]
