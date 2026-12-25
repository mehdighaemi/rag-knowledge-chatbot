# SOP — RAG Knowledge Chatbot (one page)

**Purpose.** Answer customer questions only from approved documents, with a
citation to document + section. Anything else goes to a human with context.

## Daily operation
1. Check the handoff queue (`GET /handoff` or the Slack alert channel).
   Claim a ticket before answering so two people don't reply twice.
2. Resolve with the answer you sent; the resolution is stored on the ticket.
3. Injection tickets (priority high) are reviewed, never answered with
   policy exceptions. If a pattern repeats, add it to the scan list and a
   test before deploying.

## Updating the knowledge base
1. Edit documents in `knowledge/` (one topic per `##` section; keep the
   `Last updated:` line current). Section headings become citations — write
   them the way a customer would recognize them.
2. Re-run ingest + eval: `python3 -m eval.run_eval`. A chunk quarantined at
   ingest means document text matched an injection pattern — inspect it;
   never whitelist blindly.
3. Add every new real customer question that failed to `eval/eval_set.json`
   with its expected document/section, then re-run. The eval set is the
   regression suite for the knowledge base.

## Threshold tuning
Acceptance is two-path (strong score + modest coverage, or modest score +
solid coverage) plus a sentence gate; constants live at the top of
`app/chatbot.py`. Tune only against the labeled eval set plus real failed
questions — never by feel. Watch both directions: raising thresholds
increases handoffs; lowering them risks confident wrong answers. The eval
report's failure list shows which side each change hurts.

## Incidents
- **Wrong answer shipped:** find the conversation in the log (redacted),
  check which chunk was cited, fix the document or threshold, add the
  question to the eval set, re-run before redeploying.
- **Service down:** n8n routes failures to the DLQ log + ops alert
  (workflow 03); customers get a retryable 503, not silence.
- **Suspected data leak in chat:** logs and tickets are redacted by design;
  remind the customer not to share card numbers/passwords in chat.

## Hard rules
- No answer without a citation. No citation to a chunk that wasn't retrieved.
- No secret in workflow JSON or documents; credentials are `REPLACE_ME`
  until set in n8n / environment variables.
- Reference-implementation status stays in the README until live import + live eval on
  the employer's documents are done.
