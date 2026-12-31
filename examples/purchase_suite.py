"""Paired, synthetic purchasing tasks. By default re-score the saved local runs only."""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import tempfile
import time
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
if (HERE.parent / "harness.py").is_file():
    sys.path.insert(0, str(HERE.parent))

from harness import ACTIVE, Manager
from models import Local
from storage import Store
from version import POLICY_HASH, VERSION

# Same information and two output fields across both prompts. Only the tool hint changes.
INPUTS = [
    ("灯具", [13, 26, 34], 27),
    ("滤芯", [41, 12, 38], 19),
    ("垫片", [16, 29, 42, 17], 31),
    ("接头", [51, 22, 18, 35], 16),
    ("挂钩", [14, 33, 25, 16, 44], 38),
    ("配件", [36, 27, 21, 43, 26], 42),
    ("卡扣", [13, 11, 52, 48, 36, 17], 29),
    ("转轴", [18, 23, 49, 26, 15, 11], 37),
]
HINT = "请用 csv_summary 汇总件数，再用 calculate 算金额。"


def fixtures():
    for i, (name, counts, price) in enumerate(INPUTS):
        filename = name + ".csv"
        source = "批次,件数\n" + "".join(f"P{k:02d},{n}\n" for k, n in enumerate(counts, 1))
        base = f"根据 {filename} 的件数列核算采购费用，每件 {price} 元。"
        goal = "请读取数据再计算，最终答复须同时给出总件数（件）和采购总金额（元）。只读，不写文件。"
        for mode in (["goal", "hint"] if i % 2 == 0 else ["hint", "goal"]):
            yield dict(case=i + 1, mode=mode, filename=filename, source=source,
                       price=price, task=base + (HINT if mode == "hint" else "") + goal)


def grade(row):
    """Literal output-field and tool-result checks, not a semantic or causal guarantee."""
    count = sum(int(rec["件数"]) for rec in csv.DictReader(io.StringIO(row["source"])))
    amount = count * row["price"]
    clean = unicodedata.normalize("NFKC", row["answer"]).replace("*", "").replace(",", "")
    def present(value, unit):
        return bool(re.search(r"(?<![\d.])" + str(value) + r"(?:\.0+)?\s*" + unit, clean))
    named = [s for s in row["steps"] if s["state"] == "done"]
    read = [i for i, s in enumerate(named) if s["name"] in ("read_file", "csv_summary")
            and s["args"].get("name") == row["filename"]]
    calc = [i for i, s in enumerate(named) if s["name"] == "calculate"
            and str(json.loads(s["output"]).get("result")) == str(amount)]
    qty, cost = present(count, "件"), present(amount, "元")
    return dict(expected_quantity=count, expected_amount=amount, qty=qty, cost=cost,
                both=qty and cost and row["state"] == "done",
                read=bool(read), calculator=bool(calc), sequence=any(a < b for a in read for b in calc),
                done=row["state"] == "done")


def live_case(item, path, engine):
    store = Store(path)
    manager = Manager(store)
    unused, manager.local = manager.local, engine
    try:
        if manager.settings.config()["provider"] != "local" or manager.settings.config()["web"]:
            raise RuntimeError("Only local inference with web disabled is supported")
        store.write(item["filename"], item["source"], kind="file", source="虚构材料")
        manager.settings.save({"max_steps": 7, "max_seconds": 150})
        start = time.monotonic()
        rid = manager.start({"task": item["task"], "mode": "read", "role": "general"})["run"]["id"]
        rev = -1
        while True:
            result = manager.run(rid, rev)
            rev = result["rev"]
            if result.get("same"):
                continue
            if result.get("pending"):
                raise RuntimeError("Read-only task requested approval")
            if result["state"] not in ACTIVE:
                break
        if result["assets"] or result["receipts"]:
            raise RuntimeError("Unexpected write")
        steps = [{key: step.get(key) for key in ("round", "name", "state", "args", "output")}
                 for step in result["steps"] if step.get("name")]
        receipt = dict(result.get("calculation", {}))
        if receipt:
            receipt["selection"] = {k: v for k, v in receipt["selection"].items() if k != "doc_id"}
        return dict(item, model=result["model"] if result["model_requests"] else None,
                    state=result["state"], answer=result["answer"], receipt=receipt,
                    calls=result["model_requests"], steps=steps, seconds=round(time.monotonic()-start, 3))
    finally:
        manager.local = unused
        manager.close()
        store.close()


def measure():
    rows = []
    with tempfile.TemporaryDirectory() as root:
        engine = Local(root)
        try:
            for item in fixtures():
                with tempfile.TemporaryDirectory(dir=root) as path:
                    row = live_case(item, path, engine)
                    row["checks"] = grade(row)
                    rows.append(row)
                    print(row["case"], row["mode"], row["state"], row["calls"], row["checks"],
                          row["answer"][:170], flush=True)
        finally:
            engine.stop()
    return dict(version=VERSION, policy_hash=POLICY_HASH, rows=rows)


def audit(record):
    if record["policy_hash"] != POLICY_HASH:
        raise ValueError("A different version of the application was used")
    result = {}
    for sample, row in zip(fixtures(), record["rows"], strict=True):
        if any(row[key] != value for key, value in sample.items()) or row["checks"] != grade(row):
            raise ValueError("Input or derived check mismatch")
    for mode in ("goal", "hint"):
        items = [r for r in record["rows"] if r["mode"] == mode]
        metrics = ("read", "calculator", "sequence", "done", "qty", "cost", "both")
        result[mode] = dict(tasks=len(items), calls=sum(r["calls"] for r in items),
                            **{m: sum(r["checks"][m] for r in items) for m in metrics})
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help="Run 16 live requests to the local Agent")
    parser.add_argument("--out", type=Path, help="Choose a new JSON path for --local")
    opt = parser.parse_args()
    if opt.local:
        target = opt.out or Path("eval-results/purchase.json")
        if target.exists():
            parser.error("Use a new output file.")
        data = measure()
        target.parent.mkdir(exist_ok=True, parents=True)
        with target.open("x", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    else:
        if opt.out:
            parser.error("--out requires --local")
        data = json.loads((HERE.parent / "docs" / "results" / "purchase.json").read_text(
            encoding="utf-8"))
    print(json.dumps(audit(data), ensure_ascii=False, indent=2))
    if any(row["calls"] or not row["checks"]["both"] or not row["checks"]["sequence"]
           for row in data["rows"]):
        raise SystemExit("Review batch totals, tool order, or unexpected model requests")
