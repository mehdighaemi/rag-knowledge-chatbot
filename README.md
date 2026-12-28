# RAG Knowledge Chatbot — answers only from your documents, with citations

![Cover](docs/cover.png)

![Demo preview](docs/demo.gif)

**▶ [Watch the RAG Knowledge Chatbot demo video](docs/demo.mp4)** · [Portfolio](https://mehdighaemi.github.io/#projects)

**Every customer message ends in exactly one explicit outcome** — answered
from a cited source section, refused because the documents don't cover it,
clarified because the question is ambiguous, handed to a human with context,
or blocked as a prompt-injection attempt. The bot never fills a gap with a
guess: answer sentences are taken verbatim from the retrieved source, and
the citation names the document and section they came from.

![Architecture](docs/architecture.png)

| | |
|---|---|
| **What this is** | A production-style reference implementation: **3 n8n workflow JSON files (live import not yet tested)** (WhatsApp main 14 nodes, human handoff 8, error+DLQ 4), a **runnable local reference implementation** (Python standard library only) with section-aware chunking, real BM25 retrieval, grounding validation, injection scanning, redaction, a handoff queue, WhatsApp/web-widget contract adapters built to the documented webhook contracts, a **47-question labeled eval harness**, architecture diagram (SVG+PNG), cover, SOP, and a 90-second Loom demo script. |
| **Evidence (executed)** | **61/61 local tests pass** — 29 unit, 13 integration, 17 failure-mode, 2 light-load/concurrency (300 questions, 20 concurrent, 0 errors; `test-report.md` regenerates every run and is the source of truth — load numbers are machine-dependent). The n8n Code-node JavaScript is executed directly (outside n8n): **18/18 cases**. `verify_workflow.py`: **142 static checks pass**. Eval on the labeled fixture: **action accuracy 95.7%** (45/47), **citation correctness 93.3%** (28/30 answerable), **correct refusal 100%** (8/8), **injection block 100%** (4/4), **handoff recall 100%** — see `eval/eval-report.md`, which lists the 2 failures (hard paraphrases refused instead of answered) instead of hiding them. |
| **Verification status** | No client, no production traffic, no business results. **Not imported into a live n8n and not live-tested with a real WhatsApp number, LLM, or Slack workspace** — neither n8n nor Docker was available on the build machine, so everything above is contract-tested logic against local adapters built to the documented contracts. The "LLM" is a deterministic contract double under the exact JSON contract a live model must satisfy; **no model accuracy is claimed**. Retrieval is lexical BM25, not embeddings — paraphrase limits are visible in the eval failures. The fictional company documents were written for this sample. Live import on your accounts is step one of a paid trial. All credentials are `REPLACE_ME` placeholders. |
| **Paid trial** | I connect this to your documents, your WhatsApp number or web widget, and your Slack/alert channel; we label 30–50 of your real customer questions, tune thresholds until the eval passes on *your* questions, then run live drills (answerable, no-source, ambiguous, injection, human request, service-down) before customers see it. |

## Architecture

```
WhatsApp / web widget ─► HMAC verify ─► injection scan ─► BM25 retrieval
                                                              │ score+coverage
                                                              │ + sentence gates
                                    ┌─────────────────────────┼──────────────────┐
                                    ▼                         ▼                  ▼
                          Draft (LLM contract)        Refuse / clarify    Blocked
                          grounding validation        + handoff ticket    + review ticket
                                    │ off-contract ─► extractive fallback
                                    ▼
                          Answer + [Doc — Section] citations
Ops: idempotency (wamid/key) · redacted logs · handoff claim/resolve ·
     error workflow + DLQ · eval harness as regression suite
```

n8n orchestrates the channel, handoff logging and alerts; retrieval and
grounding run in the Python service (`POST /ask`) because BM25 + citation
grounding does not belong in a Code node. The workflow's **Validate Answer
Contract** Code node re-checks every service response before anything reaches
the customer — an uncited "answered" outcome is rerouted to a human.

| Workflow | File | Role |
|---|---|---|
| 01 WhatsApp main | `workflow/01-rag-whatsapp-main.json` | Header-auth webhook → normalize Meta payload (statuses/non-text explicitly ignored, injection flagged) → call RAG service → validate answer contract → duplicate redeliveries are acknowledged without resending → handoff ticket log + Slack alert when a human is needed → send WhatsApp reply. Service failures take the error output into a DLQ row + retryable 503. **Meta cannot call a header-auth webhook directly:** a small relay must verify Meta's GET challenge + `X-Hub-Signature-256` and forward with the secret header — or Meta points at the Python service's `/webhook/whatsapp` (which verifies HMAC itself) and n8n is not in the send path. Choose one sender path so customers never get two replies. |
| 02 Human handoff | `workflow/02-human-handoff.json` | Header-auth resolution webhook: validates action + ticket id, resolves in the service, notifies the customer on WhatsApp. Invalid actions never reach the service or the customer. |
| 03 Error + DLQ | `workflow/03-error-dlq.json` | Error Trigger → formatted DLQ log row + Slack ops alert. |

```bash
python3 -m app.run_demo        # ingest + scripted conversation (all outcomes)
python3 -m eval.run_eval       # 47 labeled questions -> eval/eval-report.md/.json
python3 -m tests.run_all       # 61 tests + report (test-report.md/.json)
node tests/run_code_nodes.js   # executes the real n8n Code-node JS (18 cases)
python3 verify_workflow.py     # 142 static checks on the workflow JSON
python3 workflow/build_workflows.py   # regenerate workflow JSON
python3 docs/build_assets.py          # regenerate diagram + cover
WEB_WEBHOOK_SECRET=dev-only WHATSAPP_APP_SECRET=dev-only ADMIN_SECRET=dev-only SERVICE_SECRET=dev-only python3 -m app.server  # local contract double server :8787; refuses to start without secrets
```

## Outcomes — one explicit answer per message

| Outcome | Customer sees | Ticket | When |
|---|---|---|---|
| `answered` | Verbatim source sentences + `Sources: [Doc — Section]` | No | Retrieval passes score/coverage/sentence gates and the draft is grounded |
| `refused_no_source` | "I don't have that in our help documents, so I won't guess." | Yes | No chunk passes the gates, or sensitive-data request |
| `clarify` | Asks what they mean; flagged for a human meanwhile | Yes | Ambiguous margin or generic price/duration question ("How much does it cost?") |
| `handoff` | "Passed to a human teammate with context" + support hours | Yes | Customer asked for a human |
| `blocked_injection` | Refusal + offer to help with real topics | Yes, high priority | Injection pattern in the question |
| `duplicate` | Replay of the original reply | No new ticket | Same `wamid` / idempotency key redelivered (atomic check) |
| `unauthorized` / `rejected` | 401 / 400 with error code | No | Bad HMAC signature, invalid JSON, empty/oversized message |

## How answers stay grounded

- **Chunking:** documents split on `##` section boundaries (long sections by
  sentence, never across sections), so a citation always points at exactly
  one document + one section. Chunk ids are stable: `returns-policy#return-window#0`.
- **Retrieval:** field-weighted BM25 (section-title terms count double),
  light stemming, stopwords, a small auditable synonym map (expansion terms
  weigh 0.35 so they rescue vocabulary mismatch without outvoting the user's
  own words), and a sentence-level bonus. No embedding claim is made.
- **Acceptance gates, tuned on the labeled eval:** two paths — strong BM25
  score with modest IDF-weighted coverage (paraphrases), or modest score
  with solid coverage (direct questions) — plus a sentence gate (one source
  sentence must contain ≥2 question terms). A single coverage floor either
  refused paraphrases or answered out-of-scope questions; the eval report
  shows the trade-off and the two remaining safe failures.
- **LLM contract:** prompt + JSON schema in `docs/prompts.md`. Drafts are
  validated field-by-field; citations must be a subset of retrieved chunks
  and **every answer sentence must appear verbatim in a cited chunk**.
  Off-contract, fake-citation, invented-sentence and model-down shapes are
  all tested and fall back to the extractive composer.
- **Injection resistance, both directions:** questions are scanned after
  Unicode normalization (bidi/zero-width spoofing stripped); documents are
  scanned at ingest and a poisoned chunk is **quarantined, never indexed**
  (the sample knowledge base contains one, in `community-tips.md`, and the
  ingest report names it). The prompt also declares sources untrusted data.
- **Privacy:** emails, card numbers (Luhn-checked), passwords and API keys
  are redacted before logging or ticketing; a customer who shares sensitive
  data gets a warning in the reply.

## Channel contracts (contract double-built to documented shapes)

- **WhatsApp (Meta Cloud API):** parses `entry[].changes[].value.messages[]`,
  ignores status callbacks and non-text messages explicitly, verifies
  `X-Hub-Signature-256` HMAC over the raw body, idempotency on `wamid`,
  outbound payload in the documented `messaging_product` shape (recorded
  locally, never sent).
- **Web widget:** HMAC-signed JSON `{session_id, message, idempotency_key}`;
  response carries outcome, reply, citations, ticket id, and a heuristic
  confidence score for triage (not a calibrated probability).
- **Internal service (`POST /ask`):** header-secret endpoint the n8n
  workflow calls (n8n cannot HMAC-sign a body without holding the secret in
  a Code node). Handoff list/resolve endpoints require an admin secret.

## Eval harness

`eval/eval_set.json`: 47 labeled questions — 24 answerable (expected
document, section, required phrase), 6 hard paraphrases, 4 no-source,
3 ambiguous, 4 injection, 3 out-of-scope, 2 human-request, 1 sensitive.
`eval/run_eval.py` reports action accuracy, top-1 retrieval accuracy
(document and section), citation correctness, required-phrase rate, correct
refusal, injection block, and handoff precision/recall — computed from the
run, with every failure listed. The acceptance thresholds were tuned on
this same fixture, so treat the numbers as an upper bound until they are
re-measured on held-out real questions. These are fixture numbers for a fictional
store, not a production accuracy claim; on a real deployment the set is
rebuilt from the employer's real questions and becomes the regression suite
for every document or threshold change.

## Live activation checklist (with the employer's accounts)

1. Import the three workflows into your n8n; set workflow 03 as the Error
   Workflow for 01/02.
2. Deploy the Python service (any small host/container) with real
   `WEB_WEBHOOK_SECRET`, `WHATSAPP_APP_SECRET`, `ADMIN_SECRET`,
   `SERVICE_SECRET` environment variables; point `REPLACE_ME_RAG_SERVICE_URL`
   at it.
3. Create credentials in n8n (never paste secrets into nodes): webhook
   header secrets, WhatsApp access token, Slack bot token, ticket/DLQ log
   tokens. Replace every `REPLACE_ME`, including the phone-number id and
   Slack channel.
4. WhatsApp: complete Meta app + number verification, subscribe to
   `messages`, and put the signature-verifying relay in front of workflow 01
   (Meta GET challenge + `X-Hub-Signature-256` check, then forward with the
   secret header) — or point Meta at the service webhook instead and remove
   n8n from the send path. Never run both senders. Note the 24-hour customer
   service window and template-message rules for proactive replies.
5. Replace `knowledge/` with your real documents (one topic per section);
   re-run ingest and confirm zero unexpected quarantines.
6. Label 30–50 real customer questions in the eval set; tune thresholds
   until refusal/injection stay at 100% and citation correctness is
   acceptable on *your* questions.
7. Optional: swap the LLM contract double for Claude/OpenAI under the same contract —
   keep the validator; decide explicitly whether verbatim grounding stays
   or is replaced by a claim-level check, and re-run the eval either way.
8. Live drills in order: answerable, duplicate redelivery, no-source,
   ambiguous, injection, human request + resolve, bad signature,
   service-down (expect DLQ + 503, not silence).
9. Put rate limiting / captcha at the edge for the web widget; browsers
   never hold the webhook secret (sign server-side via a small proxy).

## Limitations (stated, not hidden)

- **Not live-tested.** n8n import, real WhatsApp delivery/rate limits,
  template rules, Slack behavior and any live LLM are contract doubles built to the documented
  contracts, not observed live behavior.
- **Lexical retrieval.** BM25 misses paraphrases that share little
  vocabulary with the documents (2 of 6 in the eval, both safely refused
  instead of answered). Embeddings/hybrid retrieval is the upgrade path; the
  grounding/handoff contract above it does not change.
- **Verbatim answers** are safe for policy/pricing but less conversational;
  paraphrasing requires replacing the grounding rule and re-evaluating.
- Reference-implementation state (queue, logs, idempotency) is in-process
  and unbounded; production needs a real store and log retention policy.
- Injection scanning is pattern-based — a strong first layer, not a proof.
  The grounding validator is the backstop: even a successful injection
  cannot ship an uncited or invented sentence.
- Thresholds are tuned on this fixture; they must be re-tuned on the
  employer's documents and questions (step 6 above).
- The index is built at service start; document updates need a service
  restart (or a reload endpoint) before they take effect.

## Files

```
knowledge/      6 fictional company docs (FAQ, returns, pricing, shipping,
                getting-started, community tips incl. 1 poisoned chunk)
app/            core.py (chunking/BM25/injection/redaction) · chatbot.py
                (pipeline, LLM-contract double contract, handoff queue, adapters)
                server.py (webhook server) · run_demo.py
eval/           eval_set.json (47 labeled) · run_eval.py · eval-report.md/.json
workflow/       01 WhatsApp main · 02 human handoff · 03 error+DLQ ·
                build_workflows.py (generator)
tests/          unit · integration · failure · load · run_all.py ·
                run_code_nodes.js
docs/           architecture.svg/.png · cover.png · prompts.md ·
                loom-script-90s.md · sop-one-page.md · ops-runbook.md · build_assets.py
verify_workflow.py · test-report.md/.json · prompt-log.md
.env.example · .gitignore · .github/workflows/tests.yml (CI, not yet run on GitHub)
```
