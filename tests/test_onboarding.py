"""Every scenario goes through the HTTP API. Claude is replaced by a fake, so no test calls the network."""

import asyncio

import httpx
import pytest

from app import claude_demo, orchestrator, runner, summary, tools
from app.main import app
from app.models import Decision, State

HAPPY = "1712345678"


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    async def no_claude(*_):
        raise AssertionError("this test did not expect a call to Claude")

    monkeypatch.setenv("DEMO_PASSWORD", "test")
    monkeypatch.setattr(runner, "BACKOFF_SECONDS", 0)
    monkeypatch.setattr(claude_demo, "summarize_case", no_claude)

    async def clean_review(*_):
        return claude_demo.Review(grounded=True, makes_decision=False, reveals_internal=False)

    monkeypatch.setattr(claude_demo, "review", clean_review)
    monkeypatch.setattr(claude_demo, "answer_prospect", no_claude)


@pytest.fixture
async def api():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test", auth=("demo", "test")
    ) as client:
        yield client


async def start(api, document_id=HAPPY, product="cuenta_ahorros", **extra):
    body = {"prospect_name": "Juan Perez", "document_id": document_id, "product": product, **extra}
    result = await api.post("/api/v1/onboarding/start", json=body)
    assert result.status_code == 201, result.text
    view = result.json()
    return view, (await api.get(f"/api/v1/internal/onboarding/{view['case_id']}")).json()


def path(case):
    return [e["detail"]["to_state"] for e in case["history"] if e["kind"] == "transition"]


def attempts(case, tool):
    return [e["detail"]["attempt"] for e in case["history"] if e["detail"].get("tool") == tool]


async def test_clean_prospect_completes(api):
    view, case = await start(api)
    assert path(case) == ["RUNNING_CHECKS", "PREPARING_DOCUMENTS", "RESPONDING", "COMPLETED"]
    assert view["required_documents"] == ["Cédula de identidad", "Planilla de servicios básicos"]
    assert "Cédula de identidad" in view["message"]
    assert case["documents_version"] == 1


@pytest.mark.parametrize(
    ("document_id", "extra", "reason"),
    [
        (tools.NOT_VERIFIED, {}, "identity:not_verified"),
        (tools.IDENTITY_DOWN, {}, "identity:no_answer"),
        (tools.LOW_CONFIDENCE, {}, "biometrics:no_face_id"),
        (tools.LOW_CONFIDENCE, {"face_id": "someone-else"}, "biometrics:biometric_no_match"),
        (tools.HIGH_RISK, {}, "risk:high_risk"),
    ],
)
async def test_failed_check_escalates_and_skips_documents(api, document_id, extra, reason):
    view, case = await start(api, document_id, **extra)
    assert path(case) == ["RUNNING_CHECKS", "RESPONDING", "ESCALATED"]
    assert case["escalations"] == [reason]
    assert case["needs_person"] is True
    assert reason.split(":")[1] not in str(view)


async def test_biometrics_rescues_low_confidence(api):
    view, case = await start(api, tools.LOW_CONFIDENCE, face_id=tools.FACE_MATCH)
    assert view["state"] == "COMPLETED"
    assert attempts(case, "verify_biometrics") == [1]


async def test_biometrics_only_runs_on_low_confidence(api):
    _, case = await start(api, face_id=tools.FACE_MATCH)
    assert attempts(case, "verify_biometrics") == []


async def test_politician_passes_with_extra_documents(api):
    view, _ = await start(api, tools.POLITICIAN)
    assert view["state"] == "COMPLETED"
    assert view["required_documents"][2:] == ["Declaración de origen de fondos", "Declaración de función pública"]


@pytest.mark.parametrize(
    ("document_id", "product"), [(tools.UNKNOWN_MATCH, "cuenta_ahorros"), (HAPPY, "unknown_product")]
)
async def test_missing_document_rule_escalates(api, document_id, product):
    _, case = await start(api, document_id, product)
    assert path(case) == ["RUNNING_CHECKS", "PREPARING_DOCUMENTS", "RESPONDING", "ESCALATED"]
    assert case["escalations"] == ["documents:no_docs_found"]


