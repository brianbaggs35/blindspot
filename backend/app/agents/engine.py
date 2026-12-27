"""The mission engine: deterministic orchestration over rows in the database.

What it guarantees, and where:

* Every tool request goes through `authorize` (the scope guard and the permission policy) and the
  tool's own manifest checks, in `_check`, whatever the model said.
* A step is written before it runs and runs once. A finished step is read back, never repeated; a
  step that was running when the server stopped is marked interrupted (`recover`).
* Step, token, cost and time caps, the kill switch, pause and cancel are read from the database
  before every step (`_gate`).
* When the mission asks for reviews, the next category does not start until a person has approved
  the one that just ran (`_close_category`, and `_run` for every way back in).
* A test is only offered the tools that can run here; with none, it is blocked without a model call.
* A finding is replayed by a verifier before it counts as confirmed, and a model can raise a
  test's verdict but never lower one the evidence set (`_conclude`).
"""

import asyncio
import json
import time
import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import cast

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from app.agents.budget import Budget, Spent, mission_exhausted, task_exhausted
from app.agents.context import make_context
from app.agents.plan import SETTLED, PlannedCategory, plan_mission
from app.agents.ports import (
    READ_TOOL,
    Brain,
    Context,
    Execution,
    Executor,
    FactIn,
    FindingIn,
    Finish,
    HistoryItem,
    ReadRequest,
    Spend,
    ToolRequest,
)
from app.agents.settings import current_techniques
from app.agents.store import (
    account_of,
    add_facts,
    charge,
    emit,
    facts_for,
    history_of,
    required,
    spent_of,
)
from app.ai.netguard import Resolver, system_resolver
from app.ai.roles import AgentRole
from app.db.base import utc_now
from app.db.models import (
    CheckStatus,
    Mission,
    MissionStep,
    MissionTask,
    Pentest,
    PentestCheck,
    PentestResult,
)
from app.errors import AppError
from app.findings.agent import record as record_findings
from app.findings.schemas import Verification
from app.methodology.order import in_order, load_order
from app.methodology.spec import RISK_ORDER, RiskClass, Test
from app.pentests.checklist import effective_snapshot, rows_of
from app.pentests.scope import CompiledScope
from app.results.service import Run, record_result, summary_of
from app.source.ai import code_notes, consent_given
from app.source.store import root_of as source_root_of
from app.studio.effective import Resolved, keys_for, layers_of, resolve
from app.tools.argv import Call, build_call
from app.tools.authorize import Verdict, authorize, compile_stored_scope, source_problem
from app.tools.control import kill_switch_on
from app.tools.params import ToolInputError
from app.tools.parsers.schema import Severity
from app.tools.planned import PLANNED, label
from app.tools.policy import ApprovalMode
from app.tools.registry import Registry, Tool, load_registry

log = structlog.get_logger()

ROLE = AgentRole.TEST_AGENT.value
SEVERITIES = (Severity.INFO, Severity.LOW, Severity.MEDIUM, Severity.HIGH, Severity.CRITICAL)
MAX_OUTCOME_FINDINGS = 50
WAITING = "Waiting for a person to approve a step."
REVIEW_WAITING = "waiting"
REVIEW_APPROVED = "approved"
NOT_BUILT = "Blindspot does not have this tool yet."
ASKS_EVERY_STEP = "This agent is set in Agent Studio to ask a person before every step."
# What a run is held to if the scope could not be read: nothing at all. `authorize` refuses such a
# call first, so this only says that the fallback is closed rather than open.
NOTHING_IN_SCOPE = CompiledScope.compile(())

Clock = Callable[[], float]
Now = Callable[[], datetime]


async def plan_for(
    session: AsyncSession,
    pentest: Pentest,
    *,
    max_risk: RiskClass | None = None,
    only: frozenset[str] | None = None,
) -> tuple[list[PlannedCategory], RiskClass]:
    """What a mission would run, and the most intrusive thing it may do: the lower of the pentest's
    limit and the one asked for."""
    limit = RiskClass(pentest.rules["max_risk"])
    if max_risk is not None and RISK_ORDER.index(max_risk) < RISK_ORDER.index(limit):
        limit = max_risk
    order = await load_order(session, pentest.methodology_id)
    spec = in_order(await effective_snapshot(session, pentest), order)
    checks = await rows_of(session, pentest.id)
    return plan_mission(spec, checks, list(pentest.features), limit, only), limit


class Gate(Enum):
    GO = "go"
    PAUSE = "pause"  # a person paused it, or it waits for one
    CANCEL = "cancel"
    STOP = "stop"  # a cap or the kill switch
    REVIEW = "review"  # a category is done and a person looks at it before the next starts


@dataclass(frozen=True)
class Gated:
    gate: Gate
    reason: str = ""


@dataclass(frozen=True)
class Assignment:
    """What one test agent's loop carries from turn to turn."""

    mission_id: uuid.UUID
    task_id: uuid.UUID
    test: Test
    budget: Budget
    config: Resolved
    registry: Registry
    base_seconds: float
    started: float
    # The tools of the test that cannot run here, and why.
    unavailable: Mapping[str, str]


@dataclass(frozen=True)
class Checked:
    """What the engine decided about a request before anything runs."""

    tool: Tool | None
    call: Call | None
    verdict: Verdict | None
    refusal: str | None


