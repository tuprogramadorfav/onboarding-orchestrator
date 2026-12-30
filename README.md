# Onboarding orchestrator

An orchestrator that takes a bank prospect through onboarding by coordinating four agents. It is a state machine: code decides every transition, and a person makes the final decision on each application.

> Status: design stage. Nothing is implemented yet, and all agent tools will be mocked at first.

## Endpoint

`POST /api/v1/onboarding/start`

```json
{
  "prospect_name": "Juan Perez",
  "document_id": "1712345678",
  "product": "cuenta_ahorros"
}
```

A mocked `face_id` will also be needed for the biometrics check.

## States

```mermaid
stateDiagram-v2
    [*] --> RECEIVED
    RECEIVED --> RUNNING_CHECKS: valid request
    RUNNING_CHECKS --> PREPARING_DOCUMENTS: identity and risk pass
    RUNNING_CHECKS --> RESPONDING: any check escalates
    PREPARING_DOCUMENTS --> RESPONDING: documents ready, or escalated
    RESPONDING --> COMPLETED: no escalation
    RESPONDING --> ESCALATED: has escalation
    COMPLETED --> [*]
    ESCALATED --> [*]
```

`COMPLETED` means the automated steps finished. It does not mean the application was approved.

## Agents

| Agent | Uses | Tools | Escalates when |
|---|---|---|---|
| Identity | Code | `verify_identity(document_id)`, then `verify_biometrics(document_id, face_id)` if confidence is below 0.8 | Not verified, biometrics fail, or no answer |
| Risk | Code | `check_risk_lists(name, document_id)` | High risk, or no answer |
| Documents | Code + LLM | `prepare_documentation(product, client_data)` | No documents found, or no answer |
| Response | Code + LLM | Templates first, a limited LLM when none fits | Never: it falls back to a fixed template |

Identity and Risk run in parallel. Medium risk passes, but the type of match can require extra documents.

## Main rules

- **Retries:** up to 3 per tool call, only on a timeout or error. Every retry uses the same idempotency key.
- **Documents table:** required documents come from a coded table. The LLM only proposes updates, which code checks and a person approves.
- **Limited LLM:** it can only look up required documents and approved internal information. It never tells a prospect they are approved or denied.
