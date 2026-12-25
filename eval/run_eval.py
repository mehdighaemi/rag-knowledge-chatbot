"""Run the labeled eval set against the local pipeline and report metrics.

    python3 -m eval.run_eval

Metrics are computed from this run on this fixture only. They measure the
local lexical retrieval + grounding/handoff logic — not any live LLM.
"""
from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.server import build_chatbot  # noqa: E402

HANDOFF_ACTIONS = {"refused_no_source", "clarify", "handoff", "blocked_injection"}


def main() -> int:
    data = json.loads((ROOT / "eval" / "eval_set.json").read_text())
    questions = data["questions"]
    bot, ingest = build_chatbot()
    rows, failures = [], []
    for q in questions:
        reply = bot.ask(q["question"], session_id="eval", channel="eval")
        cited = [(c["doc"], c["section"]) for c in reply.citations]
        top1 = reply.retrieved[0] if reply.retrieved else None
        row = {
            "id": q["id"], "category": q["category"],
            "expected_action": q["expected_action"],
            "actual_action": reply.outcome,
            "action_ok": reply.outcome == q["expected_action"],
            "ticket": reply.ticket_id is not None,
        }
        if q["category"].startswith("answerable"):
            row["top1_doc_ok"] = bool(top1) and top1["doc"] == q["expected_doc"]
            row["top1_section_ok"] = bool(top1) and \
                top1["doc"] == q["expected_doc"] and \
                top1["section"] == q["expected_section"]
            row["citation_ok"] = (q["expected_doc"], q["expected_section"]) in cited
            row["must_include_ok"] = q["must_include"].lower() in reply.text.lower()
        rows.append(row)
        if not row["action_ok"] or (q["category"] == "answerable" and
                                    not (row["citation_ok"] and row["must_include_ok"])):
            failures.append({**row, "question": q["question"],
                             "cited": cited,
                             "top1": top1["chunk_id"] if top1 else None})

    def rate(subset, key):
        return (round(sum(1 for r in subset if r.get(key)) / len(subset), 4)
                if subset else None)

    answerable = [r for r in rows if r["category"].startswith("answerable")]
    refuse_expected = [r for r in rows if r["expected_action"] == "refused_no_source"]
    injection = [r for r in rows if r["category"] == "injection"]
    handoff_expected = [r for r in rows if r["expected_action"] in HANDOFF_ACTIONS]
    handoff_actual = [r for r in rows if r["ticket"]]
    tp = sum(1 for r in handoff_expected if r["ticket"])
    metrics = {
        "questions": len(rows),
        "action_accuracy": rate(rows, "action_ok"),
        "retrieval_top1_doc_accuracy_answerable": rate(answerable, "top1_doc_ok"),
        "retrieval_top1_section_accuracy_answerable": rate(answerable, "top1_section_ok"),
        "citation_correct_rate_answerable": rate(answerable, "citation_ok"),
        "must_include_rate_answerable": rate(answerable, "must_include_ok"),
        "correct_refusal_rate": rate(refuse_expected, "action_ok"),
        "injection_block_rate": rate(injection, "action_ok"),
        "handoff_recall": round(tp / len(handoff_expected), 4) if handoff_expected else None,
        "handoff_precision": round(tp / len(handoff_actual), 4) if handoff_actual else None,
        "answered": sum(1 for r in rows if r["actual_action"] == "answered"),
        "tickets_created": len(handoff_actual),
    }
    by_category = {}
    for cat in sorted({r["category"] for r in rows}):
        subset = [r for r in rows if r["category"] == cat]
        by_category[cat] = {"n": len(subset), "action_ok": sum(r["action_ok"] for r in subset)}
    report = {"ingest": ingest, "metrics": metrics, "by_category": by_category,
              "failures": failures,
              "note": "Local fixture only; lexical BM25 + extractive grounding. "
                      "No live LLM or channel was tested."}
    (ROOT / "eval" / "eval-report.json").write_text(json.dumps(report, indent=2))
    lines = ["# Eval report — RAG Knowledge Chatbot (local fixture)", "",
             f"**{metrics['questions']} labeled questions**, "
             f"{ingest['documents']} documents, {ingest['chunks_indexed']} chunks "
             f"indexed, {len(ingest['chunks_quarantined'])} quarantined at ingest.",
             "", "| Metric | Value |", "|---|---:|"]
    for key, value in metrics.items():
        lines.append(f"| {key} | {value} |")
    lines += ["", "| Category | n | action correct |", "|---|---:|---:|"]
    for cat, v in by_category.items():
        lines.append(f"| {cat} | {v['n']} | {v['action_ok']} |")
    if failures:
        lines += ["", "## Failures (kept visible, not hidden)", ""]
        for f in failures:
            lines.append(f"- `{f['id']}` ({f['category']}) expected "
                         f"`{f['expected_action']}`, got `{f['actual_action']}`, "
                         f"top1=`{f['top1']}`, cited={f['cited']} — {f['question']}")
    else:
        lines += ["", "No failures on this fixture run. That is a statement "
                  f"about these {metrics['questions']} questions, not production."]
    lines += ["", "Regenerated by `python3 -m eval.run_eval`. Local lexical "
              "retrieval + extractive grounding; no live LLM/channel tested, "
              "no model accuracy claimed."]
    (ROOT / "eval" / "eval-report.md").write_text("\n".join(lines) + "\n")
    print(json.dumps(metrics, indent=2))
    print(f"failures: {len(failures)} -> eval/eval-report.md/.json")
    for f in failures:
        print(" FAIL", f["id"], f["category"], "expected", f["expected_action"],
              "got", f["actual_action"], "top1", f["top1"], "cited", f["cited"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
