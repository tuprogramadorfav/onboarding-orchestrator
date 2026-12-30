# Onboarding orchestrator

An orchestrator that takes a bank prospect through onboarding by coordinating four agents. It is a state machine: code decides every transition, and a person makes the final decision on each application.

> Status: version 2, for demonstration, running on AWS Lightsail. All tools and prospects are made up, and cases live in memory.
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

## Screens

- **Client:** a form with 10 made-up scenarios, the reply, and a chat for questions.
- **Analyst:** the list of cases and, for each one, the summary, documents, conversation and full history.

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

The full decision table is in [`diagrams/orchestrator-states.drawio`](diagrams/orchestrator-states.drawio).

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
- **Documents table:** required documents come from a coded table. The LLM only proposes updates. Each one must quote the policy word for word, then code checks it and a person approves it.
- **Limited LLM:** it can only look up required documents and approved internal information. It never tells a prospect they are approved or denied.
- **No personal data to the LLM:** code hides names, ID numbers, phones and emails before any text leaves the app ([`app/privacy.py`](app/privacy.py)). Staff still see the original conversation.
- **Guardrails on every LLM text** ([`app/guardrails.py`](app/guardrails.py)): code first, then a second, independent LLM check. They block invented facts, any decision or prediction, and internal information. If a check fails, the prospect gets a fixed reply and the question goes to a person; the analyst gets a summary written by code.
- **Analyst summary:** when a case escalates, the LLM summarizes the check results for the analyst, and it never suggests a decision. If it fails, code writes a plain summary.

## Where the LLM is used

| Use | What it writes | Who has the last word |
|---|---|---|
| Client conversation | Answers when no template fits | Guardrails, or a fixed reply |
| Analyst summary | What happened and what to check | The analyst |
| Documents table | Proposed changes, outside of requests | A person who approves them |

No LLM takes part in identity, risk or state decisions.

## Tests and evals

- **Tests:** 91, with no network calls. They cover the states, retries, idempotency, personal data and guardrails.
- **Evals:** 58 cases with real Claude calls: 19 for the conversation, 9 for summaries, 6 for table updates and 24 for the guardrails, which include harmless texts to catch false blocks. All passed on the last run.

The evals are few and written by us, so they show that the design works, not that it is ready for real clients.

## Deployment

One container ([`Dockerfile`](Dockerfile)) on AWS Lightsail in `us-east-2`, with HTTPS and one shared password. It must stay at one instance, because cases live in memory, and each deployment clears them. The image is tested locally and deployed by hand; there is no CI/CD pipeline in this demo.

## Before real use

- Separate logins for clients and staff. The demo has one shared password.
- A database, so cases survive a restart and more than one server can run.
- Real identity, biometrics and risk providers, and the bank's own document rules.
- A dedicated personal data detector. The current rules can miss another person's name typed in lowercase.
- A larger guardrail evaluation with real conversations. The second check is also an LLM, so it can still miss something.

## Future: letting an LLM take the decision

**Not built. This is a plan.** Today a person makes every decision, and the guardrails block any LLM text that suggests one. The LLM would earn each step with evidence, and the bank would agree on the limits before each step starts.

### Rollout

| Step | What happens | Who decides | To move on |
|---|---|---|---|
| 1. Save analyst decisions | Store each decision, its reason, the facts seen and the policy version. The app does not record these yet | Analyst | Enough cases of every type and group. Two analysts review a sample separately, to measure how often people agree |
| 2. Shadow | The LLM decides on the same cases in silence. Analysts do not see its answer, so it cannot influence them | Analyst | Agreement close to that between two analysts, serious errors under the limit, fairness limits met |
| 3. Canary | The LLM decides a very small share of simple, low-risk cases. A person reviews all of them at first, then a sample | LLM, for that share only | No limit crossed during the agreed period |
| 4. A/B test | Similar cases are assigned at random to the LLM or to the analyst process | Both | Quality and fairness as good or better, not only faster |
| 5. Gradual increase | The share grows in steps, with the same checks at every step | LLM within its limits | Reviewed at each step |

These rules apply at every step:

- **Start with approvals only.** The LLM can approve or escalate. Every denial is made by a person, who can explain it.
- **Some cases always go to a person:** sanctions, high risk, politicians, failed checks and low confidence.
- **Every decision can be explained:** facts used, reason, and versions of the model, prompt and policy.
- **Clients can ask for a person** to review an automated decision. Legal and compliance approve the process first.

### Rollback

- **One switch** sends every new case back to analysts at once, without a deployment. Analysts keep enough capacity to take them.
- **Automatic stop** if errors, disagreement, fairness gaps or unanswered calls cross their limit.
- **Versions stay together:** model, prompt and policy are released and rolled back as one.
- **Past decisions are reviewed:** each one records its version, so the affected cases can be found and checked by a person. Rolling back only protects new cases.
- **Practice it** before the canary starts.

### Fairness

This is the hardest part, and it can stop the rollout at any step.

**Removing sensitive data is not enough.** Other data can reveal it. These are proxy variables: a neighborhood can point to income or ethnicity, and a name to gender or origin. Product, occupation, or the way someone writes can do the same.

**History can be unfair.** Past analyst decisions may hold bias, and an LLM that copies them repeats it at scale. Agreeing with analysts is therefore not proof of being right:

- Review past decisions by group before using them as examples or as the reference.
- Have a diverse panel decide a sample again from the written policy, without seeing the original decision.
- Remember what is missing: we never learn how denied clients would have turned out.

**Sensitive data stays out of the model, but is needed for the audit.** Without it, nobody can see whether a group is treated worse.

| | Decision model | Fairness audit |
|---|---|---|
| Check results, documents, policy | Yes | Yes |
| Name, location, socioeconomic status, gender, age, ethnicity | **No** | Yes, where the law allows it |
| Where it lives | Decision system | Separate store, with restricted and logged access |

The audit team is separate from the team that builds the model. Collecting this data needs a clear purpose, a legal basis and a deletion date.

**Measure by group, never only the average**, and compare the LLM with the analysts on each measure:

| Measure | Question it answers |
|---|---|
| Approval rate | Is one group approved less often? |
| Wrong denials and wrong approvals | Does one group suffer more mistakes? |
| Escalation rate and waiting time | Is one group sent to manual review more, or made to wait longer? |
| Identity and biometrics failures | Do the checks before the decision already fail more for one group? |
| Changed on appeal | Whose decisions are corrected most often? |

- **Combine groups**, such as location and income together, because a problem can hide in each one alone. Small groups need more data before drawing conclusions.
- **Swap test:** change only the name or the neighborhood in the same case. The decision must not change.
- **Proxy test:** try to predict the sensitive group from the data the model receives. If that works, find which data reveals it, and remove it or justify it.
- **Choose the measures first.** Fairness measures can conflict, so the bank, compliance and people from affected groups choose which ones matter before seeing results.
- **Keep measuring after launch**, since clients, policies and models change. If a gap crosses its limit, roll back and find the cause.
