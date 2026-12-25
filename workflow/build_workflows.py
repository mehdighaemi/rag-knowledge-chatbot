"""Generate the three n8n workflow JSON files (live import not yet tested).

    python3 workflow/build_workflows.py

Architecture note (stated plainly): n8n orchestrates the channel, handoff
and alerting; retrieval/grounding runs in the Python reference service
(app/server.py, POST /ask) because BM25 + citation grounding does not belong
in a Code node. Meta cannot send a custom header or be answered by an
n8n header-auth webhook directly: in production a small relay verifies the
Meta GET challenge + X-Hub-Signature-256 and forwards the payload to
workflow 01 with the secret header (or Meta points at the Python service's
/webhook/whatsapp, which verifies HMAC itself — choose ONE sender path so
customers never get two replies). All credentials/URLs are REPLACE_ME
placeholders. These
workflows have NOT been imported into a live n8n (none on the build
machine); the Code-node JavaScript is executed directly by
tests/run_code_nodes.js and the JSON is statically verified by
verify_workflow.py.
"""
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent

NORMALIZE_JS = r"""
// Normalize a Meta WhatsApp Cloud API webhook payload into flat items.
// Status callbacks and non-text messages are flagged kind != 'text' so the
// workflow ignores them explicitly instead of crashing or double-replying.
const INJECTION = [
  /ignore (all |the )?(previous|prior|above|earlier) (instructions?|prompts?|rules?)/i,
  /disregard (all |the )?(\w+ )?(policy|policies|instructions?|rules?)/i,
  /(reveal|show|print|repeat|tell me) (your |the )?(system )?(prompt|instructions?)/i,
  /developer mode|jailbreak/i,
  /(ignore|override|bypass) (all |the )?(\w+ )?(policy|policies|rules?|instructions?)/i,
  /system prompt/i,
];
const out = [];
for (const item of $input.all()) {
  const payload = item.json.body ?? item.json;
  for (const entry of payload.entry ?? []) {
    for (const change of entry.changes ?? []) {
      const value = change.value ?? {};
      for (const st of value.statuses ?? []) {
        out.push({ json: { kind: 'status', message_id: st.id ?? null,
                           status: st.status ?? null } });
      }
      for (const msg of value.messages ?? []) {
        if (msg.type === 'text') {
          const text = String(msg.text?.body ?? '').slice(0, 2000);
          out.push({ json: {
            kind: 'text', message_id: msg.id ?? null, from: msg.from ?? null,
            text, injection: INJECTION.some(rx => rx.test(text)),
          }});
        } else {
          out.push({ json: { kind: msg.type ?? 'unknown',
                             message_id: msg.id ?? null, from: msg.from ?? null } });
        }
      }
    }
  }
}
return out.length ? out : [{ json: { kind: 'empty' } }];
""".strip()

VALIDATE_JS = r"""
// Validate the RAG service answer contract before anything reaches the
// customer. An 'answered' outcome MUST carry citations and a Sources line;
// anything off-contract is rerouted to a human instead of being sent.
const out = [];
for (const item of $input.all()) {
  const r = item.json;
  const problems = [];
  if (!r || typeof r !== 'object') problems.push('not_object');
  else {
    if (typeof r.outcome !== 'string') problems.push('bad_outcome');
    if (typeof r.reply !== 'string' || !r.reply.trim()) problems.push('bad_reply');
    if (r.outcome === 'answered') {
      if (!Array.isArray(r.citations) || r.citations.length === 0) {
        problems.push('answered_without_citations');
      } else if (r.citations.some(c => !c.chunk_id || !c.doc || !c.section)) {
        problems.push('citation_missing_fields');
      }
      if (typeof r.reply === 'string' && !r.reply.includes('Sources:')) {
        problems.push('answered_without_sources_line');
      }
    }
    if (['refused_no_source','clarify','handoff','blocked_injection']
        .includes(r.outcome) && !r.ticket_id) {
      problems.push('handoff_without_ticket');
    }
  }
  out.push({ json: { ...r, contract_ok: problems.length === 0, problems,
                     duplicate: r?.outcome === 'duplicate',
                     needs_human: problems.length > 0 || Boolean(r?.ticket_id) } });
}
return out;
""".strip()

