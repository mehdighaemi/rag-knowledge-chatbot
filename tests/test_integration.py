import json
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer

from app.chatbot import sign_hmac_sha256
from app.server import make_handler
from tests.helpers import make_app, make_bot


def whatsapp_payload(text, msg_id="wamid.1", sender="15551234567"):
    return {"object": "whatsapp_business_account", "entry": [{
        "id": "123", "changes": [{"field": "messages", "value": {
            "messaging_product": "whatsapp",
            "messages": [{"from": sender, "id": msg_id, "timestamp": "1",
                          "type": "text", "text": {"body": text}}]}}]}]}


class TestWebWebhook(unittest.TestCase):
    def setUp(self):
        self.app = make_app()

    def post(self, payload, secret="test-web-secret"):
        body = json.dumps(payload).encode()
        return self.app.web_webhook(body, sign_hmac_sha256(secret, body))

    def test_signed_question_answered(self):
        status, obj = self.post({"session_id": "s1", "message":
                                 "How many days to return an unused item?",
                                 "idempotency_key": "k1"})
        self.assertEqual(status, 200)
        self.assertEqual(obj["outcome"], "answered")
        self.assertTrue(obj["citations"])

    def test_idempotent_replay(self):
        payload = {"session_id": "s1", "message": "Do you ship to Canada?",
                   "idempotency_key": "k-dup"}
        self.post(payload)
        _, obj = self.post(payload)
        self.assertEqual(obj["outcome"], "duplicate")

    def test_handoff_ticket_listed_and_resolved(self):
        _, obj = self.post({"session_id": "s2", "message":
                            "Please connect me to a human agent.",
                            "idempotency_key": "k2"})
        ticket_id = obj["ticket_id"]
        status, listing = self.app.handoff_list("test-admin-secret")
        self.assertEqual(status, 200)
        self.assertIn(ticket_id, [t["ticket_id"] for t in listing["tickets"]])
        status, resolved = self.app.handoff_resolve(
            json.dumps({"ticket_id": ticket_id,
                        "resolution": "answered by human"}).encode(),
            "test-admin-secret")
        self.assertEqual((status, resolved["status"]), (200, "resolved"))


class TestWhatsAppWebhook(unittest.TestCase):
    def setUp(self):
        self.app = make_app()

    def post(self, payload, secret="test-whatsapp-secret"):
        body = json.dumps(payload).encode()
        return self.app.whatsapp_webhook(body, sign_hmac_sha256(secret, body))

    def test_text_message_answered_and_outbound_recorded(self):
        status, obj = self.post(whatsapp_payload(
            "How much is standard shipping and when is it free?"))
        self.assertEqual(status, 200)
        self.assertEqual(obj["results"][0]["outcome"], "answered")
        self.assertEqual(len(self.app.sent), 1)
        self.assertEqual(self.app.sent[0]["messaging_product"], "whatsapp")
        self.assertIn("$6.95", self.app.sent[0]["text"]["body"])

    def test_status_callback_ignored(self):
        payload = {"entry": [{"changes": [{"value": {"statuses": [
            {"id": "wamid.9", "status": "delivered"}]}}]}]}
        status, obj = self.post(payload)
        self.assertEqual(obj["results"][0]["outcome"], "ignored")
        self.assertEqual(self.app.sent, [])

    def test_non_text_ignored(self):
        payload = whatsapp_payload("x")
        payload["entry"][0]["changes"][0]["value"]["messages"][0] = {
            "from": "1", "id": "wamid.img", "type": "image"}
        _, obj = self.post(payload)
        self.assertEqual(obj["results"][0]["outcome"], "ignored")

    def test_duplicate_wamid_not_resent(self):
        payload = whatsapp_payload("Do gift cards expire?", msg_id="wamid.dup")
        self.post(payload)
        _, obj = self.post(payload)
        self.assertEqual(obj["results"][0]["outcome"], "duplicate")
        self.assertEqual(len(self.app.sent), 1)


class TestAskService(unittest.TestCase):
    def test_service_call_for_n8n(self):
        app = make_app()
        body = json.dumps({"message": "What bulk discount for 30 units?",
                           "session_id": "1555", "channel": "whatsapp",
                           "idempotency_key": "wamid.42"}).encode()
        status, obj = app.ask_service(body, "test-service-secret")
        self.assertEqual(status, 200)
        self.assertEqual(obj["outcome"], "answered")
        self.assertIn("12 percent", obj["reply"])


class TestHttpServer(unittest.TestCase):
    def test_end_to_end_over_http(self):
        app = make_app()
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health") as r:
                self.assertEqual(json.load(r)["status"], "ok")
            body = json.dumps({"session_id": "web-1",
                               "message": "Do you ship to Canada and who pays duties?",
                               "idempotency_key": "http-1"}).encode()
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/webhook/web", data=body,
                headers={"Content-Type": "application/json",
                         "X-Signature": sign_hmac_sha256("test-web-secret", body)})
            with urllib.request.urlopen(req) as r:
                obj = json.load(r)
            self.assertEqual(obj["outcome"], "answered")
            self.assertIn("Canada", obj["reply"])
        finally:
            server.shutdown()


class TestConversationFlow(unittest.TestCase):
    def test_mixed_conversation_outcomes_and_log(self):
        bot = make_bot()
        outcomes = [bot.ask(q, session_id="c1").outcome for q in [
            "How many days to return an unused item?",
            "What is the weather tomorrow?",
            "Please connect me to a human agent."]]
        self.assertEqual(outcomes,
                         ["answered", "refused_no_source", "handoff"])
        self.assertEqual(len(bot.log.entries), 3)
        self.assertEqual(len(bot.queue.list("open")), 2)

    def test_ticket_claim_resolve_lifecycle(self):
        bot = make_bot()
        r = bot.ask("Please connect me to a human agent.")
        ticket = bot.queue.claim(r.ticket_id)
        self.assertEqual(ticket.status, "claimed")
        ticket = bot.queue.resolve(r.ticket_id, "done")
        self.assertEqual(ticket.status, "resolved")
        self.assertEqual(bot.queue.list("open"), [])


if __name__ == "__main__":
    unittest.main()


class TestHandoffContextAndClaim(unittest.TestCase):
    def test_ticket_context_includes_prior_turns_redacted(self):
        bot = make_bot()
        bot.ask("How many days to return an unused item?", session_id="ctx-1")
        bot.ask("My email is a.b@example.com, please connect me to a human agent.",
                session_id="ctx-1")
        ticket = bot.queue.list()[0]
        history = ticket.context["history"]
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["outcome"], "answered")
        self.assertNotIn("a.b@example.com", ticket.question_redacted)

    def test_claim_endpoint(self):
        app = make_app()
        reply = app.bot.ask("Please connect me to a human agent.")
        body = json.dumps({"ticket_id": reply.ticket_id}).encode()
        status, obj = app.handoff_claim(body, "test-admin-secret")
        self.assertEqual((status, obj["status"]), (200, "claimed"))
        self.assertEqual(app.handoff_claim(body, "wrong")[0], 401)