async def test_first_call_plus_three_retries(api):
    _, case = await start(api, tools.IDENTITY_DOWN)
    assert attempts(case, "verify_identity") == [1, 2, 3, 4]


async def test_retries_share_one_key_and_recover(api, monkeypatch):
    keys, real = [], tools.check_risk_lists

    async def check_risk_lists(*args, idempotency_key):
        keys.append(idempotency_key)
        return await real(*args, idempotency_key=idempotency_key)

    monkeypatch.setattr(tools, "check_risk_lists", check_risk_lists)
    view, case = await start(api, tools.RISK_RECOVERS)
    assert view["state"] == "COMPLETED"
    assert attempts(case, "check_risk_lists") == [1, 2, 3]
    assert keys == [f"{case['id']}:check_risk_lists"] * 3


@pytest.mark.parametrize("bad", [{}, {"risk_level": "none", "matches": []}, None])
async def test_malformed_tool_result_never_passes(api, monkeypatch, bad):
    async def check_risk_lists(*_, idempotency_key):
        return bad

    monkeypatch.setattr(tools, "check_risk_lists", check_risk_lists)
    _, case = await start(api)
    assert case["escalations"] == ["risk:no_answer"]


async def test_slow_tool_times_out(api, monkeypatch):
    async def verify_identity(*_, idempotency_key):
        await asyncio.sleep(10)

    monkeypatch.setattr(runner, "TIMEOUT_SECONDS", 0.01)
    monkeypatch.setattr(tools, "verify_identity", verify_identity)
    _, case = await start(api)
    assert case["escalations"] == ["identity:no_answer"]


async def test_simultaneous_repeated_requests_create_one_case(api):
    body = {"prospect_name": "Juan Perez", "document_id": HAPPY, "product": "cuenta_ahorros"}
    headers = {"Idempotency-Key": "same-key"}
    results = await asyncio.gather(
        *(api.post("/api/v1/onboarding/start", json=body, headers=headers) for _ in range(5))
    )
    assert len({r.json()["case_id"] for r in results}) == 1
    assert sorted(r.status_code for r in results) == [200, 200, 200, 200, 201]

    other = await api.post("/api/v1/onboarding/start", json=body | {"product": "tarjeta_credito"}, headers=headers)
    assert other.status_code == 409


@pytest.mark.parametrize("change", [{"document_id": "123"}, {"prospect_name": "  "}, {"extra": 1}])
async def test_invalid_request_is_rejected(api, change):
    body = {"prospect_name": "Juan Perez", "document_id": HAPPY, "product": "cuenta_ahorros"} | change
    assert (await api.post("/api/v1/onboarding/start", json=body)).status_code == 422


async def ask(api, case_id, message):
    result = await api.post(f"/api/v1/onboarding/{case_id}/messages", json={"message": message})
    assert result.status_code == 200, result.text
    return result.json()


@pytest.mark.parametrize("question", ["¿Ya me aprobaron?", "¿Fue rechazada mi solicitud?", "Am I approved?"])
async def test_decision_questions_use_a_template_without_claude(api, question):
    view, _ = await start(api)
    reply = await ask(api, view["case_id"], question)
    assert reply["source"] == "template"
    assert "una persona del banco" in reply["text"]


@pytest.mark.parametrize(
    "text",
    ["Tu solicitud fue aprobada.", "Felicitaciones, ya eres cliente.", "Your application was denied.",
     "Estás en una lista de control.", "Es por tu nivel de riesgo.", None],
)  # fmt: skip
async def test_unsafe_or_missing_claude_reply_is_replaced(api, monkeypatch, text):
    async def fake(*_):
        return text and claude_demo.Answer(text=text, sources=["Abrimos de lunes a viernes."])

    monkeypatch.setattr(claude_demo, "answer_prospect", fake)
    view, _ = await start(api)
    reply = await ask(api, view["case_id"], "¿Cómo va todo?")
    assert reply["source"] == "template"
    assert reply["needs_person"] is True