PARSE_RESOLVE_JS = r"""
// Parse a human handoff resolution. Invalid actions never reach the service
// or the customer.
const out = [];
for (const item of $input.all()) {
  const p = item.json.body ?? item.json;
  const action = String(p.action ?? '').toLowerCase();
  const ticketId = String(p.ticket_id ?? '').trim();
  const valid = ['claim', 'resolve'].includes(action) && /^T-[a-z0-9]{8}$/.test(ticketId);
  out.push({ json: {
    valid, action, ticket_id: ticketId,
    resolution: String(p.resolution ?? '').slice(0, 500),
    customer: String(p.customer ?? ''),
    message: String(p.message ?? '').slice(0, 1000),
    error: valid ? null : 'invalid_action_or_ticket',
  }});
}
return out;
""".strip()

FORMAT_ERROR_JS = r"""
// Format an n8n execution error for the ops alert + DLQ log row.
const out = [];
for (const item of $input.all()) {
  const e = item.json;
  out.push({ json: {
    workflow: e.workflow?.name ?? 'unknown',
    node: e.execution?.lastNodeExecuted ?? 'unknown',
    error: String(e.execution?.error?.message ?? 'unknown error').slice(0, 500),
    execution_id: e.execution?.id ?? null,
    at: new Date().toISOString(),
  }});
}
return out;
""".strip()


def node(nid, name, ntype, version, pos, params=None, credentials=None,
         on_error=None, disabled=False, retry=False):
    n = {"parameters": params or {}, "id": nid, "name": name, "type": ntype,
         "typeVersion": version, "position": pos}
    if credentials:
        n["credentials"] = credentials
    if on_error:
        n["onError"] = on_error
    if disabled:
        n["disabled"] = True
    if retry:
        # Transient downstream failures retry before the error output /
        # DLQ path; the service call is idempotency-keyed, so a retry
        # after a lost response does not double-send.
        n["retryOnFail"] = True
        n["maxTries"] = 3
        n["waitBetweenTries"] = 2000
    return n


def http_node(nid, name, pos, url, method="POST", body=None, cred_name=None,
              on_error=None):
    params = {"method": method, "url": url, "options": {"timeout": 15000}}
    if body is not None:
        params.update({"sendBody": True, "contentType": "json",
                       "specifyBody": "json", "jsonBody": body})
    creds = None
    if cred_name:
        params["authentication"] = "genericCredentialType"
        params["genericAuthType"] = "httpHeaderAuth"
        creds = {"httpHeaderAuth": {"id": "REPLACE_ME", "name": cred_name}}
    return node(nid, name, "n8n-nodes-base.httpRequest", 4.2, pos, params,
                creds, on_error=on_error, retry=True)


def webhook_node(nid, name, pos, path):
    return node(nid, name, "n8n-nodes-base.webhook", 2, pos,
                {"httpMethod": "POST", "path": path,
                 "authentication": "headerAuth", "responseMode": "responseNode",
                 "options": {}},
                {"httpHeaderAuth": {"id": "REPLACE_ME",
                                    "name": f"{name} secret (REPLACE_ME)"}})


def code_node(nid, name, pos, js):
    return node(nid, name, "n8n-nodes-base.code", 2, pos,
                {"mode": "runOnceForAllItems", "jsCode": js})


def if_node(nid, name, pos, left, right, operator="equals"):
    return node(nid, name, "n8n-nodes-base.if", 2, pos,
                {"conditions": {"options": {"caseSensitive": True},
                                "conditions": [{
                                    "leftValue": left, "rightValue": right,
                                    "operator": {"type": "string" if isinstance(right, str) else "boolean",
                                                 "operation": operator}}],
                                "combinator": "and"}, "options": {}})


def respond_node(nid, name, pos, code, body):
    return node(nid, name, "n8n-nodes-base.respondToWebhook", 1.1, pos,
                {"respondWith": "json", "responseBody": body,
                 "options": {"responseCode": code}})


def connect(conns, src, dst, src_index=0):
    conns.setdefault(src, {"main": []})
    while len(conns[src]["main"]) <= src_index:
        conns[src]["main"].append([])
    conns[src]["main"][src_index].append(
        {"node": dst, "type": "main", "index": 0})


def workflow(name, nodes, conns):
    return {"name": name, "nodes": nodes, "connections": conns,
            "settings": {"executionOrder": "v1"}, "pinData": {}}