@dataclass(frozen=True)
class Claimed:
    """One step that has been checked and marked running, with everything it is run with."""

    step_id: uuid.UUID
    seq: int
    tool: Tool
    call: Call
    scope: CompiledScope


class MissionEngine:
    """Runs missions. `brain` decides what each test agent does next; `executor` runs the tools the
    engine allows."""

    def __init__(  # the engine's collaborators, each swapped in tests
        self,
        sessions: async_sessionmaker[AsyncSession],
        brain: Brain,
        executor: Executor,
        *,
        resolver: Resolver = system_resolver,
        now: Now = utc_now,
        clock: Clock = time.monotonic,
        registry: Callable[[AsyncSession], Awaitable[Registry]] = load_registry,
    ) -> None:
        self.sessions = sessions
        self.brain = brain
        self.executor = executor
        self.resolver = resolver
        self.now = now
        self.clock = clock
        self.registry = registry
        self._segments: dict[uuid.UUID, tuple[float, float]] = {}

    # ------------------------------------------------------------------ making a mission

    async def create(  # noqa: PLR0913  # what the person chose to start the mission with
        self,
        session: AsyncSession,
        pentest: Pentest,
        budget: Budget,
        created_by: uuid.UUID | None,
        *,
        prompts: dict[str, int] | None = None,
        max_risk: RiskClass | None = None,
        only: frozenset[str] | None = None,
        review: bool = False,
    ) -> Mission:
        """Plan a mission for the pentest and store it, ready to run."""
        plan, limit = await plan_for(session, pentest, max_risk=max_risk, only=only)
        runs = sum(1 for one in plan for p in one.tests if p.skip is None)
        skipped = sum(1 for one in plan for p in one.tests if p.skip is not None)
        mission = Mission(
            pentest_id=pentest.id,
            status="running",
            budget=budget.model_dump(),
            plan={
                "phases": [
                    {"category": one.id, "phase": one.phase, "tests": len(one.tests)}
                    for one in plan
                ],
                "runs": runs,
                "skipped": skipped,
                "max_risk": limit.value,
                "review": review,
            },
            prompts=prompts or {},
            started_at=self.now(),
            created_by=created_by,
        )
        session.add(mission)
        await session.flush()
        commander = MissionTask(
            mission_id=mission.id,
            kind="commander",
            ref="commander",
            name="Mission Commander",
            status="done",
            summary=(
                f"Planned {runs} tests in {len(plan)} categories; {skipped} will not run. "
                "The categories and their tests run one after the other in the checklist's order, "
                "so each test starts from what the ones before it found."
                + (" A person reviews each category before the next one starts." if review else "")
            ),
        )
        session.add(commander)
        await session.flush()
        for index, category in enumerate(plan):
            row = MissionTask(
                mission_id=mission.id,
                parent_id=commander.id,
                kind="category",
                ref=category.id,
                name=category.name,
                phase=category.phase,
                position=index,
            )
            session.add(row)
            await session.flush()
            for number, planned in enumerate(category.tests):
                session.add(
                    MissionTask(
                        mission_id=mission.id,
                        parent_id=row.id,
                        kind="test",
                        ref=planned.test.id,
                        name=planned.test.name,
                        phase=category.phase,
                        position=number,
                        status="skipped" if planned.skip else "pending",
                        summary=planned.skip or "",
                    )
                )
        emit(session, mission.id, "mission_started", runs=runs, skipped=skipped)
        return mission

    # ------------------------------------------------------------------ control

    def pause(self, session: AsyncSession, mission: Mission, reason: str = "") -> None:
        if mission.status == "running":
            mission.status = "paused"
            mission.stop_reason = reason
            emit(session, mission.id, "mission_paused", reason=reason)

    def resume(self, session: AsyncSession, mission: Mission) -> None:
        if mission.status in ("paused", "stopped"):
            mission.status = "running"
            mission.stop_reason = ""
            emit(session, mission.id, "mission_resumed")

    def cancel(self, session: AsyncSession, mission: Mission) -> None:
        if mission.status in ("running", "paused", "stopped", "pending"):
            mission.status = "cancelling"
            emit(session, mission.id, "mission_cancelling")

    async def recover(self) -> list[uuid.UUID]:
        """After a restart: a step that was running is marked interrupted (it is never run again by
        the engine; the agent may ask for it again, visibly), tasks that were running go back to
        pending, and the ids of the missions that should carry on are returned."""
        async with self.sessions.begin() as session:
            await session.execute(
                update(MissionStep)
                .where(MissionStep.status == "running")
                .values(status="interrupted", note="The server restarted while this step ran.")
            )
            await session.execute(
                update(MissionTask).where(MissionTask.status == "running").values(status="pending")
            )
            running = (
                await session.scalars(select(Mission.id).where(Mission.status == "running"))
            ).all()
            for mission_id in running:
                emit(session, mission_id, "mission_recovered")
            return list(running)

    # ------------------------------------------------------------------ running

    async def run(self, mission_id: uuid.UUID) -> None:
        """Work through the mission until it is done, paused, cancelled or stopped."""
        try:
            await self._run(mission_id)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("mission_failed", mission=str(mission_id))
            async with self.sessions.begin() as session:
                mission = await session.get(Mission, mission_id)
                if mission is not None and mission.status == "running":
                    mission.status = "failed"
                    mission.stop_reason = "The engine hit an error. The log has the details."
                    mission.finished_at = self.now()
                    emit(session, mission_id, "mission_failed")

    async def _run(self, mission_id: uuid.UUID) -> None:
        async with self.sessions.begin() as session:
            mission = await session.get(Mission, mission_id)
            if mission is not None and mission.status == "cancelling":
                await self.finish_cancel(session, mission)
            if mission is None or mission.status != "running":
                return
            self._segments[mission_id] = (self.clock(), spent_of(mission.spent).seconds)
        while True:
            async with self.sessions.begin() as session:
                held = await review_waiting(session, mission_id)
                if held is not None:
                    mission = await required(session, Mission, mission_id)
                    self._save_seconds(mission)
                    self.pause(session, mission, review_reason(held, await _next_up(session, held)))
                    return
                category = await session.scalar(
                    select(MissionTask)
                    .where(
                        MissionTask.mission_id == mission_id,
                        MissionTask.kind == "category",
                        MissionTask.status.in_(("pending", "running")),
                    )
                    .order_by(MissionTask.phase, MissionTask.position)
                    .limit(1)
                )
                if category is None:
                    break
                category.status = "running"
                category_id = category.id
            gated = await self._run_category(mission_id, category_id)
            if gated.gate is not Gate.GO:
                await self._settle(mission_id, gated)
                return
        await self._complete(mission_id)

    async def _settle(self, mission_id: uuid.UUID, gated: Gated) -> None:
        """Record why a mission stopped going on."""
        async with self.sessions.begin() as session:
            mission = await required(session, Mission, mission_id)
            self._save_seconds(mission)
            if gated.gate is Gate.CANCEL:
                await self.finish_cancel(session, mission)
            elif gated.gate is Gate.PAUSE and gated.reason == WAITING:
                self.pause(session, mission, WAITING)
            elif gated.gate is Gate.REVIEW:
                self.pause(session, mission, gated.reason)
            elif gated.gate is Gate.STOP and mission.status == "running":
                mission.status = "stopped"
                mission.stop_reason = gated.reason
                emit(session, mission_id, "mission_stopped", reason=gated.reason)

    async def finish_cancel(self, session: AsyncSession, mission: Mission) -> None:
        """Mark what has not run as cancelled and close the mission. A tool call that was running
        or was still waiting to start is marked interrupted, so nothing looks as if it is going on
        or waiting for a person in a mission that is over."""
        await session.execute(
            update(MissionStep)
            .where(MissionStep.mission_id == mission.id, MissionStep.status == "running")
            .values(status="interrupted", note="Stopped when the mission was cancelled.")
        )
        await session.execute(
            update(MissionStep)
            .where(
                MissionStep.mission_id == mission.id,
                MissionStep.status.in_(("planned", "awaiting_approval", "approved")),
            )
            .values(status="interrupted", note="The mission was cancelled before this step ran.")
        )
        await session.execute(
            update(MissionTask)
            .where(
                MissionTask.mission_id == mission.id,
                MissionTask.status.in_(("pending", "running", "waiting")),
            )
            .values(status="cancelled")
        )
        mission.status = "cancelled"
        mission.finished_at = self.now()
        emit(session, mission.id, "mission_cancelled")

    async def _complete(self, mission_id: uuid.UUID) -> None:
        async with self.sessions.begin() as session:
            mission = await required(session, Mission, mission_id)
            if mission.status != "running":
                return  # a person paused or cancelled it while the last test finished
            self._save_seconds(mission)
            mission.status = "completed"
            mission.finished_at = self.now()
            emit(session, mission_id, "mission_completed", **mission.spent)

    def _save_seconds(self, mission: Mission) -> None:
        mission.spent = (
            spent_of(mission.spent)
            .model_copy(
                update={"seconds": self._elapsed(mission.id, spent_of(mission.spent).seconds)}
            )
            .model_dump()
        )

    def _elapsed(self, mission_id: uuid.UUID, stored: float) -> float:
        started, base = self._segments.get(mission_id, (self.clock(), stored))
        return round(base + (self.clock() - started), 3)

    async def _gate(self, mission_id: uuid.UUID) -> Gated:
        """May the mission take another step? Read fresh from the database every time."""
        async with self.sessions.begin() as session:
            mission = await required(session, Mission, mission_id)
            if mission.status in ("cancelling", "cancelled"):
                return Gated(Gate.CANCEL)
            if mission.status != "running":
                return Gated(Gate.PAUSE, mission.stop_reason)
            if await kill_switch_on(session):
                return Gated(Gate.STOP, "Every tool is switched off (the kill switch).")
            spent = spent_of(mission.spent)
            spent = spent.model_copy(update={"seconds": self._elapsed(mission_id, spent.seconds)})
            reason = mission_exhausted(Budget.model_validate(mission.budget), spent)
            return Gated(Gate.STOP, reason) if reason else Gated(Gate.GO)

    async def _run_category(self, mission_id: uuid.UUID, category_id: uuid.UUID) -> Gated:
        """The category agent: runs its tests one at a time, in the checklist's order, then merges
        what they found into the category's summary. A test may use what the ones before it found,
        so none starts before the one ahead of it is done. A test that waits for a person holds the
        ones after it back too."""
        async with self.sessions.begin() as session:
            ids = (
                await session.scalars(
                    select(MissionTask.id)
                    .where(MissionTask.parent_id == category_id, MissionTask.status == "pending")
                    .order_by(MissionTask.position)
                )
            ).all()
        for task_id in ids:
            ended = await self._run_test(mission_id, task_id)
            if ended.gate is not Gate.GO:
                return ended
            if await self._waits_for_a_person(task_id):
                break
        return await self._close_category(mission_id, category_id)

    async def _waits_for_a_person(self, task_id: uuid.UUID) -> bool:
        async with self.sessions.begin() as session:
            return (await required(session, MissionTask, task_id)).status == "waiting"

    async def _close_category(self, mission_id: uuid.UUID, category_id: uuid.UUID) -> Gated:
        async with self.sessions.begin() as session:
            category = await required(session, MissionTask, category_id)
            tests = (
                await session.scalars(
                    select(MissionTask).where(MissionTask.parent_id == category_id)
                )
            ).all()
            counts: dict[str, int] = {}
            for one in tests:
                counts[one.status] = counts.get(one.status, 0) + 1
            if counts.get("waiting"):
                category.status = "pending"  # picked up again after the approval
                return Gated(Gate.PAUSE, WAITING)
            findings = sum(_findings_in(one) for one in tests)
            ran = len(tests) - counts.get("skipped", 0)
            category.status = "done"
            category.outcome = {"counts": counts, "findings": findings}
            category.summary = (
                f"{ran} of {len(tests)} tests ran: "
                + ", ".join(f"{n} {name}" for name, n in sorted(counts.items()))
                + f". {findings} findings."
            )
            emit(session, mission_id, "category_done", category_id, counts=counts)
            mission = await required(session, Mission, mission_id)
            after = await _next_up(session, category)
            if mission.plan.get("review") and ran and after is not None:
                category.outcome = {
                    "counts": counts,
                    "findings": findings,
                    "review": REVIEW_WAITING,
                }
                emit(session, mission_id, "review_needed", category_id, category=category.ref)
                return Gated(Gate.REVIEW, review_reason(category, after))
        return Gated(Gate.GO)

    # ------------------------------------------------------------------ one test

    async def _run_test(self, mission_id: uuid.UUID, task_id: uuid.UUID) -> Gated:
        """The test agent's loop. Never raises: an unexpected error fails only this test."""
        try:
            return await self._test_loop(mission_id, task_id)
        except Exception:
            log.exception("test_failed", task=str(task_id))
            async with self.sessions.begin() as session:
                task = await required(session, MissionTask, task_id)
                task.status = "failed"
                task.summary = "The engine hit an error on this test. The log has the details."
                emit(session, mission_id, "test_failed", task_id)
            return Gated(Gate.GO)

    async def _test_loop(self, mission_id: uuid.UUID, task_id: uuid.UUID) -> Gated:
        started = self.clock()
        async with self.sessions.begin() as session:
            task = await required(session, MissionTask, task_id)
            mission = await required(session, Mission, mission_id)
            pentest = await required(session, Pentest, mission.pentest_id)
            found = (await effective_snapshot(session, pentest)).find(task.ref)
            if found is None:
                task.status = "failed"
                task.summary = "The test is not in the methodology snapshot."
                return Gated(Gate.GO)
            category, test = found
            budget = Budget.model_validate(mission.budget)
            layers = await layers_of(session, keys_for(category.id, test.id, pentest.id))
            config = resolve(list(test.playbook.tools), budget, layers)
            registry = await self.registry(session)
            base_seconds = spent_of(task.spent).seconds
            task.status = "running"
            emit(session, mission_id, "test_started", task_id, test=task.ref)
        run = Assignment(
            mission_id=mission_id,
            task_id=task_id,
            test=test,
            budget=config.budget(budget),
            config=config,
            registry=registry,
            base_seconds=base_seconds,
            started=started,
            unavailable=await self._unavailable(registry, config.tools),
        )
        if config.tools and len(run.unavailable) == len(set(config.tools)):
            return await self._block_without_tools(run)
        while (ended := await self._advance(run)) is None:
            continue
        return ended

    async def _unavailable(self, registry: Registry, names: Iterable[str]) -> dict[str, str]:
        """Which of these tools cannot run here, and why."""
        wanted = {name: registry.get(name) for name in names}
        problems = await self.executor.unavailable([one for one in wanted.values() if one])
        missing = {
            name: PLANNED[name].reason if name in PLANNED else NOT_BUILT
            for name, tool in wanted.items()
            if tool is None
        }
        return {**problems, **missing}

    async def _block_without_tools(self, run: Assignment) -> Gated:
        """A test none of whose tools can run is said to be blocked, and why, without asking a
        model that would have nothing to look with."""
        gated = await self._gate(run.mission_id)
        if gated.gate is not Gate.GO:
            await self._park(run.task_id)
            return gated
        why = " ".join(
            f"{label(name)}: {problem}" for name, problem in sorted(run.unavailable.items())
        )
        summary = f"None of this test's tools can run here. {why}"
        await self._conclude(run, Finish(status="blocked", summary=summary[:2000]))
        return Gated(Gate.GO)

    async def _advance(self, run: Assignment) -> Gated | None:
        """One turn of the test agent's loop. Returns how the test ended, or None to go on."""
        gated = await self._gate(run.mission_id)
        if gated.gate is not Gate.GO:
            await self._park(run.task_id)
            return gated
        async with self.sessions.begin() as session:
            task = await required(session, MissionTask, run.task_id)
            seconds = round(run.base_seconds + (self.clock() - run.started), 3)
            task.spent = spent_of(task.spent).model_copy(update={"seconds": seconds}).model_dump()
            spent = spent_of(task.spent)
            steps = (
                await session.scalars(
                    select(MissionStep)
                    .where(MissionStep.task_id == run.task_id)
                    .order_by(MissionStep.seq)
                )
            ).all()
            approved = next((s.id for s in steps if s.status == "approved"), None)
            waiting = any(s.status == "awaiting_approval" for s in steps)
            next_seq = max((s.seq for s in steps), default=0) + 1
        if waiting:
            await self._set_status(run.task_id, "waiting")
            return Gated(Gate.GO)
        if approved is not None:
            await self._execute_approved(run, approved)
            return None
        exhausted = task_exhausted(run.budget, spent)
        if exhausted:
            await self._conclude(run, Finish(status="blocked", summary=f"Stopped: {exhausted}"))
            return Gated(Gate.GO)
        return await self._decide(run, spent, next_seq)

    async def _decide(self, run: Assignment, spent: Spent, next_seq: int) -> Gated | None:
        """Ask the brain what to do next and do it."""
        context = await self._context(run, spent)
        try:
            turn = await self.brain.decide(context)
        except AppError as error:
            await self._park(run.task_id)
            return Gated(Gate.STOP, error.title)
        except Exception:
            log.exception("brain_failed", task=str(run.task_id))
            await self._conclude(
                run, Finish(status="blocked", summary="The model could not give an answer.")
            )
            return Gated(Gate.GO)
        await self._pay(run.mission_id, run.task_id, turn.spend)
        if isinstance(turn.decision, Finish):
            await self._conclude(run, turn.decision)
            return Gated(Gate.GO)
        if isinstance(turn.decision, ReadRequest):
            await self._read_back(run, next_seq, turn.decision, allowed=context.readback)
            return None
        outcome = await self._request(run, next_seq, turn.decision)
        if outcome == "waiting":
            await self._set_status(run.task_id, "waiting")
            return Gated(Gate.GO)
        return None

    async def _park(self, task_id: uuid.UUID) -> None:
        """Leave a test that was stopped from outside ready to carry on."""
        async with self.sessions.begin() as session:
            task = await required(session, MissionTask, task_id)
            task.status = "pending"

    async def _set_status(self, task_id: uuid.UUID, status: str) -> None:
        async with self.sessions.begin() as session:
            task = await required(session, MissionTask, task_id)
            task.status = status

    async def _pay(self, mission_id: uuid.UUID, task_id: uuid.UUID, spend: Spend) -> None:
        async with self.sessions.begin() as session:
            mission = await required(session, Mission, mission_id)
            task = await required(session, MissionTask, task_id)
            for row in (mission, task):
                charge(row, tokens=spend.tokens, cost=spend.cost_usd)

    async def _context(self, run: Assignment, spent: Spent) -> Context:
        async with self.sessions.begin() as session:
            mission = await required(session, Mission, run.mission_id)
            pentest = await required(session, Pentest, mission.pentest_id)
            test = run.test
            techniques = await current_techniques(session)
            history = await history_of(session, run.task_id, techniques.history_tokens)
            facts = await facts_for(
                session, run.mission_id, " ".join([test.name, *test.objectives[:3]])
            )
        return make_context(
            mission_id=str(run.mission_id),
            pentest=pentest,
            test=test,
            max_risk=mission.plan.get("max_risk", pentest.rules["max_risk"]),
            tools=explained(
                run.registry, [one for one in run.config.tools if one not in run.unavailable]
            ),
            history=history,
            facts=facts,
            steps_left=run.budget.steps_per_test - spent.steps,
            readback=techniques.readback,
            resolved=run.config,
        )

    async def _read_back(
        self, run: Assignment, seq: int, request: ReadRequest, *, allowed: bool
    ) -> None:
        """Give the agent a slice of an earlier result of this test. It costs a step like any other,
        so it cannot go on for ever. What is read is the normalized result (counts, titles, evidence
        the parser kept), never the raw output, which can hold secrets."""
        values = {"step": request.step, "offset": request.offset, "length": request.length}
        async with self.sessions.begin() as session:
            mission = await required(session, Mission, run.mission_id)
            task = await required(session, MissionTask, run.task_id)
            step = MissionStep(
                mission_id=run.mission_id,
                task_id=run.task_id,
                seq=seq,
                status="planned",
                tool=READ_TOOL,
                request={"values": values, "why": "read back", "replay_of": None},
            )
            session.add(step)
            await session.flush()
            slice_ = await self._slice(session, run, request) if allowed else None
            if slice_ is None:
                reason = (
                    "Reading back is not turned on."
                    if not allowed
                    else f"Step {request.step} has no result to read."
                )
                self._refuse(session, step, mission, task, reason=reason)
                return
            step.status = "done"
            step.note = slice_
            charge(mission, steps=1)
            charge(task, steps=1)
            emit(
                session,
                run.mission_id,
                "step_done",
                run.task_id,
                seq=seq,
                tool=READ_TOOL,
                status="done",
            )

    async def _slice(
        self, session: AsyncSession, run: Assignment, request: ReadRequest
    ) -> str | None:
        """The part of an earlier step's result that was asked for, or None when there is none."""
        earlier = await session.scalar(
            select(MissionStep).where(
                MissionStep.task_id == run.task_id,
                MissionStep.seq == request.step,
                MissionStep.status == "done",
                MissionStep.tool != READ_TOOL,
            )
        )
        row = (
            await session.get(PentestResult, earlier.result_id)
            if earlier is not None and earlier.result_id is not None
            else None
        )
        if row is None or row.normalized is None:
            return None
        tool = run.registry.get(earlier.tool) if earlier is not None else None
        # What a static tool says about the code can quote it, so it stays here without consent.
        if (
            tool is not None
            and tool.manifest.reads_source()
            and not await consent_given(session, row.pentest_id)
        ):
            return (
                f"Step {request.step} is a result about the imported source code, which has "
                "not been allowed to be shared with the AI."
            )
        text = json.dumps(row.normalized, sort_keys=True, ensure_ascii=False)
        part = text[request.offset : request.offset + request.length]
        end = request.offset + len(part)
        more = f" ({len(text) - end} more characters)" if end < len(text) else " (the end)"
        return f"Characters {request.offset} to {end} of step {request.step}{more}: {part}"

    # ------------------------------------------------------------------ one step

    async def _check(
        self,
        session: AsyncSession,
        pentest: Pentest,
        run: Assignment,
        tool_id: str,
        values: Mapping[str, object],
    ) -> Checked:
        """The deterministic part: the tool must be one the test names and one that exists, the
        values must fit its manifest, and `authorize` must agree. Nothing a model wrote is read
        here except the tool id and the values, and both are checked."""
        tool = run.registry.get(tool_id)
        if tool is None or tool_id not in run.config.tools:
            return Checked(None, None, None, f"{tool_id} is not a tool this test may use.")
        if tool_id in run.unavailable:
            return Checked(
                None, None, None, f"{label(tool_id)} cannot run here. {run.unavailable[tool_id]}"
            )
        if problem := source_problem(pentest, tool):
            return Checked(tool, None, None, problem)
        try:
            call = build_call(tool.manifest, dict(values), source_root_of(pentest.id))
        except ToolInputError as error:
            return Checked(tool, None, None, str(error))
        verdict = await authorize(session, pentest, ROLE, tool, call, resolver=self.resolver)
        refusal = verdict.reason if verdict.mode is ApprovalMode.DENY else None
        return Checked(tool, call, verdict, refusal)

    def _refuse(
        self,
        session: AsyncSession,
        step: MissionStep,
        mission: Mission,
        task: MissionTask,
        *,
        reason: str,
    ) -> str:
        step.status = "denied"
        step.note = reason
        charge(mission, steps=1)
        charge(task, steps=1)
        emit(session, mission.id, "step_denied", task.id, seq=step.seq, reason=reason)
        return "denied"

    async def _request(
        self, run: Assignment, seq: int, request: ToolRequest, *, replay_of: int | None = None
    ) -> str:
        """Check a request and, when it passes, run it once. Returns `done`, `denied`, `failed` or
        `waiting` (a person must approve it first)."""
        async with self.sessions.begin() as session:
            mission = await required(session, Mission, run.mission_id)
            task = await required(session, MissionTask, run.task_id)
            pentest = await required(session, Pentest, mission.pentest_id)
            step = MissionStep(
                mission_id=run.mission_id,
                task_id=run.task_id,
                seq=seq,
                status="planned",
                tool=request.tool[:32],
                request={"values": request.values, "why": request.why, "replay_of": replay_of},
            )
            session.add(step)
            await session.flush()
            checked = await self._check(session, pentest, run, request.tool, request.values)
            step.verdict = checked.verdict.record() if checked.verdict else None
            if checked.tool is None or checked.call is None or checked.verdict is None:
                return self._refuse(
                    session, step, mission, task, reason=checked.refusal or "Refused."
                )
            if checked.refusal is not None:
                return self._refuse(session, step, mission, task, reason=checked.refusal)
            asks = checked.verdict.mode is ApprovalMode.ASK
            if run.config.require_approval and replay_of is None and not asks:
                asks, reason = True, ASKS_EVERY_STEP
            else:
                reason = checked.verdict.reason
            if asks:
                if replay_of is not None:
                    return self._refuse(
                        session, step, mission, task, reason="A replay cannot wait for approval."
                    )
                step.status = "awaiting_approval"
                step.note = reason
                emit(session, run.mission_id, "approval_needed", run.task_id, seq=seq)
                return "waiting"
            await self._claim(session, step.id, ("planned",))
            claimed = Claimed(step.id, seq, checked.tool, checked.call, _scope_of(pentest))
            emit(session, run.mission_id, "step_started", run.task_id, seq=seq, tool=request.tool)
        return await self._run_step(run, claimed)

    async def _claim(
        self, session: AsyncSession, step_id: uuid.UUID, from_: tuple[str, ...]
    ) -> None:
        """Mark the step running. A step is only ever claimed once: this writes the claim in the
        same transaction that decided to run it, and a step that is not in `from_` is not changed
        (the engine reads the steps of a test one loop at a time, so nothing else claims it)."""
        await session.execute(
            update(MissionStep)
            .where(MissionStep.id == step_id, MissionStep.status.in_(from_))
            .values(status="running")
        )

    async def _run_step(self, run: Assignment, claimed: Claimed) -> str:
        tool, call, seq = claimed.tool, claimed.call, claimed.seq
        started = self.clock()
        try:
            execution = await self.executor.run(tool, call, claimed.scope)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.exception("tool_failed", tool=tool.manifest.id)
            execution = Execution(None, None, None, 0, error=f"The tool could not run: {error}")
        failed = execution.error is not None or execution.result is None
        status = "failed" if failed else "done"
        async with self.sessions.begin() as session:
            mission = await required(session, Mission, run.mission_id)
            task = await required(session, MissionTask, run.task_id)
            step = await required(session, MissionStep, claimed.step_id)
            row = record_result(
                session,
                mission.pentest_id,
                source="tool",
                title=f"{tool.manifest.name} (mission step {seq})",
                status="failed" if failed else "ok",
                result=execution.result,
                raw=execution.raw if execution.raw is not None else execution.error,
                run=Run(
                    tool_id=tool.manifest.id,
                    agent_role=ROLE,
                    test_id=task.ref,
                    command=list(call.argv),
                    exit_code=execution.exit_code,
                    duration_ms=execution.duration_ms or int((self.clock() - started) * 1000),
                ),
            )
            await session.flush()
            step.result_id = row.id
            step.status = status
            step.note = execution.error or ""
            charge(mission, steps=1)
            charge(task, steps=1)
            lines = [] if failed else summary_of(row).summary
            if lines and execution.result is not None:
                # Quotes of the code, which are empty unless an administrator allowed them.
                lines = [*lines, *await code_notes(session, mission.pentest_id, execution.result)]
            if lines:
                add_facts(
                    session,
                    run.mission_id,
                    run.task_id,
                    [_fact_of(tool, call, lines)],
                    source=row.id,
                )
            emit(
                session,
                run.mission_id,
                "step_done",
                run.task_id,
                seq=seq,
                tool=tool.manifest.id,
                status=status,
            )
        return status

    async def _execute_approved(self, run: Assignment, step_id: uuid.UUID) -> None:
        """Run a step a person approved. It is checked again: an approval never skips the scope
        guard, and the kill switch and a changed policy still apply."""
        async with self.sessions.begin() as session:
            mission = await required(session, Mission, run.mission_id)
            step = await required(session, MissionStep, step_id)
            task = await required(session, MissionTask, run.task_id)
            pentest = await required(session, Pentest, mission.pentest_id)
            checked = await self._check(
                session, pentest, run, step.tool, dict(step.request["values"])
            )
            if checked.tool is None or checked.call is None or checked.refusal is not None:
                self._refuse(session, step, mission, task, reason=checked.refusal or "Refused.")
                return
            await self._claim(session, step_id, ("approved",))
            claimed = Claimed(step_id, step.seq, checked.tool, checked.call, _scope_of(pentest))
            emit(session, run.mission_id, "step_started", run.task_id, seq=step.seq, tool=step.tool)
        await self._run_step(run, claimed)

    # ------------------------------------------------------------------ finishing a test

    async def _conclude(self, run: Assignment, finish: Finish) -> None:
        """Check the agent's answer against the evidence, replay what needs it, record the verdict
        on the checklist, and keep the facts."""
        findings: list[dict[str, object]] = []
        verdicts: list[Verification] = []
        for finding in finish.findings[:MAX_OUTCOME_FINDINGS]:
            verification = await self._verify(run, finding)
            verdicts.append(verification)
            findings.append({**finding.model_dump(mode="json"), "verification": verification})
        confirmed = [f for f in findings if f["verification"] != "unconfirmed"]
        # A model may raise a test's verdict, never lower one the evidence set.
        status = "finding" if confirmed else finish.status
        if status == "finding" and not confirmed:
            status = "blocked"
        async with self.sessions.begin() as session:
            task = await required(session, MissionTask, run.task_id)
            mission = await required(session, Mission, run.mission_id)
            task.status = "done"
            task.summary = finish.summary
            task.outcome = {"status": status, "findings": findings}
            add_facts(session, run.mission_id, run.task_id, finish.facts)
            await record_findings(
                session,
                pentest_id=mission.pentest_id,
                task_id=run.task_id,
                test_ref=task.ref,
                claims=list(zip(finish.findings, verdicts, strict=False)),
            )
            await self._write_check(session, mission.pentest_id, task.ref, status, finish.summary)
            emit(
                session,
                run.mission_id,
                "test_done",
                run.task_id,
                test=run.test.id,
                status=status,
                findings=len(findings),
            )

    async def _write_check(
        self, session: AsyncSession, pentest_id: uuid.UUID, test_id: str, status: str, summary: str
    ) -> None:
        """Put the result on the checklist, unless a person already settled this test."""
        row = await session.scalar(
            select(PentestCheck).where(
                PentestCheck.pentest_id == pentest_id, PentestCheck.test_id == test_id
            )
        )
        if row is not None and row.status in SETTLED:
            return
        note = f"Agent: {summary}"[:4000]
        if row is None:
            session.add(
                PentestCheck(pentest_id=pentest_id, test_id=test_id, status=status, notes=note)
            )
        else:
            row.status = CheckStatus(status).value
            row.notes = note

    async def _verify(self, run: Assignment, finding: FindingIn) -> Verification:
        """`confirmed`, `unconfirmed` or `unverified` (below the severity that is replayed, or the
        evidence cannot be replayed). The replay is an ordinary step: it passes the same checks."""
        if SEVERITIES.index(finding.severity) < SEVERITIES.index(Severity(run.budget.verify_from)):
            return "unverified"
        async with self.sessions.begin() as session:
            done = {
                one.seq: one
                for one in (
                    await session.scalars(
                        select(MissionStep).where(
                            MissionStep.task_id == run.task_id,
                            MissionStep.status == "done",
                            MissionStep.tool != READ_TOOL,
                        )
                    )
                ).all()
            }
            cited = next((done[n] for n in finding.evidence if n in done), None)
            if cited is None:
                return "unverified"
            original = [
                HistoryItem(cited.seq, cited.tool, cited.status, await account_of(session, cited))
            ]
            replay = ToolRequest(
                tool=cited.tool, values=dict(cited.request["values"]), why="replay"
            )
            highest = await session.scalar(
                select(func.max(MissionStep.seq)).where(MissionStep.task_id == run.task_id)
            )
            seq = (highest or 0) + 1
        if await self._request(run, seq, replay, replay_of=cited.seq) != "done":
            return "unverified"
        async with self.sessions.begin() as session:
            again = await session.scalars(
                select(MissionStep).where(
                    MissionStep.task_id == run.task_id, MissionStep.seq == seq
                )
            )
            replayed = [
                HistoryItem(one.seq, one.tool, one.status, await account_of(session, one))
                for one in again
            ]
        try:
            verdict = await self.brain.verify(str(run.mission_id), finding, original, replayed)
        except Exception:  # the finding is kept, as one nobody checked
            log.exception("verify_failed", task=str(run.task_id))
            return "unverified"
        await self._pay(run.mission_id, run.task_id, verdict.spend)
        return "confirmed" if verdict.confirmed else "unconfirmed"


