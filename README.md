# Onboarding orchestrator

An orchestrator that takes a bank prospect through onboarding by coordinating four agents. It is a state machine: code decides every transition, and a person makes the final decision on each application.

> Status: first version, for demonstration. All tools and prospects are made up, and cases live in memory.
>
> **Claude is used for demonstration purposes only.** Every LLM call is in [`app/claude_demo.py`](app/claude_demo.py), so another provider can replace it.

## Run it

Needs [uv](https://docs.astral.sh/uv/).

```bash
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
DEMO_PASSWORD=choose-one uv run uvicorn app.main:app --reload
```

Any user name works with that password:

- Client screen: http://localhost:8000
- Analyst screen: http://localhost:8000/analyst
- API docs: http://localhost:8000/docs

```bash
uv run pytest                                                      # free, never calls Claude
uv run python -m evals.run                                         # real Claude calls, billed
uv run python -m app.update_documents propose policy.txt new.json  # Claude proposes, code checks
uv run python -m app.update_documents approve new.json             # a person approves
```

## Endpoints

| Endpoint | For |
|---|---|
| `POST /api/v1/onboarding/start` | Start a case. An optional `Idempotency-Key` header makes repeats safe |
| `POST /api/v1/onboarding/{case_id}/messages` | Questions from the prospect |
| `GET /api/v1/internal/onboarding` and `/{case_id}` | Bank staff: reasons, history and summary |

```json
{
  "prospect_name": "Juan Perez",
  "document_id": "1712345678",
  "product": "cuenta_ahorros",
  "face_id": "face-match"
}
```

`face_id` is optional and mocked. It is only used when identity confidence is low; without it, that case escalates.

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
- **No personal data to the LLM:** code hides names, ID numbers, phones and emails before any text leaves the app ([`app/privacy.py`](app/privacy.py)). Staff still see the original conversation.
- **Guardrails on every LLM text** ([`app/guardrails.py`](app/guardrails.py)): code first, then a second, independent LLM check. They block invented facts, any decision or prediction, and internal information. If a check fails, the prospect gets a fixed reply and the question goes to a person; the analyst gets a summary written by code.
- **Table updates:** each proposed change must quote the policy word for word.
- **Analyst summary:** when a case escalates, the LLM summarizes the check results for the analyst, and it never suggests a decision. If it fails, code writes a plain summary.

## Before real use

- Separate logins for clients and staff. The demo has one shared password.
- A database, so cases survive a restart and more than one server can run.
- Real identity, biometrics and risk providers, and the bank's own document rules.
- A dedicated personal data detector. The current rules can miss another person's name typed in lowercase.
- A larger guardrail evaluation with real conversations. The second check is also an LLM, so it can still miss something.
