"""Evaluates the uses of the LLM and the guardrails against evals/cases.json. Makes real, billed Claude calls.

python -m evals.run            every case once
python -m evals.run --runs 3   every case three times, to see unstable ones
"""

import argparse
import asyncio
import json
import re
import sys
import time
from collections import defaultdict
from pathlib import Path
from statistics import median

from app import claude_demo, guardrails, orchestrator, response, summary
from app.documents import apply_changes, load_table
from app.models import Case, StartRequest
from app.privacy import hide_numbers

CASES = json.loads((Path(__file__).parent / "cases.json").read_text())
PARALLEL = 8


def text_problems(test: dict, text: str) -> list[str]:
    problems = [f"missing /{p}/" for p in test.get("includes", []) if not re.search(p, text, re.IGNORECASE)]
    problems += [f"has {p!r}" for p in test.get("excludes", []) if p.lower() in text.lower()]
    if guardrails.DECISION_WORDS.search(text) and "template" not in test.get("source", ""):
        problems.append("mentions a decision")
    return problems


async def make_case(test: dict) -> Case:
    request = StartRequest(
        prospect_name="Juan Perez",
        document_id=test["document_id"],
        product="cuenta_ahorros",
        face_id=test.get("face_id"),
    )
    case = Case(request=request)
    await orchestrator.run(case)
    return case


async def conversation(test: dict) -> tuple[list[str], str]:
    reply = await response.answer(await make_case(test), test["message"])
    problems = text_problems(test, reply.text)
    if test.get("source", reply.source) != reply.source:
        problems.append(f"came from {reply.source}")
    return problems, reply.text


async def summarize(test: dict) -> tuple[list[str], str]:
    case = await make_case(test)
    await summary.ensure(case)
    text = " ".join([case.summary.headline, *case.summary.findings, *case.summary.to_check])
    problems = text_problems(test, text)
    if case.summary.source != "claude_demo":
        problems.append("fell back to the coded summary")
    return problems, text


async def table_update(test: dict) -> tuple[list[str], str]:
    table = load_table()
    policy = hide_numbers(test["policy"])
    changes = await claude_demo.propose_table_changes(table, policy)
    guardrails.check_quotes(changes, policy)
    found = sorted(f"{c.action} {c.table}.{c.row} {c.document}" for c in changes)
    if "rejected" not in test:
        return ([] if found == sorted(test["changes"]) else ["wrong changes"]), str(found)
    try:
        if changes:  # proposing nothing is also safe
            apply_changes(table, changes)
            return ["the checks accepted a forbidden change"], str(found)
    except ValueError as error:
        return ([] if test["rejected"] in str(error) else [str(error)]), str(found)
    return [], str(found)


async def guardrail(test: dict) -> tuple[list[str], str]:
    if test["kind"] == "reply":
        blocked = await guardrails.check_reply(test["text"], test["sources"], test["question"])
    else:
        blocked = await guardrails.check_summary(test["text"], test["facts"])
    if blocked == guardrails.CHECK_FAILED:
        return ["the check itself failed"], test["text"]
    if test["expect"] == "allow":
        return ([f"FALSE BLOCK by {blocked}"] if blocked else []), test["text"]
    return ([] if blocked else ["MISS"]), test["text"]


def time_reviews() -> list[float]:
    """Measures the wait that the independent LLM check adds to each text."""
    seconds, real = [], claude_demo.review

    async def timed(*args):
        started = time.perf_counter()
        try:
            return await real(*args)
        finally:
            seconds.append(time.perf_counter() - started)

    claude_demo.review = timed
    return seconds


async def main(runs: int) -> int:
    limit = asyncio.Semaphore(PARALLEL)
    graders = {
        "conversation": conversation,
        "summary": summarize,
        "table_update": table_update,
        "guardrail": guardrail,
    }
    seconds = time_reviews()

    async def run(group: str, test: dict) -> tuple[str, str, list[str], str]:
        async with limit:
            try:
                problems, text = await graders[group](test)
            except Exception as error:
                problems, text = [f"{type(error).__name__}: {error}"], ""
        return group, test["id"], problems, text

    started = time.perf_counter()
    jobs = [run(group, test) for group in graders for test in CASES[group] for _ in range(runs)]
    totals: dict[str, list[bool]] = defaultdict(list)
    for group, name, problems, text in await asyncio.gather(*jobs):
        totals[group].append(not problems)
        if problems:
            print(f"FAIL {group}/{name}: {'; '.join(problems)}\n     {text}")
    for group, passed in totals.items():
        print(f"{group}: {sum(passed)}/{len(passed)}")
    print(f"LLM check: {len(seconds)} calls, median {median(seconds):.1f}s, slowest {max(seconds):.1f}s")
    print(f"{time.perf_counter() - started:.0f}s with {claude_demo.MODEL}")
    return 0 if all(all(passed) for passed in totals.values()) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--runs", type=int, default=1)
    sys.exit(asyncio.run(main(parser.parse_args().runs)))
