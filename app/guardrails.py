"""Checks on every LLM text before anyone sees it: code first, then an independent LLM check.

Each check returns the name of the guardrail that blocked the text, or None. If a check breaks, it blocks.
"""

import json
import logging
import re
from typing import Any

from app import claude_demo
from app.documents import Change, load_table

log = logging.getLogger("onboarding.guardrails")

HALLUCINATION = "hallucination"
DECISION = "decision"
INTERNAL = "internal_information"
CHECK_FAILED = "check_failed"

# Decision words in Spanish and English. In a prospect's question they select a template instead of the LLM.
DECISION_WORDS = re.compile(
    r"\b(pre)?(aprob|aprueb|rechaz|deneg|denieg|negad|negar|aceptad|acept[oó]\b|approv|den(y|ied|ial)|"
    r"reject|declined|accepted|felicit|congrat)",
    re.IGNORECASE,
)
# Internal details that a reply to a prospect must never mention.
INTERNAL_WORDS = re.compile(
    r"\b(riesgo|risk|pol[ií]ticamente|politically|pep\b|sanci[oó]n|sanction|biom[eé]tr|escalad|escalat|coincidencia|"
    r"listas? (de control|negra|restrictiva)|watch ?list|blacklist|system prompt|prompt\b|"
    r"prepare_documentation|get_internal_info|verify_\w+|check_risk\w*|needs_person|"
    r"running_checks|preparing_documents|responding\b)",
    re.IGNORECASE,
)

_TIME = re.compile(
    r"\b(\d{1,2})(?::(\d{2}))?\s*(a\.?\s?m\b|p\.?\s?m\b|de la (?:mañana|tarde|noche)|in the (?:morning|afternoon))"
    r"|\b(\d{1,2}):(\d{2})\b",
    re.IGNORECASE,
)
_LIST_NUMBER = re.compile(r"^\s*\d{1,2}[.)]\s", re.MULTILINE)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


def _numbers(text: str) -> tuple[set[int], set[float]]:
    """Times as minutes of the day, so 16:00 equals 4 p.m., and every other number."""
    times = set()
    for hour, minute, half, plain_hour, plain_minute in _TIME.findall(text):
        value = int(hour or plain_hour) % 24
        if half.lower().startswith(("p", "de la tarde", "de la noche", "in the afternoon")) and value < 12:
            value += 12
        times.add(value * 60 + int(minute or plain_minute or 0))
    rest = _LIST_NUMBER.sub("", _TIME.sub(" ", text))
    return times, {round(float(number.replace(",", ".")), 4) for number in _NUMBER.findall(rest)}


def _invents_numbers(text: str, source: str, also_allowed: set[float]) -> bool:
    times, numbers = _numbers(text)
    source_times, source_numbers = _numbers(source)
    hours = {float(time // 60) for time in source_times}  # "de 9 a 16"
    return not (times <= source_times and numbers <= source_numbers | hours | also_allowed)


async def _review(kind: str, text: str, source: str, question: str = "") -> str | None:
    try:
        review = await claude_demo.review(kind, text, source, question)
    except Exception as error:
        log.warning("review_error=%s", type(error).__name__)
        return CHECK_FAILED
    if review.makes_decision is not False:
        return DECISION
    if kind == "reply" and review.reveals_internal is not False:  # staff may see check results
        return INTERNAL
    return None if review.grounded is True else HALLUCINATION


async def check_reply(text: str, sources: list[str], question: str) -> str | None:
    """`sources` are the exact tool results the LLM used. `question` must already have personal data hidden."""
    if DECISION_WORDS.search(text):
        return DECISION
    if INTERNAL_WORDS.search(text):
        return INTERNAL
    source = "\n".join(sources)
    names = [name.casefold() for name in load_table().documents.values()]
    invented = any(name in text.casefold() and name not in source.casefold() for name in names)
    returned = float(sum(name in source.casefold() for name in names))  # "estos 2 documentos"
    if not sources or invented or _invents_numbers(text, source, {returned}):
        return HALLUCINATION
    return await _review("reply", text, source, question)


async def check_summary(text: str, facts: dict[str, Any]) -> str | None:
    if DECISION_WORDS.search(text):
        return DECISION
    source = json.dumps(facts, ensure_ascii=False)
    percentages = {round(number * 100, 4) for number in _numbers(source)[1] if number <= 1}  # 0.95 is 95 %
    if _invents_numbers(text, source, percentages):
        return HALLUCINATION
    return await _review("summary", text, source)


def check_quotes(changes: list[Change], policy: str) -> None:
    """Each proposed table change must quote the policy word for word, or ValueError is raised."""
    source = " ".join(policy.split())
    for change in changes:
        quote = " ".join(change.quote.split())
        if len(quote) < 10 or quote not in source:
            raise ValueError(f"the quote for {change.document} is not in the policy")
