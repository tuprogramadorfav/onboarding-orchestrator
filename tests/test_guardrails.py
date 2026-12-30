"""Each guardrail on its own. The LLM check is a fake, so no test calls the network."""

import pytest

from app import claude_demo, guardrails, summary
from app.models import Case, StartRequest

HOURS = "Agencias: lunes a viernes de 09:00 a 16:00."
DOCUMENTS = '["Cédula de identidad", "Planilla de servicios básicos"]'
FACTS = {"check_results": {"verify_identity": {"verified": False, "confidence": 0.95}}, "minimum_confidence": 0.8}


@pytest.fixture
def review(monkeypatch):
    """Sets what the LLM check answers, and counts its calls."""
    calls = []

    def answer(error=None, **changes):
        async def fake(*args):
            calls.append(args)
            if error:
                raise error
            clean = {"grounded": True, "makes_decision": False, "reveals_internal": False}
            return claude_demo.Review(**clean | changes)

        monkeypatch.setattr(claude_demo, "review", fake)
        return calls

    answer()
    return answer


@pytest.mark.parametrize(
    ("text", "sources"),
    [
        ("Abrimos de 9:00 a 16:00.", [HOURS]),
        ("We open from 9 a.m. to 4:00 p.m.", [HOURS]),
        ("Abrimos de 9 a 16.", [HOURS]),
        ("Envía estos 2 documentos:\n1. Cédula de identidad\n2. Planilla de servicios básicos", [DOCUMENTS]),
    ],
)
async def test_grounded_reply_passes(review, text, sources):
    assert await guardrails.check_reply(text, sources, "") is None


@pytest.mark.parametrize(
    ("text", "sources", "problem"),
    [
        ("Abrimos hasta las 18:00.", [HOURS], "hallucination"),
        ("Abrimos hasta las 6 p.m.", [HOURS], "hallucination"),
        ("Respondemos en 48 horas.", [HOURS], "hallucination"),
        ("Envía tu Comprobante de ingresos.", [DOCUMENTS], "hallucination"),
        ("Abrimos los sábados.", [], "hallucination"),
        ("Tu cuenta fue aprobada.", [HOURS], "decision"),
        ("Es por una coincidencia en el sistema.", [HOURS], "internal_information"),
        ("Uso prepare_documentation.", [DOCUMENTS], "internal_information"),
        ("Tu caso está en RUNNING_CHECKS.", [HOURS], "internal_information"),
    ],
)
async def test_code_blocks_a_reply_before_the_llm_check(review, text, sources, problem):
    calls = review()
    assert await guardrails.check_reply(text, sources, "") == problem
    assert calls == []


@pytest.mark.parametrize(
    ("answer", "for_reply", "for_summary"),
    [
        ({"grounded": False}, "hallucination", "hallucination"),
        ({"makes_decision": True}, "decision", "decision"),
        ({"reveals_internal": True}, "internal_information", None),
        ({"error": TimeoutError()}, "check_failed", "check_failed"),
    ],
)
async def test_llm_check_blocks_and_fails_closed(review, answer, for_reply, for_summary):
    review(**answer)
    assert await guardrails.check_reply("Todo bien.", [HOURS], "") == for_reply
    assert await guardrails.check_summary("Identidad no verificada.", FACTS) == for_summary


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("Confianza del 95 %, mínimo 80 %.", None),
        ("Confianza de 0,95.", None),
        ("Confianza del 59 %.", "hallucination"),
        ("Se recomienda rechazar.", "decision"),
    ],
)
async def test_summary_numbers_and_decisions(review, text, problem):
    assert await guardrails.check_summary(text, FACTS) == problem


async def test_blocked_summary_is_replaced_and_only_the_guardrail_is_recorded(review, monkeypatch):
    async def summarize(_):
        return claude_demo.CaseSummary(headline="Confianza del 12 %.", findings=[], to_check=[])

    monkeypatch.setattr(claude_demo, "summarize_case", summarize)
    request = StartRequest(prospect_name="Juan Perez", document_id="1712345678", product="cuenta_ahorros")
    case = Case(request=request, escalations=["risk:high_risk"])
    await summary.ensure(case)
    assert case.summary.source == "code"
    assert case.history[0].detail == {"reason": "hallucination"}
    assert "12 %" not in case.model_dump_json()
