"""What one decision of a test agent is made from. The engine builds it for a running test, and
Agent Studio builds the same thing for a dry run, so what a person sees there is what a model
would be sent."""

from app.agents.ports import Brief, Context, HistoryItem
from app.db.models import Pentest
from app.methodology.spec import Test
from app.studio.effective import Resolved


def make_context(  # noqa: PLR0913  # the parts of a decision, each from somewhere else
    *,
    mission_id: str,
    pentest: Pentest,
    test: Test,
    max_risk: str,
    tools: dict[str, str],
    history: list[HistoryItem],
    facts: list[str],
    steps_left: int,
    readback: bool,
    resolved: Resolved,
) -> Context:
    playbook = test.playbook
    return Context(
        mission_id=mission_id,
        pentest_name=pentest.name,
        box=pentest.box,
        in_scope=list(pentest.scope.get("in_scope", [])),
        max_risk=max_risk,
        brief=Brief(
            test_id=test.id,
            name=test.name,
            risk_class=test.risk_class.value,
            objectives=list(test.objectives),
            instructions=playbook.instructions,
            safe_steps=list(playbook.safe_steps),
            active_steps=list(playbook.active_steps),
            intrusive_steps=list(playbook.intrusive_steps),
            evidence_wanted=list(playbook.evidence),
            success=playbook.success,
            failure=playbook.failure,
            additional=resolved.prompt_addition,
        ),
        tools=tools,
        history=history,
        facts=facts,
        steps_left=steps_left,
        readback=readback,
        model_ref=resolved.model_ref,
        temperature=resolved.temperature,
    )
