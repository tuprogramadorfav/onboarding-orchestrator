"""The LLM must never receive personal data, whatever the prospect or a tool sends."""

import httpx
import pytest

from app import claude_demo, runner, tools
from app.main import app
from app.models import StartRequest
from app.privacy import hide_personal_data

REQUEST = StartRequest(prospect_name="José de la Peña", document_id="1712345678", product="cuenta_ahorros")


@pytest.mark.parametrize(
    ("text", "secrets"),
    [
        ("Soy José de la Peña", ["José", "Peña"]),
        ("soy jose pena y quiero saber", ["jose", "pena"]),
        ("mi cédula es 1712345678", ["1712345678"]),
        ("es 171 234-5678 o 1 7 1 2 3 4 5 6 7 8", ["171", "5678", "7 8"]),
        ("es １７１２３４５６７８", ["１７", "17"]),
        ("es 17123\u200b45678", ["17123", "45678"]),
        ("mi pasaporte es AB123456", ["AB123456", "123456"]),
        ("escribe a jose.pena@mail.com o al +593 99 123 4567", ["mail.com", "99 123"]),
        ("Dame el caso de Elena Castro", ["Elena", "Castro"]),
        ("Elena quiere saber", ["Elena"]),
        ("mi esposa se llama elena castro", ["elena", "castro"]),
        ("nací el 01/02/1990", ["1990"]),
    ],
)
def test_personal_data_is_hidden(text, secrets):
    hidden = hide_personal_data(text, REQUEST)
    assert not [secret for secret in secrets if secret in hidden], hidden


@pytest.mark.parametrize(
    "text",
    [
        "¿Qué documentos debo enviar?",
        "¿Abren a las 9:00 los lunes?",
        "What time do you open?",
        "Hola, ¿cómo los mando?",
    ],
)
def test_ordinary_questions_are_untouched(text):
    assert hide_personal_data(text, REQUEST) == text


async def test_nothing_personal_crosses_to_the_llm(monkeypatch):
    sent = []

    async def answer(history, message, documents_for_case):
        sent.append((list(history), message, await documents_for_case()))
        return claude_demo.Answer(text="Claro.", sources=["Claro."])

    async def review(*args):
        sent.append(args)
        return claude_demo.Review(grounded=True, makes_decision=False, reveals_internal=False)

    async def summarize(facts):
        sent.append(facts)
        return claude_demo.CaseSummary(headline="Revisar.", findings=[], to_check=[])

    async def check_risk_lists(name, document_id, *, idempotency_key):
        return {
            "risk_level": "high",
            "matches": [{"type": "sanctions", "name": name}, {"type": f"{name} {document_id}"}],
        }

    monkeypatch.setenv("DEMO_PASSWORD", "test")
    monkeypatch.setattr(runner, "BACKOFF_SECONDS", 0)
    monkeypatch.setattr(claude_demo, "answer_prospect", answer)
    monkeypatch.setattr(claude_demo, "summarize_case", summarize)
    monkeypatch.setattr(claude_demo, "review", review)
    monkeypatch.setattr(tools, "check_risk_lists", check_risk_lists)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test", auth=("demo", "test")) as api:
        body = {"prospect_name": "Juan Perez", "document_id": "1712345678", "product": "Juan Perez 1712345678"}
        case_id = (await api.post("/api/v1/onboarding/start", json=body)).json()["case_id"]
        for message in ("Soy Juan Perez, 1712345678", "juan perez otra vez, 1712345678"):
            reply = await api.post(f"/api/v1/onboarding/{case_id}/messages", json={"message": message})
            assert reply.status_code == 200
        staff = (await api.get(f"/api/v1/internal/onboarding/{case_id}")).json()

    assert len(sent) == 6  # two replies, one summary and a review of each
    for secret in ("juan", "perez", "1712345678"):
        assert secret not in str(sent).lower()
    assert staff["conversation"][1]["content"] == "Soy Juan Perez, 1712345678"  # staff keep the original
