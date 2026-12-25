"""Local webhook server (stdlib http.server) — mock channels, no live sends.

Endpoints:
  GET  /health
  POST /webhook/web        web-widget mock, HMAC-signed, idempotency_key
  POST /webhook/whatsapp   Meta Cloud API shape, X-Hub-Signature-256
  POST /ask                internal service call for n8n (X-Service-Secret)
  GET  /handoff            list tickets        (X-Admin-Secret header)
  POST /handoff/resolve    {ticket_id, resolution} (X-Admin-Secret header)

Secrets come from env vars with REPLACE_ME defaults for local demo only.
Outbound WhatsApp payloads are recorded in ``sent`` — never transmitted.
"""
from __future__ import annotations

import hmac
import json
import os
import pathlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .chatbot import (Chatbot, parse_whatsapp_webhook, verify_hmac_sha256,
                      whatsapp_outbound)
from .core import ingest_directory

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAX_BODY = 64 * 1024


def build_chatbot() -> tuple[Chatbot, dict]:
    index, report = ingest_directory(ROOT / "knowledge")
    return Chatbot(index), {
        "documents": report.documents,
        "chunks_indexed": report.chunks_indexed,
        "chunks_quarantined": report.chunks_quarantined,
    }


class App:
    def __init__(self, chatbot: Chatbot, *, web_secret: str,
                 whatsapp_secret: str, admin_secret: str,
                 service_secret: str):  # secrets required, no defaults
        self.bot = chatbot
        self.web_secret = web_secret
        self.whatsapp_secret = whatsapp_secret
        self.admin_secret = admin_secret
        self.service_secret = service_secret
        self.sent: list[dict] = []   # recorded outbound payloads (mock)

    # -- handlers return (http_status, json_dict) -------------------------
    def web_webhook(self, body: bytes, signature: str | None) -> tuple[int, dict]:
        if not verify_hmac_sha256(self.web_secret, body, signature):
            return 401, {"outcome": "unauthorized"}
        try:
            payload = json.loads(body)
        except ValueError:
            return 400, {"outcome": "rejected", "error": "invalid_json"}
        message = payload.get("message")
        if not isinstance(message, str) or not message.strip():
            return 400, {"outcome": "rejected", "error": "missing_message"}
        reply = self.bot.ask(message,
                             session_id=str(payload.get("session_id", "anon"))[:64],
                             channel="web",
                             message_id=payload.get("idempotency_key"))
        return 200, {"outcome": reply.outcome, "reply": reply.text,
                     "citations": reply.citations, "ticket_id": reply.ticket_id,
                     "confidence": reply.confidence, "warnings": reply.warnings}

    def whatsapp_webhook(self, body: bytes, signature: str | None) -> tuple[int, dict]:
        if not verify_hmac_sha256(self.whatsapp_secret, body, signature):
            return 401, {"outcome": "unauthorized"}
        try:
            payload = json.loads(body)
        except ValueError:
            return 400, {"outcome": "rejected", "error": "invalid_json"}
        results = []
        for event in parse_whatsapp_webhook(payload):
            if event["kind"] != "text":
                results.append({"id": event.get("id"), "outcome": "ignored",
                                "kind": event["kind"]})
                continue
            reply = self.bot.ask(event["text"], session_id=event["from"] or "anon",
                                 channel="whatsapp", message_id=event["id"])
            if reply.outcome != "duplicate":
                self.sent.append(whatsapp_outbound(event["from"], reply.text))
            results.append({"id": event["id"], "outcome": reply.outcome,
                            "ticket_id": reply.ticket_id,
                            "citations": [c["chunk_id"] for c in reply.citations]})
        return 200, {"results": results}

    def ask_service(self, body: bytes, secret: str | None) -> tuple[int, dict]:
        """Internal endpoint the n8n workflow calls (header secret, not HMAC:
        n8n cannot HMAC-sign a body without a Code node holding the secret)."""
        if not secret or not hmac.compare_digest(secret, self.service_secret):
            return 401, {"outcome": "unauthorized"}
        try:
            payload = json.loads(body)
        except ValueError:
            return 400, {"outcome": "rejected", "error": "invalid_json"}
        message = payload.get("message")
        if not isinstance(message, str) or not message.strip():
            return 400, {"outcome": "rejected", "error": "missing_message"}
        reply = self.bot.ask(message,
                             session_id=str(payload.get("session_id", "anon"))[:64],
                             channel=str(payload.get("channel", "n8n"))[:32],
                             message_id=payload.get("idempotency_key"))
        return 200, {"outcome": reply.outcome, "reply": reply.text,
                     "citations": reply.citations, "ticket_id": reply.ticket_id,
                     "confidence": reply.confidence, "warnings": reply.warnings,
                     "retrieved": reply.retrieved}

    def handoff_list(self, secret: str | None) -> tuple[int, dict]:
        if not secret or not hmac.compare_digest(secret, self.admin_secret):
            return 401, {"outcome": "unauthorized"}
        return 200, {"tickets": [
            {"ticket_id": t.ticket_id, "reason": t.reason, "status": t.status,
             "priority": t.priority, "channel": t.channel,
             "question_redacted": t.question_redacted}
            for t in self.bot.queue.list()]}

    def handoff_claim(self, body: bytes, secret: str | None) -> tuple[int, dict]:
        if not secret or not hmac.compare_digest(secret, self.admin_secret):
            return 401, {"outcome": "unauthorized"}
        try:
            payload = json.loads(body)
        except ValueError:
            return 400, {"outcome": "rejected", "error": "invalid_json"}
        ticket = self.bot.queue.claim(str(payload.get("ticket_id", "")))
        if ticket is None:
            return 404, {"outcome": "not_found"}
        return 200, {"ticket_id": ticket.ticket_id, "status": ticket.status}

    def handoff_resolve(self, body: bytes, secret: str | None) -> tuple[int, dict]:
        if not secret or not hmac.compare_digest(secret, self.admin_secret):
            return 401, {"outcome": "unauthorized"}
        try:
            payload = json.loads(body)
        except ValueError:
            return 400, {"outcome": "rejected", "error": "invalid_json"}
        ticket = self.bot.queue.resolve(str(payload.get("ticket_id", "")),
                                        str(payload.get("resolution", ""))[:500])
        if ticket is None:
            return 404, {"outcome": "not_found"}
        return 200, {"ticket_id": ticket.ticket_id, "status": ticket.status}


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep test output clean
            pass

        def _send(self, status: int, obj: dict) -> None:
            data = json.dumps(obj).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _body(self) -> bytes | None:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                self._send(400, {"outcome": "rejected",
                                 "error": "invalid_content_length"})
                return None
            if length < 0:
                self._send(400, {"outcome": "rejected",
                                 "error": "invalid_content_length"})
                return None
            if length > MAX_BODY:
                self._send(413, {"outcome": "rejected", "error": "body_too_large"})
                return None
            return self.rfile.read(length)

        def do_GET(self):
            if self.path == "/health":
                self._send(200, {"status": "ok", "mode": "local_mock"})
            elif self.path == "/handoff":
                self._send(*app.handoff_list(self.headers.get("X-Admin-Secret")))
            else:
                self._send(404, {"outcome": "not_found"})

        def do_POST(self):
            body = self._body()
            if body is None:
                return
            if self.path == "/webhook/web":
                self._send(*app.web_webhook(body, self.headers.get("X-Signature")))
            elif self.path == "/webhook/whatsapp":
                self._send(*app.whatsapp_webhook(
                    body, self.headers.get("X-Hub-Signature-256")))
            elif self.path == "/ask":
                self._send(*app.ask_service(
                    body, self.headers.get("X-Service-Secret")))
            elif self.path == "/handoff/claim":
                self._send(*app.handoff_claim(
                    body, self.headers.get("X-Admin-Secret")))
            elif self.path == "/handoff/resolve":
                self._send(*app.handoff_resolve(
                    body, self.headers.get("X-Admin-Secret")))
            else:
                self._send(404, {"outcome": "not_found"})

    return Handler


