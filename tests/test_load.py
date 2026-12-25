"""Light load / concurrency against the local pipeline (machine-dependent)."""
import statistics
import threading
import time
import unittest

from tests.helpers import make_bot

RESULT: dict = {}

QUESTIONS = [
    "How many days do I have to return an unused item?",
    "How much is standard shipping and when is it free?",
    "Do you ship to Canada and who pays import duties?",
    "What bulk discount for ordering 30 units?",
    "Please connect me to a human agent.",
    "What is the weather forecast for tomorrow?",
]


class TestLightLoad(unittest.TestCase):
    def test_concurrent_questions(self):
        bot = make_bot()
        n_threads, per_thread = 20, 15
        errors, latencies = [], []
        lock = threading.Lock()

        def worker(tid):
            for i in range(per_thread):
                q = QUESTIONS[(tid + i) % len(QUESTIONS)]
                t0 = time.perf_counter()
                try:
                    reply = bot.ask(q, session_id=f"load-{tid}",
                                    message_id=f"load-{tid}-{i}")
                    assert reply.outcome in {
                        "answered", "refused_no_source", "handoff",
                        "clarify", "blocked_injection", "duplicate"}
                except Exception as exc:  # noqa: BLE001
                    with lock:
                        errors.append(repr(exc))
                with lock:
                    latencies.append((time.perf_counter() - t0) * 1000)

        start = time.perf_counter()
        threads = [threading.Thread(target=worker, args=(t,))
                   for t in range(n_threads)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        elapsed = time.perf_counter() - start
        total = n_threads * per_thread
        latencies.sort()
        RESULT.update({
            "questions": total, "concurrency": n_threads,
            "errors": len(errors),
            "req_per_s": round(total / elapsed, 1),
            "p50_ms": round(statistics.median(latencies), 2),
            "p95_ms": round(latencies[int(0.95 * len(latencies)) - 1], 2),
            "tickets": len(bot.queue.list()),
            "log_entries": len(bot.log.entries),
        })
        self.assertEqual(errors, [])
        self.assertEqual(len(bot.log.entries), total)

    def test_same_message_id_concurrent_single_ticket(self):
        bot = make_bot()
        outcomes = []
        lock = threading.Lock()

        def worker():
            r = bot.ask("Please connect me to a human agent.",
                        message_id="same-id")
            with lock:
                outcomes.append(r.outcome)

        threads = [threading.Thread(target=worker) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(outcomes.count("handoff"), 1)
        self.assertEqual(outcomes.count("duplicate"), 9)
        self.assertEqual(len(bot.queue.list()), 1)


if __name__ == "__main__":
    unittest.main()
