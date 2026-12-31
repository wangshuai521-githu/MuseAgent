"""Exercise the real MuseDesk loop without a key, a live model or any persistent workspace."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harness import ACTIVE, Manager
from storage import Store

CSV = "批次,件数\n一,17\n二,28\n三,36\n"


class DemoClient:
    """The next response is scripted. Numeric inputs come from actual tool results."""

    def __init__(self, _local):
        self.count = None
        self.price = None

    def interrupt(self):
        pass

    def complete(self, cfg, key, messages, tools, on_text, on_phase, cancelled, testing=False):
        if cfg["provider"] != "local" or cfg["web"]:
            raise RuntimeError("Unexpected provider configuration")
        previous = messages[-1]
        result = json.loads(previous["content"]) if previous["role"] == "tool" else None
        if result is None:
            action, args = "csv_summary", {"name": "批次.csv", "column": "件数"}
        elif "sum" in result:
            self.count = int(result["sum"])
            action, args = "calculate", {"expression": f"{self.count}*23"}
        else:
            self.price = int(result["result"])
            text = f"共 {self.count} 件，需要 {self.price} 克包装材料。"
            return {"role": "assistant", "content": text}, {}
        if action not in {s["function"]["name"] for s in tools}:
            raise RuntimeError("Missing tool")
        call = {"id": "sample_" + action, "type": "function",
                "function": {"name": action, "arguments": json.dumps(args, ensure_ascii=False)}}
        return {"role": "assistant", "content": "", "tool_calls": [call]}, {}


def run():
    with tempfile.TemporaryDirectory() as d:
        db = Store(d)
        manager = Manager(db, DemoClient)
        try:
            db.write("批次.csv", CSV, kind="file", source="虚构批次")
            rid = manager.start({"task": "统计批次.csv 的件数，每件消耗23克包装材料，共需要多少克？不写文件。",
                                 "mode": "agent", "role": "general"})["run"]["id"]
            rev = -1
            while True:
                job = manager.run(rid, rev)
                rev = job["rev"]
                if job.get("same"):
                    continue
                if job.get("pending"):
                    raise RuntimeError("Unexpected approval request")
                if job["state"] not in ACTIVE:
                    break
            steps = [s for s in job["steps"] if s.get("name")]
            assert [s["name"] for s in steps] == ["csv_summary", "calculate"]
            assert all(s["state"] == "done" for s in steps)
            assert job["state"] == "done" and job["model_requests"] == 3, job["status"]
            assert job["answer"] == "共 81 件，需要 1863 克包装材料。", job["answer"]
            assert not job["assets"] and not job["receipts"]
            return job["answer"], steps
        finally:
            manager.close()
            db.close()


if __name__ == "__main__":
    print("离线演示 | 脚本扮演模型，Python 真实执行工具，使用临时工作区。")
    answer, tools = run()
    for step in tools:
        print(step["round"], step["name"], step["output"])
    print("3", answer)