def serve(port: int = 8787) -> None:  # pragma: no cover - manual demo path
    missing = [name for name in ("WEB_WEBHOOK_SECRET", "WHATSAPP_APP_SECRET",
                                 "ADMIN_SECRET", "SERVICE_SECRET")
               if not os.environ.get(name)
               or os.environ[name].startswith("REPLACE_ME")]
    if missing:
        raise SystemExit("Set " + ", ".join(missing) +
                         " (no default secrets).")
    bot, ingest = build_chatbot()
    app = App(bot,
              web_secret=os.environ.get("WEB_WEBHOOK_SECRET", "REPLACE_ME_WEB"),
              whatsapp_secret=os.environ.get("WHATSAPP_APP_SECRET",
                                             "REPLACE_ME_WHATSAPP"),
              admin_secret=os.environ.get("ADMIN_SECRET", "REPLACE_ME_ADMIN"),
              service_secret=os.environ.get("SERVICE_SECRET", "REPLACE_ME_SERVICE"))
    print(f"ingest: {ingest}")
    print(f"listening on http://127.0.0.1:{port} (local mock, nothing is sent)")
    ThreadingHTTPServer(("127.0.0.1", port), make_handler(app)).serve_forever()


if __name__ == "__main__":  # pragma: no cover
    serve(int(os.environ.get("PORT", "8787")))
