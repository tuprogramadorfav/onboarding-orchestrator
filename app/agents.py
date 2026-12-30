"""Identity, risk and documents agents. Each one turns a tool result into a named answer. No LLM here."""

from typing import Any, Literal

from pydantic import BaseModel, Field

from app import documents, tools
from app.models import Agent, Case
from app.runner import NoAnswer, run_tool

MIN_CONFIDENCE = 0.8


class IdentityResult(BaseModel):
    verified: bool
    confidence: float = Field(ge=0, le=1)


class BiometricsResult(BaseModel):
    match: bool
    confidence: float = Field(ge=0, le=1)


class RiskResult(BaseModel):
    risk_level: Literal["low", "medium", "high"]
    matches: list[dict[str, Any]]


class DocumentsResult(BaseModel):
    documents: list[str]
    version: int


async def identity(case: Case) -> tuple[Agent, str]:
    try:
        result = await run_tool(case, tools.verify_identity, IdentityResult, case.request.document_id)
    except NoAnswer:
        return Agent.IDENTITY, "no_answer"
    if result.confidence < MIN_CONFIDENCE:
        case.record("answer", agent=Agent.IDENTITY, answer="low_confidence", decision="RUN_BIOMETRICS")
        return await _biometrics(case)
    return Agent.IDENTITY, "verified" if result.verified else "not_verified"


async def _biometrics(case: Case) -> tuple[Agent, str]:
    if case.request.face_id is None:
        return Agent.BIOMETRICS, "no_face_id"
    try:
        result = await run_tool(
            case, tools.verify_biometrics, BiometricsResult, case.request.document_id, case.request.face_id
        )
    except NoAnswer:
        return Agent.BIOMETRICS, "no_answer"
    matched = result.match and result.confidence >= MIN_CONFIDENCE
    return Agent.BIOMETRICS, "biometric_match" if matched else "biometric_no_match"


async def risk(case: Case) -> tuple[Agent, str]:
    request = case.request
    try:
        result = await run_tool(case, tools.check_risk_lists, RiskResult, request.prospect_name, request.document_id)
    except NoAnswer:
        return Agent.RISK, "no_answer"
    case.risk_matches = result.matches
    return Agent.RISK, f"{result.risk_level}_risk"


async def prepare_documents(case: Case) -> tuple[Agent, str]:
    client_data = {"matches": case.risk_matches}
    try:
        result = await run_tool(
            case, documents.prepare_documentation, DocumentsResult, case.request.product, client_data
        )
    except NoAnswer:
        return Agent.DOCUMENTS, "no_answer"
    case.required_documents = result.documents
    case.documents_version = result.version
    return Agent.DOCUMENTS, "docs_ready" if result.documents else "no_docs_found"
