"""Crash a disposable Python child at four real persistence boundaries, never the user's app."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from test_runtime import Script, call, reply

from harness import ACTIVE, Manager
from storage import ROOT, Problem, Store, uid


def child(home, stage, edit):
    store = Store(home)
    if edit:
        store.write("核对.md", "第一版")
    method = "edit_file" if edit else "write_file"
    body = {"old": "第一版", "new": "第二版"} if edit else {"body": "第二版"}
    proposal = reply(call(method, name="核对.md", **body))
    manager = Manager(store, Script([proposal, reply(content="已保存。")]))
    original_replace = os.replace

    def at_replace(a, b):
        if stage == "prepared":
            os._exit(37)
        original_replace(a, b)
        if stage == "installed":
            os._exit(37)

    os.replace = at_replace
    original_write = store.write

    def after_commit(*args, **kwargs):
        original_write(*args, **kwargs)
        os._exit(37)

    if stage == "committed":
        store.write = after_commit
    data = manager.start(
        {"task": ("请修改已有成果，再" if edit else "请将本次笔记") + "保存为 核对.md。"}
    )
    rid = data["run"]["id"]
    for _ in range(200):
        r = manager.run(rid)
        if r["pending"]:
            if stage == "waiting":
                os._exit(37)
            manager.control(
                rid, {"action": "allow", "id": r["pending"]["id"], "body": "用户批准的正文"}
            )
            break
        time.sleep(0.01)
    time.sleep(3)
    return 5


def wait_for(manager, rid, waiting=False):
    for _ in range(350):
        r = manager.run(rid)
        if r["state"] not in ACTIVE or (waiting and r.get("pending")):
            return r
        time.sleep(0.01)
    raise AssertionError("run timed out")


class CrashCase(unittest.TestCase):
    def crash(self, where, edit=False):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        run = subprocess.run(
            [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                str(Path(__file__).resolve()),
                tmp.name,
                where,
                str(int(edit)),
            ],
            cwd=ROOT,
            timeout=12,
            capture_output=True,
        )
        self.assertEqual(run.returncode, 37, run.stderr.decode("utf8", errors="replace"))
        return Path(tmp.name)

    def check_committed(self, where, edit):
        path = self.crash(where, edit)
        store = Store(path)
        self.addCleanup(store.close)
        client = Script([])
        manager = Manager(store, client)
        self.addCleanup(manager.close)
        old = store.items("run")[0]
        self.assertEqual(old["state"], "interrupted")
        original = store.find("核对.md")
        t = store.path(original).stat().st_mtime_ns
        self.assertEqual(store.read_back(original), "用户批准的正文")
        self.assertEqual(original["version"], 2 if edit else 1)
        if edit:
            self.assertEqual(store.doc(original["id"], 1)["body"], "第一版")
        result = manager.start({"thread": old["thread"], "resume": old["id"]})
        r = wait_for(manager, result["run"]["id"])
        self.assertEqual(r["state"], "done", r)
        self.assertEqual(r["acceptance"]["verdict"], "passed")
        self.assertEqual(len(r["assets"]), 1)
        self.assertEqual(len(r["receipts"]), 1)
        self.assertTrue(r["receipts"][0]["adjusted"])
        self.assertEqual(r["receipts"][0]["recovered"], where == "installed")
        self.assertEqual(store.path(original).stat().st_mtime_ns, t)
        self.assertEqual(store.find("核对.md")["version"], original["version"])
        self.assertFalse(client.observed)
        self.assertEqual(len(list(path.glob("artifacts/*/*.md"))), 1)

    def test_interrupt_between_replace_and_db_commit(self):
        self.check_committed("installed", False)

    def test_edit_interrupt_between_replace_and_db_commit(self):
        self.check_committed("installed", True)

    def test_interrupt_after_commit_before_receipt(self):
        self.check_committed("committed", False)

    def test_restart_during_review_fresh_token(self):
        path = self.crash("waiting")
        store = Store(path)
        self.addCleanup(store.close)
        pending = store.items("run")[0]["pending"]
        manager = Manager(store, Script([]))
        self.addCleanup(manager.close)
        old = store.items("run")[0]
        self.assertEqual(old["state"], "interrupted")
        self.assertIsNone(old["pending"])
        res = manager.start({"thread": old["thread"], "resume": old["id"]})
        rid = res["run"]["id"]
        refreshed = wait_for(manager, rid, True)["pending"]
        self.assertNotEqual(refreshed["id"], pending["id"])
        self.assertEqual(refreshed["body"], pending["body"])
        with self.assertRaises(Problem):
            manager.control(rid, {"action": "allow", "id": pending["id"]})
        self.assertFalse(store.documents())
        manager.control(rid, {"action": "deny", "id": refreshed["id"]})
        r = wait_for(manager, rid)
        self.assertEqual(r["acceptance"]["verdict"], "declined")
        self.assertFalse(store.documents())

    def test_restart_before_replace_can_never_autosave(self):
        path = self.crash("prepared")
        store = Store(path)
        self.addCleanup(store.close)
        self.assertFalse(store.documents())
        self.assertEqual(store.items("operation")[0]["status"], "aborted")
        client = Script(
            [reply(call("write_file", name="核对.md", body="新提案")), reply(content="已保存。")]
        )
        manager = Manager(store, client)
        self.addCleanup(manager.close)
        old = store.items("run")[0]
        res = manager.start({"thread": old["thread"], "resume": old["id"]})
        rid = res["run"]["id"]
        p = wait_for(manager, rid, True)["pending"]
        self.assertFalse(store.documents())
        manager.control(rid, {"action": "allow", "id": p["id"]})
        r = wait_for(manager, rid)
        self.assertEqual(r["state"], "done")
        self.assertEqual(store.find("核对.md")["body"], "新提案")
        self.assertEqual(len(r["receipts"]), 1)

    def test_restart_respects_external_modifications(self):
        path = self.crash("installed")
        file = next(path.glob("artifacts/*/核对.md"))
        file.write_text("外部修改", encoding="utf8")
        store = Store(path)
        self.addCleanup(store.close)
        manager = Manager(store, Script([]))
        self.addCleanup(manager.close)
        old = store.items("run")[0]
        res = manager.start({"thread": old["thread"], "resume": old["id"]})
        r = wait_for(manager, res["run"]["id"])
        self.assertEqual(r["state"], "failed")
        self.assertIn("冲突", r["error"])
        self.assertEqual(file.read_text(encoding="utf8"), "外部修改")
        self.assertEqual(len(list(path.glob("artifacts/*/*.md"))), 1)

    def test_other_task_cannot_overwrite_approved_version(self):
        with tempfile.TemporaryDirectory() as d:
            store = Store(d)
            try:
                op = {"id": uid(), "root": "one"}
                store.write("甲.md", "第一版", source="run", operation=op)
                with self.assertRaises(Problem):
                    store.write(
                        "甲.md",
                        "同个任务再写",
                        expected=1,
                        source="run",
                        operation={"id": uid(), "root": "one"},
                    )
                with self.assertRaises(Problem):
                    store.write(
                        "甲.md",
                        "其他任务再写",
                        expected=0,
                        source="other",
                        operation={"id": uid(), "root": "two"},
                    )
                self.assertEqual(store.find("甲.md")["version"], 1)
            finally:
                store.close()


if __name__ == "__main__":
    raise SystemExit(child(sys.argv[1], sys.argv[2], bool(int(sys.argv[3]))))
