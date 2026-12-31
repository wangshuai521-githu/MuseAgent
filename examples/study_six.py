"""Run the original six tasks repeatedly, storing only the public answers and score flags."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if (HERE.parent / "harness.py").is_file():
    sys.path.insert(0, str(HERE.parent))

import reproduce as r


def one():
    rows = []
    for n, qs in [(1, (r.COMPARE, r.FOLLOW, r.AUDIT)), (4, (r.AUDIT, r.STRICT, r.DIRECT))]:
        for row in r.group(n, qs):
            data = row["run"]
            rows.append({"index": row["index"], "task": data["task"], "answer": data["answer"],
                         "calls": data["model_requests"], "ok": row["ok"],
                         "issues": row["issues"], "approvals": row["approvals"],
                         "tools": [dict(name=s.get("name"), body=s.get("args", {}).get("body"))
                                   for s in data["steps"] if s.get("name")]})
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rounds", type=int, default=3, choices=range(1, 11))
    p.add_argument("--out", type=Path, default=Path("eval-results/six-extended.json"))
    args = p.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if not r.Local.ready() or args.out.exists():
        p.error("Install the local model and select a new output file.")
    runs = [one() for _ in range(args.rounds)]
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(runs, f, ensure_ascii=False, indent=2)
    print(sum(item["ok"] for run in runs for item in run), "/", 6 * len(runs))
