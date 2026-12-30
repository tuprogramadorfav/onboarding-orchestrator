"""The state machine. Two tables hold every rule: what an answer means, and where a decision leads."""

import asyncio

from app import agents, response
from app.models import Agent, Case, Decision, State

PASS, ESCALATE = Decision.PASS, Decision.ESCALATE

DECISIONS: dict[tuple[Agent, str], Decision] = {
    (Agent.IDENTITY, "verified"): PASS,
    (Agent.IDENTITY, "not_verified"): ESCALATE,
    (Agent.IDENTITY, "no_answer"): ESCALATE,
    (Agent.BIOMETRICS, "biometric_match"): PASS,
    (Agent.BIOMETRICS, "biometric_no_match"): ESCALATE,
    (Agent.BIOMETRICS, "no_answer"): ESCALATE,
    (Agent.BIOMETRICS, "no_face_id"): ESCALATE,
    (Agent.RISK, "low_risk"): PASS,
    (Agent.RISK, "medium_risk"): PASS,
    (Agent.RISK, "high_risk"): ESCALATE,
    (Agent.RISK, "no_answer"): ESCALATE,
    (Agent.DOCUMENTS, "docs_ready"): PASS,
    (Agent.DOCUMENTS, "no_docs_found"): ESCALATE,
    (Agent.DOCUMENTS, "no_answer"): ESCALATE,
}

TRANSITIONS: dict[tuple[State, Decision], State] = {
    (State.RECEIVED, PASS): State.RUNNING_CHECKS,  # the API already rejected invalid requests
    (State.RUNNING_CHECKS, PASS): State.PREPARING_DOCUMENTS,
    (State.RUNNING_CHECKS, ESCALATE): State.RESPONDING,
    (State.PREPARING_DOCUMENTS, PASS): State.RESPONDING,
    (State.PREPARING_DOCUMENTS, ESCALATE): State.RESPONDING,
    (State.RESPONDING, PASS): State.COMPLETED,
    (State.RESPONDING, ESCALATE): State.ESCALATED,
}

END_STATES = {State.COMPLETED, State.ESCALATED}


def decide(case: Case, *answers: tuple[Agent, str]) -> Decision:
    """Escalates if any answer escalates, and saves every reason."""
    result = PASS
    for agent, answer in answers:
        decision = DECISIONS[agent, answer]
        case.record("answer", agent=agent, answer=answer, decision=decision)
        if decision is ESCALATE:
            case.escalations.append(f"{agent}:{answer}")
            result = ESCALATE
    return result


async def step(case: Case) -> Decision:
    """Does the work of the current state and says whether it passed."""
    match case.state:
        case State.RECEIVED:
            return PASS
        case State.RUNNING_CHECKS:
            return decide(case, *await asyncio.gather(agents.identity(case), agents.risk(case)))
        case State.PREPARING_DOCUMENTS:
            return decide(case, await agents.prepare_documents(case))
        case State.RESPONDING:
            case.needs_person = bool(case.escalations)
            case.reply = response.outcome(case)
            case.conversation.append({"role": "assistant", "content": case.reply.text})
            return ESCALATE if case.escalations else PASS
        case _:
            raise ValueError(f"{case.state} is an end state")


async def run(case: Case) -> None:
    while case.state not in END_STATES:
        decision = await step(case)
        previous, case.state = case.state, TRANSITIONS[case.state, decision]
        case.record("transition", from_state=previous, to_state=case.state, decision=decision)
