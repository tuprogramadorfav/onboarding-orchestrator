"""The words of the domain: states, answers, decisions and the case they act on."""

import asyncio
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class State(StrEnum):
    RECEIVED = "RECEIVED"
    RUNNING_CHECKS = "RUNNING_CHECKS"
    PREPARING_DOCUMENTS = "PREPARING_DOCUMENTS"
    RESPONDING = "RESPONDING"
    COMPLETED = "COMPLETED"  # the automated steps finished, NOT "approved"
    ESCALATED = "ESCALATED"  # a person takes over


class Decision(StrEnum):
    PASS = "PASS"
    ESCALATE = "ESCALATE"


class Agent(StrEnum):
    IDENTITY = "identity"
    BIOMETRICS = "biometrics"  # second step of the identity agent
    RISK = "risk"
    DOCUMENTS = "documents"


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class StartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prospect_name: Text
    document_id: Annotated[str, StringConstraints(pattern=r"^[0-9]{10}$")]
    product: Text
    face_id: Text | None = None


class MessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class Reply(BaseModel):
    text: str
    source: str  # "template" or "claude_demo"
    needs_person: bool = False


class Summary(BaseModel):
    """What an analyst reads first on an escalated case."""

    headline: str
    findings: list[str]
    to_check: list[str]
    source: str  # "code" or "claude_demo"


class Event(BaseModel):
    """One line of a case's history. Never holds names, document numbers or messages."""

    at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    kind: str
    detail: dict[str, Any]


class Case(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: str = Field(default_factory=lambda: str(uuid4()))
    request: StartRequest
    state: State = State.RECEIVED
    escalations: list[str] = []
    risk_matches: list[dict[str, Any]] = []
    required_documents: list[str] = []
    documents_version: int | None = None
    reply: Reply | None = None
    needs_person: bool = False
    conversation: list[dict[str, str]] = []
    summary: Summary | None = None
    history: list[Event] = []

    # Working data, left out of API responses.
    tool_results: dict[str, Any] = Field(default={}, exclude=True)
    lock: asyncio.Lock = Field(default_factory=asyncio.Lock, exclude=True)
    summary_lock: asyncio.Lock = Field(default_factory=asyncio.Lock, exclude=True)

    def record(self, kind: str, **detail: Any) -> None:
        self.history.append(Event(kind=kind, detail=detail))
