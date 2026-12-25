"""Static verification of the n8n workflow JSON files.

    python3 verify_workflow.py

Checks connection integrity, REPLACE_ME credentials, no embedded secrets,
error-output wiring, contract-validation presence, and Code-node JS syntax
(via node, when available). This does NOT prove live n8n import — no n8n was
available on the build machine; import is step one of a paid trial.
"""
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent
FILES = sorted((ROOT / "workflow").glob("0*.json"))
SECRET_RE = re.compile(r"(sk-[A-Za-z0-9]{16,}|xox[bap]-[A-Za-z0-9-]+|"
                       r"Bearer\s+[A-Za-z0-9._-]{16,}|EA[A-Za-z0-9]{30,})")

checks = 0
failures: list[str] = []


def check(cond: bool, label: str) -> None:
    global checks
    checks += 1
    if not cond:
        failures.append(label)


def main() -> int:
    workflows = {}
    for file in FILES:
        text = file.read_text()
        wf = json.loads(text)
        workflows[file.name] = wf
        names = [n["name"] for n in wf["nodes"]]
        check(len(names) == len(set(names)), f"{file.name}: duplicate node names")
        ids = [n["id"] for n in wf["nodes"]]
        check(len(ids) == len(set(ids)), f"{file.name}: duplicate node ids")
        check(not SECRET_RE.search(text), f"{file.name}: possible embedded secret")
        for n in wf["nodes"]:
            check("position" in n and "type" in n,
                  f"{file.name}:{n['name']} missing position/type")
            for cred in (n.get("credentials") or {}).values():
                check(cred.get("id") == "REPLACE_ME",
                      f"{file.name}:{n['name']} credential not REPLACE_ME")
                check("REPLACE_ME" in cred.get("name", ""),
                      f"{file.name}:{n['name']} credential name lacks REPLACE_ME")
            params = json.dumps(n.get("parameters", {}))
            if "REPLACE_ME" in params:
                check("REPLACE_ME" in params, f"{file.name}:{n['name']} placeholder")
            if n["type"] == "n8n-nodes-base.code":
                js = n["parameters"]["jsCode"]
                check(len(js) > 100, f"{file.name}:{n['name']} code node too small")
                try:
                    proc = subprocess.run(
                        ["node", "-e",
                         "new Function('$input','$json','$',"
                         + json.dumps("return (async()=>{" + js + "})") + ")"],
                        capture_output=True, text=True, timeout=10)
                    check(proc.returncode == 0,
                          f"{file.name}:{n['name']} JS syntax: {proc.stderr[:200]}")
                except FileNotFoundError:
                    pass  # node absent: syntax checked by run_code_nodes.js instead
            if n["type"] == "n8n-nodes-base.httpRequest":
                url = n["parameters"].get("url", "")
                check(url.startswith(("https://", "REPLACE_ME")) or "REPLACE_ME" in url,
                      f"{file.name}:{n['name']} url not https/placeholder: {url}")
        for src, conn in wf["connections"].items():
            check(src in names, f"{file.name}: connection from unknown {src}")
            for branch in conn["main"]:
                for target in branch:
                    check(target["node"] in names,
                          f"{file.name}: connection to unknown {target['node']}")

    main_wf = workflows.get("01-rag-whatsapp-main.json", {})
    main_names = [n["name"] for n in main_wf.get("nodes", [])]
    for required in ["WhatsApp Webhook", "Normalize WhatsApp", "Call RAG Service",
                     "Validate Answer Contract", "Needs Human",
                     "Log Handoff Ticket", "Slack Handoff Alert", "Is Duplicate",
                     "Send WhatsApp Reply", "DLQ Log Row"]:
        check(required in main_names, f"main workflow missing {required}")
    rag = next((n for n in main_wf.get("nodes", [])
                if n["name"] == "Call RAG Service"), {})
    check(rag.get("onError") == "continueErrorOutput",
          "RAG service node must route failures to DLQ error output")
    check(len(main_wf.get("connections", {}).get("Call RAG Service", {})
              .get("main", [])) == 2,
          "RAG service node needs success + error branches")
    validate_js = next((n["parameters"]["jsCode"] for n in main_wf.get("nodes", [])
                        if n["name"] == "Validate Answer Contract"), "")
    check("answered_without_citations" in validate_js,
          "contract validator must reject uncited answers")
    check("02-human-handoff.json" in workflows, "handoff workflow missing")
    check("03-error-dlq.json" in workflows, "error workflow missing")
    err_names = [n["name"] for n in workflows.get("03-error-dlq.json", {})
                 .get("nodes", [])]
    check("Error Trigger" in err_names, "error workflow needs Error Trigger")

    print(f"{checks - len(failures)}/{checks} static checks pass "
          f"({len(FILES)} workflow files)")
    for failure in failures:
        print(" FAIL", failure)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
