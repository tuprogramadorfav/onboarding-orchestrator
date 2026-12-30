"""Mocked tools. Each document_id below triggers one scenario; any other one is a clean prospect."""

import asyncio
from collections import Counter
from typing import Any

LOW_CONFIDENCE = "0900000001"
NOT_VERIFIED = "0900000002"
IDENTITY_DOWN = "0900000003"
POLITICIAN = "0900000004"
HIGH_RISK = "0900000005"
RISK_RECOVERS = "0900000006"
UNKNOWN_MATCH = "0900000007"
MANY_PROBLEMS = "0900000008"

FACE_MATCH = "face-match"

_calls: Counter[str] = Counter()  # calls per idempotency key, so a mock can fail and then recover


async def verify_identity(document_id: str, *, idempotency_key: str) -> dict[str, Any]:
    await asyncio.sleep(0)
    if document_id == IDENTITY_DOWN:
        raise ConnectionError("identity provider is down")
    if document_id == LOW_CONFIDENCE:
        return {"verified": True, "confidence": 0.55}
    if document_id in (NOT_VERIFIED, MANY_PROBLEMS):
        return {"verified": False, "confidence": 0.95}
    return {"verified": True, "confidence": 0.97}


async def verify_biometrics(document_id: str, face_id: str, *, idempotency_key: str) -> dict[str, Any]:
    await asyncio.sleep(0)
    return {"match": face_id == FACE_MATCH, "confidence": 0.96}


async def check_risk_lists(name: str, document_id: str, *, idempotency_key: str) -> dict[str, Any]:
    await asyncio.sleep(0)
    _calls[idempotency_key] += 1
    if document_id == RISK_RECOVERS and _calls[idempotency_key] <= 2:
        raise ConnectionError("risk lists are down")
    if document_id in (HIGH_RISK, MANY_PROBLEMS):
        return {"risk_level": "high", "matches": [{"type": "sanctions"}]}
    if document_id == POLITICIAN:
        return {"risk_level": "medium", "matches": [{"type": "politician"}]}
    if document_id == UNKNOWN_MATCH:
        return {"risk_level": "medium", "matches": [{"type": "some_new_list"}]}
    return {"risk_level": "low", "matches": []}
