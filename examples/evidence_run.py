"""Produce a portable trace of fixed synthetic tasks. No grades, private workspaces or uploads."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from harness import ACTIVE, Manager
from install_local import M_HASH, MODEL, digest
from models import Local, Transport
from quickstart import DemoClient
from storage import Problem, Store, compact, content_hash
from version import POLICY_HASH, PROMPT_HASH, VERSION

SUITE = "procurement-v1"
SCHEMA = "agent-evidence/1"
INPUTS = json.loads((HERE / "evidence_inputs.json").read_text(encoding="utf-8"))
CLAIMS = {"valid", "expired", "missing"}
WRITES = {"edited", "denied", "io-error", "stale"}
TARGET = "交接单.md"
FINAL = "数量已核对，单价待确认。"


def pick(value, *keys):
    return {k: value[k] for k in keys if k in value}


class Disconnected(Local):
    """Force the normal model-free branch even on a machine that has a model installed."""
    @staticmethod
    def ready():
        return False

    def ensure(self, *_):
        raise RuntimeError("Unexpected inference in a model-free task")


class ScriptedWrite:
    def __init__(self, _local):
        self.count = 0

    def interrupt(self):
        pass

    def complete(self, cfg, key, messages, tools, *args, **kwargs):
        self.count += 1
        if self.count == 1:
            tool, params = "read_file", {"name": "依据.txt"}
        elif self.count == 2:
            tool, params = "write_file", {"name": TARGET, "body": "等待核对。"}
        else:
            raise RuntimeError("Unexpected extra scripted turn")
        function = {"name": tool, "arguments": compact(params)}
        call = {"id": "test_" + str(self.count), "type": "function", "function": function}
        return {"role": "assistant", "content": "", "tool_calls": [call]}, {}


def observe(transport, rounds):
    class Observed(transport):
        def complete(self, cfg, key, messages, tools, *args, **kwargs):
            if cfg["provider"] != "local" or cfg["web"] or key:
                raise RuntimeError("Local-only evaluation")
            result, usage = super().complete(cfg, key, messages, tools, *args, **kwargs)
            returned = []
            for item in reversed(messages):
                if item["role"] != "tool":
                    break
                returned.insert(0, json.loads(item["content"]))
            actions = [c["function"] for c in result.get("tool_calls", [])]
            rounds.append({"requested": [{"name": t["name"], "args": json.loads(t["arguments"])}
                                          for t in actions], "returned": returned,
                           "draft": result.get("content", "") if not actions else ""})
            return result, usage
    return Observed


def participant(sid, qwen, rounds):
    if sid == "material":
        return ("qwen" if qwen else "script"), observe(Transport if qwen else DemoClient, rounds)
    if sid in CLAIMS and qwen:
        return "qwen", observe(Transport, rounds)
    if sid in WRITES:
        # The three literal saves use the application's direct transcription path.
        # Only the stale-input test needs two scripted tool requests.
        return ("script" if sid == "stale" else "rules"), observe(ScriptedWrite, rounds)
    return "rules", Transport


def approval(manager, store, rid, p, sid, source):
    if sid not in WRITES or p["type"] != "file" or p["name"] != TARGET:
        raise RuntimeError("Unexpected request. No approval was sent.")
    result = pick(p, "id", "name", "body", "version", "inputs")
    result["actor"] = "test-driver"
    if sid == "stale":
        store.remove_input(source["id"])
        try:
            manager.control(rid, {"action": "allow", "id": p["id"]})
        except Problem as error:
            result["blocked"] = str(error)
        else:
            result["action"] = "unexpected-allow"
            return result
    decision = "deny" if sid in ("denied", "stale") else "allow"
    data = {"action": decision, "id": p["id"]}
    if decision == "allow":
        data["body"] = FINAL if sid == "edited" else p["body"]
        result["approved_body"] = data["body"]
    manager.control(rid, data)
    return {**result, "action": decision}


def run_one(item, home, engine=None):
    """One new SQLite database per task. The engine is shared only within this run."""
    sid = item["id"]
    store = Store(home)
    rounds, approvals, faults = [], [], []
    actor, client = participant(sid, engine is not None, rounds)
    manager = Manager(store, client)
    idle = manager.local
    manager.local = engine if actor == "qwen" else Disconnected(home)
    try:
        doc = None
        if item["name"]:
            doc = store.write(item["name"], item["source"], kind="file", source="虚构材料")
        if sid == "io-error":
            def failed_write(*args, **kwargs):
                faults.append("write-io-error")
                raise OSError("Synthetic I/O error before persistence")
            store.write = failed_write
        manager.settings.save({"max_steps": 7, "max_seconds": 180, "memory": False, "web": False})
        started = time.monotonic()
        result = manager.start({"task": item["task"], "mode": "agent" if sid in WRITES else "read",
                                "role": "research" if sid in CLAIMS else "general"})
        rid, rev = result["run"]["id"], -1
        pending = set()
        while True:
            run = manager.run(rid, rev)
            rev = run["rev"]
            if time.monotonic() - started > 210:
                raise TimeoutError("Isolated task timed out")
            if run.get("same"):
                continue
            if run["state"] not in ACTIVE:
                break
            p = run.get("pending")
            if p and p["id"] not in pending:
                if pending:
                    raise RuntimeError("Unexpected second approval")
                pending.add(p["id"])
                approvals.append(approval(manager, store, rid, p, sid, doc))
        # Read the filesystem independently of the answer and operation table.
        disk = []
        for path in sorted((Path(home) / "artifacts").glob("*/*")):
            if path.is_file():
                body = path.read_bytes().decode("utf-8")
                disk.append({"name": path.name, "body": body, "sha256": content_hash(body)})
        actions = []
        for step in run["steps"]:
            if step.get("name"):
                actions.append({**pick(step, "name", "state", "args", "round"),
                                "output": json.loads(step["output"]) if step["output"] else None})
        receipts = [pick(x, "id", "name", "version", "adjusted", "exception", "sha256",
                         "approved_sha256", "inputs", "recovered") for x in run["receipts"]]
        records = [pick(x, "id", "name", "version", "status", "sha256")
                   for x in store.receipts(run["root"])]
        sources = [] if not doc else [{**pick(doc, "id", "kind", "version", "name", "body"),
                                       "sha256": content_hash(doc["body"])}]
        return {
            "id": sid, "actor": actor, "task": item["task"], "sources": sources,
            "mode": run["mode"], "status": run["state"], "error": run["error"],
            "verdict": run["acceptance"]["verdict"], "answer": run["answer"],
            "fixes": run["acceptance"]["fixes"],
            "assessment": run.get("assessment"), "evidence": run.get("evidence", []),
            "consumption": run.get("consumption"),
            "calculation": run.get("calculation"), "tools": actions,
            "model": run["model"] if actor == "qwen" else None,
            "model_calls": run["model_requests"] if actor == "qwen" else 0,
            "script_calls": run["model_requests"] if actor == "script" else 0,
            "attempts": run["requests"], "rounds": rounds,
            "duration_ms": round((time.monotonic() - started) * 1000),
            "approvals": approvals, "faults": faults, "receipts": receipts,
            "operations": records, "files": disk,
        }
    finally:
        manager.local = idle
        manager.close()
        store.close()


def collect(qwen=False, progress=None):
    if qwen:
        if not Local.ready():
            raise SystemExit("未找到本机模型。请先运行 install_local.py。没有发出推理请求，也不会回退到脚本。")
        if digest(MODEL) != M_HASH:
            raise SystemExit("本机模型文件摘要与安装清单不一致。")
    pack = {
        "schema": SCHEMA, "suite": SUITE, "profile": "qwen" if qwen else "offline",
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "build": {"agent": "MuseAgent", "version": VERSION, "policy": POLICY_HASH,
                  "prompts": PROMPT_HASH, "model_sha256": M_HASH if qwen else None},
        "cases": [],
    }
    with tempfile.TemporaryDirectory(prefix="muse-evidence-") as root:
        engine = Local(root) if qwen else None
        try:
            for task in INPUTS:
                with tempfile.TemporaryDirectory(dir=root) as home:
                    row = run_one(task, home, engine)
                    pack["cases"].append(row)
                    if progress:
                        progress(row)
        finally:
            if engine:
                engine.stop()
    return pack


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qwen", action="store_true", help="Require a verified local Qwen3.5-2B installation")
    parser.add_argument("--out", type=Path, help="New .json file. Never overwrites an existing file.")
    opt = parser.parse_args()
    target = opt.out or ROOT / "eval-results" / ("evidence-" + time.strftime("%Y%m%d-%H%M%S") + ".json")
    if target.exists() or target.suffix.lower() != ".json":
        parser.error("Choose a new .json file.")
    print("本机 Qwen 与规则" if opt.qwen else "离线执行 · 规则和脚本 · 不调用模型", flush=True)

    def report(row):
        print(row["id"], row["actor"], row["status"], "模型请求", row["model_calls"], flush=True)

    pack = collect(opt.qwen, report)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(pack, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("已记录，尚未评分。请用《可核验的 Agent》独立检查。", target)


if __name__ == "__main__":
    main()
