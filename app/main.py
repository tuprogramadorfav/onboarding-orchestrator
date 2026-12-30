"""HTTP API. Cases live in memory because this is a mockup: a restart clears them."""

import logging
import os
import secrets
from pathlib import Path
from typing import Annotated

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import orchestrator, response, summary
from app.demo import PROSPECTS
from app.models import Case, MessageRequest, Reply, StartRequest, State

logging.basicConfig(level=logging.INFO)

STATIC = Path(__file__).parent / "static"


def check_password(credentials: Annotated[HTTPBasicCredentials, Depends(HTTPBasic())]) -> None:
    """One shared demo password for both screens. A real system needs separate client and staff logins."""
    expected = os.environ.get("DEMO_PASSWORD")
    if not expected:
        raise HTTPException(503, "Set DEMO_PASSWORD to use the demo")
    if not secrets.compare_digest(credentials.password.encode(), expected.encode()):
        raise HTTPException(401, "Wrong password", headers={"WWW-Authenticate": "Basic"})


app = FastAPI(
    dependencies=[Depends(check_password)],
    title="Onboarding orchestrator",
    description=(
        "State machine that coordinates four agents. All tools are mocked. "
        "**Claude is used for demonstration purposes only**: prospect questions and analyst summaries."
    ),
)

app.mount("/static", StaticFiles(directory=STATIC))  # styles and scripts only, nothing private

cases: dict[str, Case] = {}
cases_by_key: dict[str, Case] = {}


class CaseView(BaseModel):
    """What a prospect may see: no checks, risk matches or escalation reasons."""

    case_id: str
    state: State
    message: str
    required_documents: list[str]


def find(case_id: str) -> Case:
    if case_id not in cases:
        raise HTTPException(404, "Case not found")
    return cases[case_id]


@app.post("/api/v1/onboarding/start", status_code=201)
async def start(
    request: StartRequest,
    http_response: Response,
    background: BackgroundTasks,
    idempotency_key: Annotated[str | None, Header(min_length=1, max_length=200)] = None,
) -> CaseView:
    case = cases_by_key.get(idempotency_key) if idempotency_key else None
    if case is None:
        case = Case(request=request)
        cases[case.id] = case
        if idempotency_key:
            cases_by_key[idempotency_key] = case
    elif case.request != request:
        raise HTTPException(409, "This Idempotency-Key was already used with a different request")
    else:
        http_response.status_code = 200

    async with case.lock:  # a repeated request waits for the first one, then returns its result
        await orchestrator.run(case)
    if case.state is State.ESCALATED:
        background.add_task(summary.ensure, case)  # after the reply, so the prospect never waits for it
    return CaseView(
        case_id=case.id,
        state=case.state,
        message=case.reply.text,
        required_documents=case.required_documents,
    )


@app.post("/api/v1/onboarding/{case_id}/messages")
async def message(case_id: str, request: MessageRequest) -> Reply:
    case = find(case_id)
    async with case.lock:
        return await response.answer(case, request.message)


@app.get("/api/v1/internal/onboarding")
async def internal_cases() -> list[Case]:
    """Every case for bank staff, newest first, reasons and history included."""
    return list(reversed(cases.values()))


@app.get("/api/v1/internal/onboarding/{case_id}")
async def internal_case(case_id: str) -> Case:
    """One case for bank staff. An escalated case always comes with its summary."""
    case = find(case_id)
    if case.state is State.ESCALATED:
        await summary.ensure(case)
    return case


@app.get("/api/v1/demo/prospects")
async def demo_prospects() -> list[dict]:
    return PROSPECTS


@app.get("/", include_in_schema=False)
async def client_screen() -> FileResponse:
    return FileResponse(STATIC / "client.html")


@app.get("/analyst", include_in_schema=False)
async def analyst_screen() -> FileResponse:
    return FileResponse(STATIC / "analyst.html")
