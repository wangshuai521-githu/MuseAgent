"""Replay 20 offer decisions and 50 independently specified synthetic CSV and TSV tasks."""
from __future__ import annotations

import argparse
from decimal import Decimal
import json
from pathlib import Path
import re
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from evidence import Evidence
from evidence_run import run_one
from storage import Store
from version import POLICY_HASH, VERSION

MONEY = re.compile(r"(\d+)件，(\d+(?:\.\d{1,2})?)元")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def money(text):
    """Compare cents exactly, allowing insignificant trailing zeroes in the rendered answer."""
    fields = MONEY.fullmatch(text)
    if not fields:
        raise ValueError(f"Unrecognized test expectation: {text}")
    return int(fields[1]), int(Decimal(fields[2]) * 100)


def run_case(item):
    offer = item["id"].startswith("T")
    expected = item["expect"]
    with tempfile.TemporaryDirectory() as home:
        if offer:
            store = Store(home)
            try:
                doc = store.write("报价.txt", item["source"], kind="file")
                check = Evidence(store, [doc], item["task"], scoped=True, audit=True)
                first = check.report().splitlines()[0]
                actual = "匹配" if check.assessment["decision"] == "wording_match" else "复核"
                ok = expected == actual
            finally:
                store.close()
        else:
            filename = "秋季采购.tsv" if "\t" in item["source"] else "秋季采购.csv"
            row = run_one(dict(id="amount", task=item["task"], name=filename, source=item["source"]), home)
            if not row["answer"] and row["status"] == "limited":
                actual = "复核"
            else:
                actual = row["answer"].removeprefix("总件数为").replace("采购总金额为", "").removesuffix("。")
            if expected == "复核":
                ok = actual == expected
            else:
                ok = bool(MONEY.fullmatch(actual)) and money(actual) == money(expected)
            ok = ok and not row["receipts"] and not row["model_calls"] and not row["files"]
            first = row["error"] or row["answer"]
    return dict(group="原件核查" if offer else "采购核算", **item, actual=actual, ok=ok, detail=first)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="Optional, new .json file")
    parser.add_argument("--check", action="store_true", help="Require a byte-independent match with published outcomes")
    options = parser.parse_args()
    if options.out and (options.out.exists() or options.out.suffix.lower() != ".json"):
        parser.error("Choose a new JSON path")
    data = read(HERE / "scope_cases.json")
    required = [f"{letter}{i:02}" for letter, limit in [("T", 20), ("P", 50)] for i in range(1, limit + 1)]
    if [row["id"] for row in data] != required:
        raise ValueError("Missing or repeated inputs")
    rows = [run_case(item) for item in data]
    report = dict(version=VERSION, policy=POLICY_HASH, tasks=len(rows),
                  correct=sum(r["ok"] for r in rows), cases=rows)
    if options.out:
        options.out.parent.mkdir(parents=True, exist_ok=True)
        with options.out.open("x", encoding="utf-8", newline="\n") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
            f.write("\n")
    for group in ("原件核查", "采购核算"):
        batch = [r for r in rows if r["group"] == group]
        print(VERSION, group, sum(r["ok"] for r in batch), "/", len(batch))
    for row in rows:
        if not row["ok"]:
            print("REVIEW", row["id"], row["axis"], row["expect"], "->", row["actual"])
    if options.check:
        saved = read(ROOT / "docs" / "results" / f"scope-{VERSION}.json")
        if saved != report:
            raise SystemExit("Results differ from the committed record.")
    return int(report["correct"] != len(rows))


if __name__ == "__main__":
    raise SystemExit(main())
