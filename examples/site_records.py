"""Export a small, local-file-compatible selection of synthetic results for the website."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
RESULTS = DOCS / "results"
CASES = (("05", "产品型号"), ("11", "含税口径"), ("09", "订单范围"), ("07", "金额单位"))


def render():
    rows = json.loads((RESULTS / "terms.json").read_text(encoding="utf8"))["rows"]
    lookup = {r["id"]: r for r in rows}
    samples = []
    for case, label in CASES:
        a, b = [lookup[case + letter] for letter in "AB"]
        samples.append({
            "label": label, "question": a["question"].removeprefix("查原件，"),
            "records": [dict(source=r["source"], found=r["actual"] == "match",
                             reason=r["answer"].splitlines()[0]) for r in (a, b)],
        })

    pack = json.loads((RESULTS / "evidence-offline.json").read_text(encoding="utf8"))
    pair = [r for r in pack["cases"] if r["id"] in ("valid", "expired")]
    samples.insert(0, {"label": "报价过期", "question": pair[0]["task"].removeprefix("查原件，"),
        "records": [dict(source=r["sources"][0]["body"],
                         found=r["assessment"]["decision"] == "wording_match",
                         reason=r["answer"].splitlines()[0]) for r in pair]})
    trace = json.loads((RESULTS / "loop.json").read_text(encoding="utf8"))
    entries = []
    labels = {"read_file": "读取原件", "search_files": "查找表格",
              "calculate": "执行计算", "csv_summary": "汇总件数"}
    for step in trace["steps"]:
        tool = step["name"]
        result = json.loads(step["output"])
        if tool == "read_file":
            detail = result["name"] + "\n" + result["content"]
        elif tool == "search_files":
            detail = "查询 " + result["keyword"] + "\n" + "\n".join(
                row["name"] + " · " + row["excerpt"] for row in result["matches"])
        elif tool == "calculate":
            detail = result["expression"] + " = " + result["result"]
        elif tool == "csv_summary":
            detail = result["column"] + " = " + result["sum"]
        else:
            raise ValueError("Inspect the new tool before publishing")
        origin = "程序补算" if tool == "calculate" and trace["consumption"]["repair"] else labels[tool]
        entries.append(dict(title=origin, tool=tool, detail=detail))
    entries.append(dict(title="核对后交付", tool="MuseAgent", detail=trace["answer"]))
    data = dict(cases=samples, steps=entries, requests=trace["model_requests"])
    return "const MUSE_EXAMPLES = " + json.dumps(data, ensure_ascii=False, indent=2).replace(
        "<", r"\u003c") + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    dst = DOCS / "cases.js"
    if args.check:
        if dst.read_text(encoding="utf8") != render():
            raise SystemExit("Website data is out of sync with the records")
    else:
        dst.write_text(render(), encoding="utf8", newline="\n")
    print("Website data verified" if args.check else "Website data regenerated")
