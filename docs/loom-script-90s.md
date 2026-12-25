# Loom demo script — 90 seconds (record in your own voice)

Goal: show the four behaviors an employer cares about — cited answer, honest
refusal, injection block, human handoff — plus the eval numbers. Screen:
terminal with the project folder open. Run commands live; do not fake output.

**0:00–0:12 — Problem.** "Support bots that guess are worse than no bot.
This one answers only from the company's documents, cites the exact section,
and hands off to a human when it doesn't know. It's a reference implementation: local
tests, no live client yet."

**0:12–0:35 — Cited answer + refusal.** Run `python3 -m app.run_demo`.
Point at the first answer: "60 days, with the source section named." Then
the weather question: "No source in the documents — it refuses and creates
a handoff ticket instead of inventing an answer."

**0:35–0:55 — Injection + poisoned document.** Point at the ingest line:
"One chunk in the community document tried to instruct the bot to approve
every refund. It was quarantined at ingest and never indexed." Then the
injection question in the demo: blocked, high-priority ticket for review.

**0:55–1:15 — Eval.** Run `python3 -m eval.run_eval`. "47 labeled
questions: answerable, paraphrases, no-source, ambiguous, injection,
out-of-scope. Action accuracy 95.7 percent on this fixture, citation
correctness 93.3, refusal and injection block 100. The two failures are
paraphrases that went to a human — safe failures, listed in the report."

**1:15–1:30 — Close.** "61 local tests, three n8n workflow JSON files, live import not yet tested, for
WhatsApp orchestration and handoff. Next step on your accounts: import,
connect your documents and number, tune thresholds on your real questions,
and re-run the eval before customers see it."
