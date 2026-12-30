"""Response agent: a template when one fits, the limited LLM when none does, and a check on every LLM reply."""

import logging
import re

from app import claude_demo, documents
from app.models import Case, Reply
from app.privacy import hide_personal_data

log = logging.getLogger("onboarding.response")

COMPLETED = (
    "Gracias. Terminamos la revisión inicial de tu solicitud. Para continuar necesitamos estos documentos:\n"
    "{documents}\nUna persona del banco revisará tu solicitud y tomará la decisión final."
)
ESCALATED = (
    "Gracias. Recibimos tu solicitud y una persona del banco la está revisando. "
    "Te contactaremos con los siguientes pasos."
)
PERSON_DECIDES = (
    "No puedo darte una decisión sobre tu solicitud. Esa decisión la toma una persona del banco, "
    "que te contactará cuando termine la revisión."
)
SAFE = "No puedo responder eso por aquí. Pasé tu pregunta a una persona del banco para que te ayude."

# Decision words in Spanish and English. In a question they select PERSON_DECIDES; in an LLM reply they block it.
DECISION_WORDS = re.compile(
    r"\b(pre)?(aprob|aprueb|rechaz|deneg|denieg|negad|negar|aceptad|acept[oó]\b|approv|den(y|ied|ial)|"
    r"reject|declined|accepted|felicit|congrat)",
    re.IGNORECASE,
)
# Internal details that an LLM reply must never mention.
INTERNAL_WORDS = re.compile(
    r"\b(riesgo|risk|pol[ií]ticamente|politically|pep\b|sanci[oó]n|sanction|biom[eé]tr|escalad|escalat|"
    r"listas? (de control|negra|restrictiva)|watch ?list|blacklist)",
    re.IGNORECASE,
)


def outcome(case: Case) -> Reply:
    if case.escalations:
        return Reply(text=ESCALATED, source="template", needs_person=True)
    listed = "\n".join(f"- {name}" for name in case.required_documents)
    return Reply(text=COMPLETED.format(documents=listed), source="template")


async def answer(case: Case, message: str) -> Reply:
    """Answers a prospect's question. It can flag the case for a person, but never changes its state."""
    reply = await _choose_reply(case, message)
    case.conversation += [{"role": "user", "content": message}, {"role": "assistant", "content": reply.text}]
    case.needs_person = case.needs_person or reply.needs_person
    case.record("reply", source=reply.source, needs_person=reply.needs_person)
    return reply


async def _choose_reply(case: Case, message: str) -> Reply:
    if DECISION_WORDS.search(message):
        return Reply(text=PERSON_DECIDES, source="template")

    async def documents_for_case() -> list[str]:
        if case.required_documents:
            return case.required_documents
        # Escalated: only the product's standard list, so the reply cannot hint at a risk match.
        result = await documents.prepare_documentation(
            case.request.product, {}, idempotency_key=f"{case.id}:standard_documents"
        )
        return result["documents"]

    # The prospect may type names or numbers. The saved conversation keeps them for staff; the LLM never does.
    history = [
        {**turn, "content": hide_personal_data(turn["content"], case.request)} if turn["role"] == "user" else turn
        for turn in case.conversation
    ]
    try:
        text = await claude_demo.answer_prospect(history, hide_personal_data(message, case.request), documents_for_case)
    except Exception as error:  # an LLM problem must never reach the prospect
        log.warning("case=%s llm_error=%s", case.id, type(error).__name__)
        text = None
    if text is None or DECISION_WORDS.search(text) or INTERNAL_WORDS.search(text):
        case.record("llm_reply_not_used", reason="no_usable_answer" if text is None else "blocked")
        return Reply(text=SAFE, source="template", needs_person=True)
    return Reply(text=text, source="claude_demo")
