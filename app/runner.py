"""Runs a tool with retries and idempotency, and checks the shape of what it returns."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import BaseModel

from app.models import Case

log = logging.getLogger("onboarding.tools")

MAX_RETRIES = 3
TIMEOUT_SECONDS = 2.0
BACKOFF_SECONDS = 0.1


class NoAnswer(Exception):
    """The tool still failed after every retry."""


async def run_tool[T: BaseModel](
    case: Case, tool: Callable[..., Awaitable[dict[str, Any]]], result_type: type[T], *args: Any
) -> T:
    # Every retry sends the same key, so the provider does the work once.
    # Attempts are told apart by their number, which is only logged.
    name = getattr(tool, "__name__", "tool")
    key = f"{case.id}:{name}"
    if key in case.tool_results:
        return case.tool_results[key]

    for attempt in range(1, MAX_RETRIES + 2):
        try:
            async with asyncio.timeout(TIMEOUT_SECONDS):
                raw = await tool(*args, idempotency_key=key)
            result = result_type.model_validate(raw)
        except Exception as error:  # any failure means "no answer yet", never a pass
            outcome = type(error).__name__
        else:
            outcome = "ok"
        case.record("tool_call", tool=name, attempt=attempt, outcome=outcome)
        log.info("case=%s tool=%s attempt=%d outcome=%s", case.id, name, attempt, outcome)
        if outcome == "ok":
            case.tool_results[key] = result
            return result
        if attempt <= MAX_RETRIES:
            await asyncio.sleep(BACKOFF_SECONDS * 2 ** (attempt - 1))
    raise NoAnswer(name)
