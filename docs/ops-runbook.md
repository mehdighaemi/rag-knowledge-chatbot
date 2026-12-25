# Ops runbook — RAG Knowledge Chatbot

Reference implementation, contract-tested locally; not live-tested. Use after the README
live activation checklist on the client's own accounts/documents.

## Daily (5 min)
1. Check the handoff queue (`GET /handoff` with the admin secret, or the
   Slack alert channel). Claim before answering; resolve with the sent text.
2. Review injection tickets (high priority): never answer with a policy
   exception; add a pattern + test if a new shape repeats.
3. Check DLQ rows from workflow 03; a growing DLQ means the service or a
   downstream token is down — customers got a retryable 503, not silence.

## When answers look wrong
| Symptom | Likely cause | Action |
|---|---|---|
| Correct question refused | Document edited / threshold drift | Re-run ingest + `python3 -m eval.run_eval`; check quarantine list first |
| Wrong section cited | Overlapping sections | Split/rename sections; citations must stay unambiguous |
| Chunk quarantined at ingest | Injection-shaped document text | Inspect the chunk; never whitelist blindly |
| Duplicate replies | Both send paths active (relay + service) | Keep exactly one sender path (README checklist step 4) |
| Handoff tickets piling up | Coverage gap in documents | Add the missing section, re-run eval, then resolve tickets |

## Document updates
Edit `knowledge/` (one topic per `##` section), re-run ingest + eval,
restart the service (index builds at start), and only then announce.
Threshold changes require the eval to pass on the labeled set first.

## Credential rotation
Rotate webhook/app/admin/service secrets in the host secret store and
n8n credential store together; send one answerable + one injection test
message before reopening to customers.
