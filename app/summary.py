"""Summary of an escalated case for the analyst. It informs a person: it never decides or changes the case."""

import logging
import re
from typing import Any

from app import claude_demo, guardrails
from app.agents import MIN_CONFIDENCE
from app.documents import load_table
from app.models import Case, Summary

log = logging.getLogger("onboarding.summary")

REASONS = {
    "identity:not_verified": "La identidad no fue verificada.",
    "identity:no_answer": "La verificación de identidad no respondió.",
    "biometrics:biometric_no_match": "La identidad tuvo confianza baja y la biometría no coincidió.",
    "biometrics:no_answer": "La identidad tuvo confianza baja y la biometría no respondió.",
    "biometrics:no_face_id": "La identidad tuvo confianza baja y no se envió una foto para la biometría.",
    "risk:high_risk": "Las listas de riesgo devolvieron un nivel alto.",
    "risk:no_answer": "La consulta de listas de riesgo no respondió.",
    "documents:no_docs_found": "No hay una regla de documentos para este producto o tipo de coincidencia.",
    "documents:no_answer": "La preparación de documentos no respondió.",
}


def facts(case: Case) -> dict[str, Any]:
    """What the LLM may see: only known values, never free text that could hold personal data."""
    results = {key.split(":")[1]: result.model_dump() for key, result in case.tool_results.items()}
    if risk := results.get("check_risk_lists"):
        # A real provider's match can hold names or numbers, so only its type is kept.
        types = [str(match.get("type", "")) for match in risk["matches"]]
        risk["matches"] = [type_ if re.fullmatch(r"[a-z_]{1,40}", type_) else "unknown" for type_ in types]
    found = {
        "product": case.request.product if case.request.product in load_table().products else "unknown",
        "escalation_reasons": [REASONS[reason] for reason in case.escalations],
        "check_results": results,
        "checks_without_answer": [r.split(":")[0] for r in case.escalations if r.endswith(":no_answer")],
        "minimum_confidence": MIN_CONFIDENCE,
    }
    if any(reason.startswith("biometrics:") for reason in case.escalations):
        found["photo_sent"] = case.request.face_id is not None  # a photo only matters after low confidence
    return found


def from_code(case: Case) -> Summary:
    return Summary(
        headline="El caso necesita la revisión de una persona.",
        findings=[REASONS[reason] for reason in case.escalations],
        to_check=["Revisa el historial del caso."],
        source="code",
    )


async def ensure(case: Case) -> None:
    """Writes the summary once. If the LLM fails or a guardrail blocks it, code writes a plain one."""
    async with case.summary_lock:
        if case.summary:
            return
        try:
            seen = facts(case)
            written = await claude_demo.summarize_case(seen)
            text = "\n".join([written.headline, *written.findings, *written.to_check])
            problem = await guardrails.check_summary(text, seen)
            if problem:
                case.record("llm_summary_not_used", reason=problem)
                case.summary = from_code(case)
            else:
                case.summary = Summary(**written.model_dump(), source="claude_demo")
        except Exception as error:  # the analyst must always get a summary
            log.warning("case=%s summary_error=%s", case.id, type(error).__name__)
            case.summary = from_code(case)
        case.record("summary", source=case.summary.source)
