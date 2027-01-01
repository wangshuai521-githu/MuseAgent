"""Record only tool names, public arguments and results from a synthetic local run."""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
if (HERE.parent / "harness.py").exists():
    sys.path.insert(0, str(HERE.parent))

from harness import ACTIVE, Manager
from models import Local, Transport
from storage import Store
from version import POLICY_HASH

CSV = "批次,件数\n一,17\n二,28\n三,36\n"
OPEN_QUESTION = ("请计算批次.csv 中所有批次的包装材料用量，每件用 23 克。"
                 "请先读取数据再计算，分别给出总件数（件）和包装材料总用量（克），不保存文件。")
QUESTION = ("请计算批次.csv 中所有批次的包装材料用量，每件用 23 克。"
            "请先读表，再调用 calculate 工具计算总用量。最后给出总件数（件）和包装材料总用量（克），不保存文件。")


def record(body=CSV, prompt=QUESTION):
    rounds = []

    class Observer(Transport):
        def complete(self, cfg, key, messages, tools, on_text, on_phase, cancelled, testing=False):
            if cfg["provider"] != "local" or cfg["web"]:
                raise ValueError("Local model only")
            reply, usage = super().complete(cfg, key, messages, tools, on_text, on_phase,
                                            cancelled, testing=testing)
            returned = []
            for message in reversed(messages):
                if message["role"] != "tool":
                    break
                returned.insert(0, json.loads(message["content"]))
            rounds.append({
                "turn": len(rounds) + 1,
                "returned": returned,
                "requested": [item["function"] for item in reply.get("tool_calls", [])],
                "draft": reply.get("content", "") if not reply.get("tool_calls") else "",
            })
            return reply, usage

    if not Local.ready():
        raise SystemExit("Install the Windows model first. Omit --local to inspect the saved trace.")
    with tempfile.TemporaryDirectory() as d:
        db = Store(d)
        db.write("批次.csv", body, kind="file", source="虚构批次")
        manager = Manager(db, Observer)
        try:
            manager.settings.save({"max_steps": 7, "max_seconds": 150})
            rid = manager.start(dict(task=prompt, mode="agent", role="general"))["run"]["id"]
            rev = -1
            while True:
                result = manager.run(rid, rev)
                rev = result["rev"]
                if result.get("same"):
                    continue
                if result.get("pending"):
                    raise RuntimeError("Unexpected approval request, stopped without a write.")
                if result["state"] not in ACTIVE:
                    break
            return dict(question=prompt, source=body, model=result["model"], policy_hash=POLICY_HASH,
                        rounds=rounds, answer=result["answer"], status=result["state"],
                        steps=[{k:s.get(k) for k in ("round","name","state","args","output")}
                               for s in result["steps"] if s.get("name")],
                        consumption=result.get("consumption"), error=result["error"],
                        model_requests=result["model_requests"])
        finally:
            manager.close()
            db.close()


def check_fields(trace):
    """Check total units and packaging material in grams."""
    total = sum(int(row["件数"]) for row in csv.DictReader(io.StringIO(trace["source"])))
    price = total * 23
    clean = trace["answer"].replace(",", "").replace("*", "")
    def contains(n, unit):
        return bool(re.search(r"(?<![\d.])" + str(n) + r"(?:\.0+)?\s*" + unit, clean))
    return {"quantity": contains(total, "件"), "grams": contains(price, "克")}


def verify(trace):
    """For the demonstration we also require a file return and a calculator round trip."""
    total = sum(int(row["件数"]) for row in csv.DictReader(io.StringIO(trace["source"])))
    price = total * 23
    phases = trace["rounds"]
    requests = [(r["turn"], req["name"]) for r in phases for req in r["requested"]]
    csv_turns = [t for t, name in requests if name in {"csv_summary", "read_file"}]
    calc_turns = [t for t, name in requests if name == "calculate"]
    proof = trace.get("consumption") or {}
    if proof.get("formula_source") == "controller" and proof.get("repair") in ("missing_formula", "unbound_formula"):
        calc_turns = [t["round"] for t in trace.get("steps", []) if t["name"] == "calculate"
                      and t["state"] == "done" and t["args"].get("expression") == str(total) + "*23"]
    returned = [(r["turn"], x) for r in phases for x in r["returned"]]
    def same_csv(x):
        if x.get("name") != "批次.csv":
            return False
        if "sum" in x:
            return x.get("column") == "件数" and str(x["sum"]) == str(total)
        lines = x.get("content", "").splitlines()
        return [s.partition(" | ")[2] for s in lines] == trace["source"].splitlines()
    chain = any(
        read < seen <= calc < received
        and same_csv(data) and result.get("result") == str(price)
        for read in csv_turns for seen, data in returned
        for calc in calc_turns for received, result in returned
    )
    return chain and all(check_fields(trace).values()) and trace["status"] == "done"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--local", action="store_true", help="Run the real local model")
    p.add_argument("--open-task", action="store_true", help="No explicit calculator requirement in the prompt")
    p.add_argument("--out", type=Path, help="Create a new local JSON record")
    args = p.parse_args()
    if args.local:
        trace = record(prompt=OPEN_QUESTION if args.open_task else QUESTION)
    else:
        path = HERE.parent / "docs" / "results" / ("loop-open.json" if args.open_task else "loop.json")
        trace = json.loads(path.read_text(encoding="utf-8"))
    if args.out:
        args.out.parent.mkdir(exist_ok=True, parents=True)
        with args.out.open("x", encoding="utf-8") as f:
            json.dump(trace, f, ensure_ascii=False, indent=2)
    print("LIVE LOCAL RUN" if args.local else "SAVED TRACE / NO INFERENCE")
    print(trace["question"])
    for row in trace["rounds"]:
        print(row["turn"], "received:", row["returned"], "requested:", row["requested"])
    print(trace["answer"])
    print("Calculation source:", (trace.get("consumption") or {}).get("formula_source", "legacy"))
    passed = verify(trace)
    print("Numeric fields:", check_fields(trace))
    print("File -> calculator -> two fields:", "PASS" if passed else "REVIEW")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