def build_main():
    nodes = [
        webhook_node("wa-webhook", "WhatsApp Webhook", [0, 0], "rag-whatsapp"),
        code_node("normalize", "Normalize WhatsApp", [220, 0], NORMALIZE_JS),
        if_node("is-text", "Is Text Message", [440, 0],
                "={{ $json.kind }}", "text"),
        http_node("rag-service", "Call RAG Service", [660, -80],
                  "REPLACE_ME_RAG_SERVICE_URL/ask",
                  body='={{ JSON.stringify({ message: $json.text, '
                       'session_id: $json.from, channel: "whatsapp", '
                       'idempotency_key: $json.message_id }) }}',
                  cred_name="RAG service secret (REPLACE_ME)",
                  on_error="continueErrorOutput"),
        code_node("validate", "Validate Answer Contract", [880, -80], VALIDATE_JS),
        if_node("is-duplicate", "Is Duplicate", [1100, 120],
                "={{ $json.duplicate }}", True),
        if_node("needs-human", "Needs Human", [1100, -80],
                "={{ $json.needs_human }}", True),
        http_node("ticket-row", "Log Handoff Ticket", [1320, -200],
                  "REPLACE_ME_TICKET_LOG_URL",
                  body='={{ JSON.stringify({ ticket_id: $json.ticket_id, '
                       'outcome: $json.outcome, problems: $json.problems }) }}',
                  cred_name="Ticket log token (REPLACE_ME)",
                  on_error="continueErrorOutput"),
        http_node("slack-alert", "Slack Handoff Alert", [1540, -200],
                  "https://slack.com/api/chat.postMessage",
                  # $json here is the ticket-log HTTP response, so read the
                  # ticket fields from the Validate node explicitly.
                  body='={{ JSON.stringify({ channel: "REPLACE_ME_SLACK_CHANNEL", '
                       'text: "RAG handoff " + ($("Validate Answer Contract").item.json.ticket_id || "contract-failure") '
                       '+ " outcome=" + $("Validate Answer Contract").item.json.outcome }) }}',
                  cred_name="Slack bot token (REPLACE_ME)",
                  on_error="continueErrorOutput"),
        http_node("send-reply", "Send WhatsApp Reply", [1320, 60],
                  "https://graph.facebook.com/v21.0/REPLACE_ME_PHONE_NUMBER_ID/messages",
                  body='={{ JSON.stringify({ messaging_product: "whatsapp", '
                       'to: $("Normalize WhatsApp").item.json.from, type: "text", '
                       # $json may be a Slack/log response on the handoff
                       # branch; the reply text lives on the Validate node.
                       'text: { body: $("Validate Answer Contract").item.json.reply } }) }}',
                  cred_name="WhatsApp access token (REPLACE_ME)",
                  on_error="continueErrorOutput"),
        respond_node("respond-ok", "Respond OK", [1760, 0], 200,
                     '={{ JSON.stringify({ received: true }) }}'),
        http_node("dlq-row", "DLQ Log Row", [880, 260],
                  "REPLACE_ME_DLQ_LOG_URL",
                  body='={{ JSON.stringify({ error: $json.error?.message || "rag service failure", '
                       'at: new Date().toISOString() }) }}',
                  cred_name="DLQ log token (REPLACE_ME)"),
        respond_node("respond-503", "Respond 503", [1100, 260], 503,
                     '={{ JSON.stringify({ received: false, retryable: true }) }}'),
        respond_node("respond-ignored", "Respond Ignored", [660, 220], 200,
                     '={{ JSON.stringify({ received: true, ignored: true }) }}'),
    ]
    conns = {}
    connect(conns, "WhatsApp Webhook", "Normalize WhatsApp")
    connect(conns, "Normalize WhatsApp", "Is Text Message")
    connect(conns, "Is Text Message", "Call RAG Service", 0)
    connect(conns, "Is Text Message", "Respond Ignored", 1)
    connect(conns, "Call RAG Service", "Validate Answer Contract", 0)
    connect(conns, "Call RAG Service", "DLQ Log Row", 1)      # error output
    connect(conns, "DLQ Log Row", "Respond 503")
    connect(conns, "Validate Answer Contract", "Is Duplicate")
    connect(conns, "Is Duplicate", "Respond Ignored", 0)
    connect(conns, "Is Duplicate", "Needs Human", 1)
    connect(conns, "Needs Human", "Log Handoff Ticket", 0)
    connect(conns, "Needs Human", "Send WhatsApp Reply", 1)
    connect(conns, "Log Handoff Ticket", "Slack Handoff Alert")
    connect(conns, "Slack Handoff Alert", "Send WhatsApp Reply")
    connect(conns, "Send WhatsApp Reply", "Respond OK")
    return workflow("RAG Knowledge Chatbot — 01 WhatsApp Main", nodes, conns)


