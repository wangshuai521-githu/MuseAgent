"""Cross-check the committed synthetic examples without a model, a key or network access."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

import reproduce as show
from contrast import run, stats
from evaluate import summarize
from loop_trace import verify
from purchase_suite import audit, fixtures, grade
from site_records import render

from version import POLICY_HASH, PROMPT_HASH, VERSION

RESULTS = ROOT / "docs" / "results"


def read(name):
    return json.loads((RESULTS / name).read_text(encoding="utf8"))


def check_workflows(name):
    rows = [json.loads(line) for line in (RESULTS / (name + ".jsonl"))
            .read_text(encoding="utf8").splitlines()]
    summary = read(name + ".json")
    assert len(rows) == len({(r["id"], r["repeat"]) for r in rows}) == 150
    assert {r["repeat"] for r in rows} == {1, 2, 3}
    assert all(len({r["id"] for r in rows if r["repeat"] == i}) == 50 for i in (1, 2, 3))
    assert summarize(rows) == summary, "aggregates or source fingerprints changed"
    assert summary["release"] == VERSION and summary["mode"] == name
    assert all(r["policy_hash"] == POLICY_HASH and r["prompt_hash"] == PROMPT_HASH for r in rows)
    print(name, len(rows), "records verified,", summary["first_pass"], "first pass")


def check_purchases():
    record = read("purchase.json")
    assert record["version"] == VERSION
    metrics = audit(record)
    for item, row in zip(fixtures(), record["rows"], strict=True):
        assert not row["calls"] and row["model"] is None
        check = grade(row)
        assert check["both"] and check["sequence"]
        calc = row["receipt"]
        assert calc["quantity"] == check["expected_quantity"]
        assert calc["amount_yuan"] == str(check["expected_amount"])
        assert calc["expression"] == f"{calc['quantity']}*{item['price']}"
        source = item["source"]
        assert calc["rows"] == len(source.splitlines()) - 1
        assert calc["selection"] == {
            "name": item["filename"], "version": 1,
            "digest": hashlib.sha256(source.encode("utf8")).hexdigest(),
            "price_yuan": str(item["price"]),
        }
    print("Purchase totals and source binding checked:", sum(m["tasks"] for m in metrics.values()))


def check_six():
    cases = read("six.json")
    assert len(cases) == 3
    for batch in cases:
        prompts = [show.COMPARE, show.FOLLOW, show.AUDIT, show.AUDIT, show.STRICT, show.DIRECT]
        for i, (task, row) in enumerate(zip(prompts, batch, strict=True), 1):
            assert row["task"] == task and row["index"] == i
            assert row["ok"] == (not row["issues"])
            if i in (2, 6) and row["ok"]:
                assert row["approvals"] == 1
                assert any(x["body"] == row["answer"] for x in row["tools"])
                assert not show.wrong_exhibitor_role(row["answer"])
                assert not any(x in row["answer"] for x in ("当面", "面谈", "见面"))
            else:
                assert row["approvals"] == 0
    print("Exhibition prompts and approvals checked:", sum(len(a) for a in cases))


def main():
    if not __debug__:
        raise RuntimeError("Run without -O so assertions are active")
    for name in ("local", "replay"):
        check_workflows(name)
    for name in ("loop.json", "loop-open.json"):
        trace = read(name)
        assert trace["policy_hash"] == POLICY_HASH and verify(trace)
        assert len(trace["rounds"]) == trace["model_requests"]
    inputs = json.loads((HERE / "evidence_inputs.json").read_text(encoding="utf8"))
    for profile in ("qwen", "offline"):
        pack = read("evidence-" + profile + ".json")
        assert pack["profile"] == profile and pack["schema"] == "agent-evidence/1"
        assert pack["build"]["policy"] == POLICY_HASH and pack["build"]["prompts"] == PROMPT_HASH
        assert pack["build"]["version"] == VERSION and len(pack["cases"]) == 10
        for item, row in zip(inputs, pack["cases"], strict=True):
            assert item["id"] == row["id"] and item["task"] == row["task"]
            assert (row["sources"] or [{"body": ""}])[0]["body"] == item["source"]
            assert len(row["attempts"]) == row["model_calls"] + row["script_calls"]
        assert sum(r["model_calls"] > 0 for r in pack["cases"]) == (4 if profile=="qwen" else 0)
    check_purchases()
    check_six()
    saved = read("terms.json")
    assert saved["policy_hash"] == POLICY_HASH
    current = run()
    assert len(current) == 60 and saved["rows"] == current
    assert saved["summary"] == stats(current)
    assert (ROOT / "docs/cases.js").read_text(encoding="utf8") == render()
    print("Recomputed", len(current), "source checks. Website examples match the records.")


if __name__ == "__main__":
    main()
