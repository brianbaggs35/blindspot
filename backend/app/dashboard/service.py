"""Working out the dashboard. Each part is one or two queries over rows that are indexed; a person
sees only what they are allowed to read, which is every pentest (see docs/how-to/accounts.md)."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.store import spent_of
from app.ai.ledger import month_start
from app.dashboard.schemas import (
    Approval,
    Approvals,
    Coverage,
    CoverageCategory,
    Dashboard,
    MissionCard,
    Missions,
    PentestCounts,
    Posture,
    Problem,
    Problems,
    RecentFinding,
    Spend,
    SpendProvider,
)
from app.db.models import (
    AiModel,
    AiProvider,
    CheckStatus,
    Finding,
    Mission,
    MissionStep,
    MissionTask,
    Pentest,
    PentestCheck,
    PentestStatus,
    UsageLedger,
)
from app.pentests.checklist import build, snapshot
from app.tools.registry import load_registry
from app.tools.settings import Probe, Status, resolve, run_mode, settings_by_tool

SEVERITIES = ("critical", "high", "medium", "low", "info")
OPEN_STATUSES = ("new", "confirmed", "retest_needed")
LIVE_MISSIONS = ("pending", "running", "paused", "cancelling")
COVERED = (CheckStatus.PASSED.value, CheckStatus.FINDING.value)
MAX_COVERAGE_PENTESTS = 25
MAX_LISTED = 8
MAX_PROBLEMS = 12
BUDGET_WARNING = Decimal("0.8")
PROVIDERS_HREF = "/ai-providers"


def _money(value: object) -> Decimal:
    return Decimal(str(value or 0))


_ALIVE = (Pentest.deleted_at.is_(None), Pentest.archived_at.is_(None))


async def counts(session: AsyncSession) -> PentestCounts:
    rows = await session.execute(
        select(Pentest.status, func.count()).where(*_ALIVE).group_by(Pentest.status)
    )
    by_status = {str(status): int(total) for status, total in rows.all()}
    total = sum(by_status.values())
    draft = by_status.get(PentestStatus.DRAFT.value, 0)
    return PentestCounts(total=total, draft=draft, active=total - draft)


async def posture(session: AsyncSession) -> tuple[Posture, list[RecentFinding]]:
    alive = (
        Finding.deleted_at.is_(None),
        Pentest.deleted_at.is_(None),
        Pentest.archived_at.is_(None),
    )
    rows = await session.execute(
        select(Finding.severity, func.count())
        .join(Pentest, Pentest.id == Finding.pentest_id)
        .where(*alive, Finding.status.in_(OPEN_STATUSES))
        .group_by(Finding.severity)
    )
    found = {str(severity): int(total) for severity, total in rows.all()}
    by_severity = {level: found.get(level, 0) for level in SEVERITIES}
    fixed = await session.scalar(
        select(func.count())
        .select_from(Finding)
        .join(Pentest, Pentest.id == Finding.pentest_id)
        .where(*alive, Finding.status == "fixed")
    )
    recent = await session.execute(
        select(Finding, Pentest.name)
        .join(Pentest, Pentest.id == Finding.pentest_id)
        .where(*alive)
        .order_by(Finding.created_at.desc(), Finding.number.desc())
        .limit(MAX_LISTED)
    )
    return (
        Posture(open_total=sum(by_severity.values()), by_severity=by_severity, fixed=fixed or 0),
        [
            RecentFinding(
                id=one.id,
                pentest_id=one.pentest_id,
                pentest_name=name,
                number=one.number,
                title=one.title,
                severity=one.severity,
                status=one.status,
                created_at=one.created_at,
            )
            for one, name in recent.all()
        ],
    )


async def coverage(session: AsyncSession) -> Coverage:
    """Tests covered over tests in the methodology, per category, across the pentests that are
    past the draft (the newest ones, up to a limit)."""
    pentests = (
        await session.scalars(
            select(Pentest)
            .where(*_ALIVE, Pentest.status != PentestStatus.DRAFT.value)
            .order_by(Pentest.updated_at.desc())
            .limit(MAX_COVERAGE_PENTESTS)
        )
    ).all()
    totals: dict[str, CoverageCategory] = {}
    for pentest in pentests:
        spec = await snapshot(session, pentest)
        checks = {
            one.test_id: one
            for one in await session.scalars(
                select(PentestCheck).where(PentestCheck.pentest_id == pentest.id)
            )
        }
        for category in build(spec, list(pentest.features), checks):
            entry = totals.setdefault(
                category.id,
                CoverageCategory(id=category.id, name=category.name, covered=0, total=0),
            )
            # A test the target cannot be given (it lacks a feature the test needs) is not counted.
            tests = [one for one in category.tests if one.status is not CheckStatus.NOT_APPLICABLE]
            entry.total += len(tests)
            entry.covered += sum(1 for test in tests if test.status.value in COVERED)
    categories = list(totals.values())
    return Coverage(
        pentests=len(pentests),
        covered=sum(one.covered for one in categories),
        total=sum(one.total for one in categories),
        categories=categories,
    )


def _card(mission: Mission, name: str) -> MissionCard:
    spent = spent_of(mission.spent).cost_usd
    return MissionCard(
        id=mission.id,
        pentest_id=mission.pentest_id,
        pentest_name=name,
        status=mission.status,
        started_at=mission.started_at,
        finished_at=mission.finished_at,
        updated_at=mission.updated_at,
        spent_usd=Decimal(str(spent)),
        stop_reason=mission.stop_reason,
    )


async def missions(session: AsyncSession) -> Missions:
    base = select(Mission, Pentest.name).join(Pentest, Pentest.id == Mission.pentest_id)
    live = await session.execute(
        base.where(Pentest.deleted_at.is_(None), Mission.status.in_(LIVE_MISSIONS)).order_by(
            Mission.created_at.desc()
        )
    )
    recent = await session.execute(
        base.where(Pentest.deleted_at.is_(None), Mission.status.not_in(LIVE_MISSIONS))
        .order_by(Mission.updated_at.desc())
        .limit(MAX_LISTED)
    )
    return Missions(
        running=[_card(one, name) for one, name in live.all()],
        recent=[_card(one, name) for one, name in recent.all()],
    )


async def approvals(session: AsyncSession) -> Approvals:
    waiting = (
        MissionStep.status == "awaiting_approval",
        Pentest.deleted_at.is_(None),
        Mission.status.in_(LIVE_MISSIONS),
    )
    total = await session.scalar(
        select(func.count())
        .select_from(MissionStep)
        .join(Mission, Mission.id == MissionStep.mission_id)
        .join(Pentest, Pentest.id == Mission.pentest_id)
        .where(*waiting)
    )
    rows = await session.execute(
        select(MissionStep, Mission.pentest_id, Pentest.name, MissionTask.name)
        .join(Mission, Mission.id == MissionStep.mission_id)
        .join(Pentest, Pentest.id == Mission.pentest_id)
        .join(MissionTask, MissionTask.id == MissionStep.task_id)
        .where(*waiting)
        .order_by(MissionStep.updated_at)
        .limit(MAX_LISTED)
    )
    return Approvals(
        total=total or 0,
        items=[
            Approval(
                mission_id=step.mission_id,
                step_id=step.id,
                pentest_id=pentest_id,
                pentest_name=pentest_name,
                tool=step.tool,
                task=task_name,
                waiting_since=step.updated_at,
            )
            for step, pentest_id, pentest_name, task_name in rows.all()
        ],
    )


async def spend(session: AsyncSession, now: datetime) -> tuple[Spend, list[AiProvider]]:
    began = month_start(now)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    totals = (
        await session.execute(
            select(
                func.coalesce(func.sum(UsageLedger.cost_usd), 0),
                func.coalesce(
                    func.sum(
                        case((UsageLedger.created_at >= today, UsageLedger.cost_usd), else_=0)
                    ),
                    0,
                ),
                func.coalesce(
                    func.sum(
                        UsageLedger.input_tokens
                        + UsageLedger.output_tokens
                        + UsageLedger.thinking_tokens
                    ),
                    0,
                ),
                func.count(),
                func.count().filter(UsageLedger.cost_usd.is_(None)),
            ).where(UsageLedger.created_at >= began)
        )
    ).one()
    providers = list((await session.scalars(select(AiProvider).order_by(AiProvider.name))).all())
    by_provider = {
        key: (_money(cost), calls)
        for key, cost, calls in (
            await session.execute(
                select(
                    UsageLedger.provider_id,
                    func.coalesce(func.sum(UsageLedger.cost_usd), 0),
                    func.count(),
                )
                .where(UsageLedger.created_at >= began)
                .group_by(UsageLedger.provider_id)
            )
        ).all()
    }
    rows = [
        SpendProvider(
            id=one.id,
            name=one.name,
            cost_usd=by_provider.get(one.id, (Decimal(0), 0))[0],
            budget_usd=one.monthly_budget_usd,
            hard_stop=one.hard_stop,
            calls=by_provider.get(one.id, (Decimal(0), 0))[1],
        )
        for one in providers
    ]
    removed = by_provider.get(None)
    if removed is not None:
        rows.append(
            SpendProvider(
                id=None,
                name="Removed providers",
                cost_usd=removed[0],
                budget_usd=None,
                hard_stop=False,
                calls=removed[1],
            )
        )
    return (
        Spend(
            month_start=began,
            month_cost_usd=_money(totals[0]),
            today_cost_usd=_money(totals[1]),
            month_tokens=int(totals[2]),
            month_calls=int(totals[3]),
            unpriced_calls=int(totals[4]),
            providers=rows,
        ),
        providers,
    )


def _provider_problems(spent: Spend, providers: list[AiProvider]) -> list[Problem]:
    found: list[Problem] = []
    cost = {one.id: one.cost_usd for one in spent.providers}
    for provider in providers:
        if not provider.enabled or provider.monthly_budget_usd is None:
            continue
        used = cost.get(provider.id, Decimal(0))
        if used >= provider.monthly_budget_usd:
            stop = " and calls to it are stopped" if provider.hard_stop else ""
            found.append(
                Problem(
                    kind="provider",
                    title=f"{provider.name} is over its monthly budget",
                    detail=f"${used:.2f} of ${provider.monthly_budget_usd:.2f} spent{stop}.",
                    href=PROVIDERS_HREF,
                )
            )
        elif used >= provider.monthly_budget_usd * BUDGET_WARNING:
            found.append(
                Problem(
                    kind="provider",
                    title=f"{provider.name} is close to its monthly budget",
                    detail=f"${used:.2f} of ${provider.monthly_budget_usd:.2f} spent.",
                    href=PROVIDERS_HREF,
                )
            )
    return found


async def problems(
    session: AsyncSession,
    probe: Probe,
    spent: Spend,
    providers: list[AiProvider],
    pentests: PentestCounts,
) -> Problems:
    found = _provider_problems(spent, providers)
    enabled = [one for one in providers if one.enabled]
    usable = await session.scalar(
        select(func.count())
        .select_from(AiModel)
        .join(AiProvider, AiProvider.id == AiModel.provider_id)
        .where(AiModel.enabled.is_(True), AiProvider.enabled.is_(True))
    )
    if not usable and pentests.total > 0:
        found.append(
            Problem(
                kind="provider",
                title="No AI model is switched on",
                detail="Agents need a provider with at least one enabled model.",
                href=PROVIDERS_HREF,
            )
        )
    default = await run_mode(session)
    rows = await settings_by_tool(session)
    tools = (await load_registry(session)).all()
    ready = 0
    broken: list[Problem] = []
    for tool in tools:
        setting = rows.get(tool.manifest.id)
        found_resolution = resolve(tool.manifest, setting, default, probe)
        if found_resolution.status is Status.READY:
            ready += 1
        elif found_resolution.status is not Status.DISABLED:
            broken.append(
                Problem(
                    kind="tool",
                    title=f"{tool.manifest.name} cannot run",
                    detail=found_resolution.problem,
                    href="/tools",
                )
            )
    items = [*found, *broken][:MAX_PROBLEMS]
    return Problems(
        total=len(found) + len(broken),
        items=items,
        tools_ready=ready,
        tools_total=len(tools),
        providers_enabled=len(enabled),
    )


async def build_dashboard(session: AsyncSession, probe: Probe, now: datetime) -> Dashboard:
    pentests = await counts(session)
    summary, recent = await posture(session)
    money, providers = await spend(session, now)
    return Dashboard(
        generated_at=now,
        pentests=pentests,
        posture=summary,
        recent_findings=recent,
        coverage=await coverage(session),
        missions=await missions(session),
        approvals=await approvals(session),
        spend=money,
        problems=await problems(session, probe, money, providers, pentests),
    )