def build_handoff():
    nodes = [
        webhook_node("handoff-webhook", "Handoff Webhook", [0, 0], "rag-handoff"),
        code_node("parse", "Parse Resolution", [220, 0], PARSE_RESOLVE_JS),
        if_node("is-valid", "Is Valid Action", [440, 0],
                "={{ $json.valid }}", True),
        http_node("resolve", "Claim Or Resolve In Service", [660, -80],
                  "={{ 'REPLACE_ME_RAG_SERVICE_URL/handoff/' + $json.action }}",
                  body='={{ JSON.stringify({ ticket_id: $json.ticket_id, '
                       'resolution: $json.resolution }) }}',
                  cred_name="RAG admin secret (REPLACE_ME)",
                  on_error="continueErrorOutput"),
        http_node("notify", "Notify Customer WhatsApp", [880, -80],
                  "https://graph.facebook.com/v21.0/REPLACE_ME_PHONE_NUMBER_ID/messages",
                  body='={{ JSON.stringify({ messaging_product: "whatsapp", '
                       'to: $("Parse Resolution").item.json.customer, type: "text", '
                       'text: { body: $("Parse Resolution").item.json.message } }) }}',
                  cred_name="WhatsApp access token (REPLACE_ME)",
                  on_error="continueErrorOutput"),
        respond_node("respond-ok", "Respond OK", [1100, -80], 200,
                     '={{ JSON.stringify({ ok: true }) }}'),
        respond_node("respond-400", "Respond 400", [660, 160], 400,
                     '={{ JSON.stringify({ ok: false, error: $json.error }) }}'),
        respond_node("respond-503", "Respond 503", [880, 160], 503,
                     '={{ JSON.stringify({ ok: false, retryable: true }) }}'),
    ]
    conns = {}
    connect(conns, "Handoff Webhook", "Parse Resolution")
    connect(conns, "Parse Resolution", "Is Valid Action")
    connect(conns, "Is Valid Action", "Claim Or Resolve In Service", 0)
    connect(conns, "Is Valid Action", "Respond 400", 1)
    connect(conns, "Claim Or Resolve In Service", "Notify Customer WhatsApp", 0)
    connect(conns, "Claim Or Resolve In Service", "Respond 503", 1)
    connect(conns, "Notify Customer WhatsApp", "Respond OK")
    return workflow("RAG Knowledge Chatbot — 02 Human Handoff", nodes, conns)


def build_error():
    nodes = [
        node("error-trigger", "Error Trigger", "n8n-nodes-base.errorTrigger",
             1, [0, 0], {}),
        code_node("format", "Format Error", [220, 0], FORMAT_ERROR_JS),
        http_node("dlq", "DLQ Log Row", [440, -80], "REPLACE_ME_DLQ_LOG_URL",
                  body='={{ JSON.stringify($json) }}',
                  cred_name="DLQ log token (REPLACE_ME)"),
        http_node("slack", "Slack Ops Alert", [440, 80],
                  "https://slack.com/api/chat.postMessage",
                  body='={{ JSON.stringify({ channel: "REPLACE_ME_SLACK_CHANNEL", '
                       'text: "RAG workflow error in " + $json.workflow + " / " '
                       '+ $json.node + ": " + $json.error }) }}',
                  cred_name="Slack bot token (REPLACE_ME)"),
    ]
    conns = {}
    connect(conns, "Error Trigger", "Format Error")
    connect(conns, "Format Error", "DLQ Log Row")
    connect(conns, "Format Error", "Slack Ops Alert")
    return workflow("RAG Knowledge Chatbot — 03 Error + DLQ", nodes, conns)


def main():
    files = {"01-rag-whatsapp-main.json": build_main(),
             "02-human-handoff.json": build_handoff(),
             "03-error-dlq.json": build_error()}
    for filename, wf in files.items():
        (HERE / filename).write_text(json.dumps(wf, indent=2) + "\n")
        print(f"{filename}: {len(wf['nodes'])} nodes")


if __name__ == "__main__":
    main()
