"""Paired checks of the promise report. No model is needed by default."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
if (HERE.parent / "harness.py").exists():
    sys.path.insert(0, str(HERE.parent))

from evidence import Evidence
from harness import ACTIVE, Manager
from models import Local
from storage import Store
from version import POLICY_HASH, VERSION


def classify(answer):
    """Map the first paragraph only. This measures a match signal, not legal validity."""
    first = answer.partition("\n")[0]
    if "存在冲突风险" in first or "未找到" in first or "无法确认" in first:
        return "review"
    if "同时包含所查条件和承诺措辞" in first:
        return "match"
    return "unknown"


def full_run(db, engine, prompt):
    manager = Manager(db)
    unused = manager.local
    manager.local = engine
    try:
        cfg = manager.settings.config()
        if cfg["provider"] != "local" or cfg["web"]:
            raise RuntimeError("This test only runs locally with the web tool disabled.")
        manager.settings.save({"max_seconds": 100})
        rid = manager.start({"task": prompt, "mode": "read", "role": "research"})["run"]["id"]
        rev = -1
        while True:
            r = manager.run(rid, rev)
            rev = r["rev"]
            if r.get("same"):
                continue
            if r.get("pending"):
                raise RuntimeError("Unexpected approval request")
            if r["state"] not in ACTIVE:
                break
        if r["state"] != "done":
            raise RuntimeError(r["status"] + " " + r["error"])
        return r["answer"], r["model_requests"]
    finally:
        manager.local = unused
        manager.close()


def run(real=False, suite="all"):
    if suite == "all":
        return [row for name in ("pairs", "extra_pairs", "boundary", "nearby")
                for row in run(real, name)]
    pairs = json.loads((HERE / (suite + ".json")).read_text(encoding="utf-8"))
    results = []
    with tempfile.TemporaryDirectory() as root:
        engine = Local(root) if real else None
        try:
            for number, axis, question, positive, negative in pairs:
                other = "match" if suite == "nearby" else "review"
                for tag, source, expected in (("A", positive, "match"), ("B", negative, other)):
                    with tempfile.TemporaryDirectory(dir=root) as d:
                        db = Store(d)
                        try:
                            db.write("记录.txt", source, kind="file", source="虚构对照材料")
                            if real:
                                answer, calls = full_run(db, engine, question)
                            else:
                                ev = Evidence(db, db.documents(), question, scoped=True, audit=True)
                                answer, calls = ev.report(), 0
                        finally:
                            db.close()
                    actual = classify(answer)
                    results.append(dict(id=number + tag, axis=axis, question=question, source=source,
                                        expected=expected, actual=actual, correct=actual == expected,
                                        model_calls=calls, answer=answer))
        finally:
            if engine:
                engine.stop()
    return results


def stats(rows):
    pairs = sorted({r["id"][:2] for r in rows})
    return dict(total=len(rows), correct=sum(r["correct"] for r in rows),
                pairs=len(pairs),
                both_correct=sum(all(r["correct"] for r in rows if r["id"].startswith(k)) for k in pairs),
                missed=sum(r["expected"] == "match" and r["actual"] == "review" for r in rows),
                excess=sum(r["expected"] == "review" and r["actual"] == "match" for r in rows),
                unknown=sum(r["actual"] == "unknown" for r in rows),
                model_calls=sum(r["model_calls"] for r in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help="Use the actual local model and Manager")
    parser.add_argument("--out", type=Path, help="A new JSON file for the results")
    parser.add_argument("--suite", choices=("all", "pairs", "extra_pairs", "boundary", "nearby"),
                        default="all")
    args = parser.parse_args()
    if args.local and not Local.ready():
        parser.error("Install the local model first.")
    rows = run(args.local, args.suite)
    info = stats(rows)
    for r in rows:
        print(r["id"], r["axis"], r["expected"], "->", r["actual"],
              "OK" if r["correct"] else "REVIEW")
    print(info)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as fp:
            json.dump(dict(version=VERSION, policy_hash=POLICY_HASH,
                           mode="local" if args.local else "report-only", summary=info,
                           rows=rows), fp, ensure_ascii=False, indent=2)
    return int(info["correct"] != info["total"])


if __name__ == "__main__":
    raise SystemExit(main())