def _scope_of(pentest: Pentest) -> CompiledScope:
    return compile_stored_scope(pentest.scope) or NOTHING_IN_SCOPE


async def review_waiting(session: AsyncSession, mission_id: uuid.UUID) -> MissionTask | None:
    """The category of this mission that waits for a person to look at it, if one does."""
    return await session.scalar(
        select(MissionTask).where(
            MissionTask.mission_id == mission_id,
            MissionTask.kind == "category",
            MissionTask.outcome["review"].astext == REVIEW_WAITING,
        )
    )


async def waiting_reviews(
    session: AsyncSession, mission_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """For each of these missions that waits for a review, the category that waits."""
    rows = await session.execute(
        select(MissionTask.mission_id, MissionTask.ref).where(
            MissionTask.mission_id.in_(mission_ids),
            MissionTask.kind == "category",
            MissionTask.outcome["review"].astext == REVIEW_WAITING,
        )
    )
    return dict(rows.all())


async def _next_up(session: AsyncSession, category: MissionTask) -> MissionTask | None:
    """The first category still to come that has a test to run."""
    test = aliased(MissionTask)
    return await session.scalar(
        select(MissionTask)
        .where(
            MissionTask.mission_id == category.mission_id,
            MissionTask.kind == "category",
            MissionTask.status.in_(("pending", "running")),
            select(test.id)
            .where(test.parent_id == MissionTask.id, test.status == "pending")
            .exists(),
        )
        .order_by(MissionTask.phase, MissionTask.position)
        .limit(1)
    )


def review_reason(category: MissionTask, after: MissionTask | None) -> str:
    """What a mission waiting for a review says."""
    then = f" before {after.ref} starts" if after is not None else ""
    return f"Review the results of {category.ref}{then}."


def explained(registry: Registry, names: Iterable[str]) -> dict[str, str]:
    """What each of these tools does, in its own words, for the tools that are installed."""
    found = (registry.get(name) for name in names)
    return {tool.manifest.id: tool.manifest.explain for tool in found if tool is not None}


def _findings_in(task: MissionTask) -> int:
    outcome = cast("dict[str, object]", task.outcome or {})
    found = outcome.get("findings")
    return len(cast("list[object]", found)) if isinstance(found, list) else 0


def _fact_of(tool: Tool, call: Call, lines: list[str]) -> FactIn:
    nothing = "the imported source code" if tool.manifest.reads_source() else "the target"
    target = ", ".join(call.targets)[:100] or nothing
    return FactIn(
        subject=f"{tool.manifest.id} on {target}", fact=" ".join(lines)[:1900], confidence="high"
    )