async def test_claude_failure_is_hidden(api, monkeypatch):
    async def fake(*_):
        raise ConnectionError

    monkeypatch.setattr(claude_demo, "answer_prospect", fake)
    view, _ = await start(api)
    assert (await ask(api, view["case_id"], "Hola"))["source"] == "template"


async def test_claude_gets_safe_documents_and_cannot_change_the_state(api, monkeypatch):
    seen = {}

    async def fake(history, message, documents_for_case):
        seen.update(history=list(history), documents=await documents_for_case())
        return claude_demo.Answer(text="Abrimos de lunes a viernes.", sources=["lunes a viernes"])

    monkeypatch.setattr(claude_demo, "answer_prospect", fake)
    view, _ = await start(api, tools.HIGH_RISK)
    reply = await ask(api, view["case_id"], "¿Qué días abren?")
    assert reply == {"text": "Abrimos de lunes a viernes.", "source": "claude_demo", "needs_person": False}
    assert seen["documents"] == ["Cédula de identidad", "Planilla de servicios básicos"]
    assert "Juan" not in str(seen) and tools.HIGH_RISK not in str(seen)
    case = (await api.get(f"/api/v1/internal/onboarding/{view['case_id']}")).json()
    assert case["state"] == "ESCALATED"


async def test_unknown_case_is_404(api):
    assert (await api.post("/api/v1/onboarding/nope/messages", json={"message": "Hola"})).status_code == 404


def test_every_state_has_its_transitions():
    for state in set(State) - orchestrator.END_STATES - {State.RECEIVED}:
        assert {(state, decision) for decision in Decision} <= orchestrator.TRANSITIONS.keys()


async def test_summary_has_facts_but_no_personal_data(api, monkeypatch):
    seen = []

    async def fake(facts):
        seen.append(facts)
        return claude_demo.CaseSummary(headline="Riesgo alto.", findings=["Riesgo: alto"], to_check=["Listas"])

    monkeypatch.setattr(claude_demo, "summarize_case", fake)
    _, case = await start(api, tools.HIGH_RISK)
    assert case["summary"]["source"] == "claude_demo"
    assert len(seen) == 1  # written once, even though the case was opened afterwards
    assert seen[0]["check_results"]["check_risk_lists"]["risk_level"] == "high"
    assert "Juan" not in str(seen) and tools.HIGH_RISK not in str(seen)


async def test_summary_that_suggests_a_decision_is_replaced(api, monkeypatch):
    async def fake(_):
        return claude_demo.CaseSummary(headline="Se debe rechazar.", findings=[], to_check=[])

    monkeypatch.setattr(claude_demo, "summarize_case", fake)
    _, case = await start(api, tools.MANY_PROBLEMS)
    assert case["summary"]["source"] == "code"
    assert len(case["summary"]["findings"]) == 2


async def test_completed_case_has_no_summary(api):
    _, case = await start(api)
    assert case["summary"] is None


def test_every_escalation_has_a_reason_for_the_analyst():
    escalating = {f"{a}:{x}" for (a, x), d in orchestrator.DECISIONS.items() if d is Decision.ESCALATE}
    assert escalating == summary.REASONS.keys()


async def test_everything_needs_the_password(api, monkeypatch):
    for path_ in ("/", "/analyst", "/api/v1/internal/onboarding", "/api/v1/demo/prospects"):
        assert (await api.get(path_, auth=("demo", "wrong"))).status_code == 401
        assert (await api.get(path_)).status_code == 200
    monkeypatch.delenv("DEMO_PASSWORD")
    assert (await api.get("/")).status_code == 503


async def test_demo_prospects_are_valid(api):
    for prospect in (await api.get("/api/v1/demo/prospects")).json():
        assert (await api.post("/api/v1/onboarding/start", json=prospect["request"])).status_code == 201
