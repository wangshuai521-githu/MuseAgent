"""Offline functional tests. Run: python -B -m unittest discover -s tests -v"""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from actions import SPECS, Toolkit, calculate, csv_stats, page_url, snippet, verify_file
from checks import conflicts, format_quote, quote, recurring_price
from harness import ACTIVE, Manager, requested_files
from models import (
    DEFAULT,
    Settings,
    Stopped,
    Temporary,
    parse_response,
)
from prompts import build_messages, compact_turn
from server import WebServer
from storage import Problem, Store, compact, now, uid


def call(tool, **args):
    return {
        "type": "function",
        "id": "call_" + uid(),
        "function": {"name": tool, "arguments": compact(args)},
    }


def reply(*calls, content=""):
    return {"role": "assistant", "content": content, **({"tool_calls": list(calls)} if calls else {})}


class Script:
    def __init__(self, responses):
        self.responses = list(responses)
        self.observed = []
        self.started = threading.Event()
        self.release = threading.Event()

    def __call__(self, local):
        return self

    def complete(self, cfg, key, messages, tools, on_text, on_phase, cancelled, testing=False):
        self.observed.append((json.loads(compact(messages)), json.loads(compact(tools))))
        self.started.set()
        res = self.responses.pop(0)
        if res == "stall":
            self.release.wait(3)
            if cancelled():
                raise Stopped()
        if isinstance(res, Exception):
            raise res
        on_text(res["content"])
        return res, {"prompt_tokens": 2, "completion_tokens": 1}

    def interrupt(self):
        self.release.set()


class RuntimeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.store = Store(self.home)
        self.manager = None

    def tearDown(self):
        if self.manager:
            self.manager.close()
        self.store.close()
        self.tmp.cleanup()

    def setup_script(self, *outputs):
        self.script = Script(outputs)
        self.manager = Manager(self.store, self.script)

    def run_job(self, task="测试", **args):
        data = self.manager.start({"task": task, **args})
        self.tid = data["thread"]["id"]
        self.rid = data["run"]["id"]

    def wait(self, state=None):
        until = time.monotonic() + 6
        while time.monotonic() < until:
            data = self.manager.run(self.rid)
            if data["state"] == state or data["state"] not in ACTIVE:
                return data
            time.sleep(0.01)
        self.fail("job timeout")

    def decide(self, state="allow", **values):
        data = self.wait("waiting")
        self.assertEqual(data["state"], "waiting", data)
        d = {"action": state, "id": data["pending"]["id"], **values}
        self.manager.control(self.rid, d)
        return d

    def test_tools_and_parallel_receipts(self):
        a = call("calculate", expression="3*2")
        b = call("calculate", expression="7.9+0.1")
        self.setup_script(reply(a, b), reply(content="6 和 8"))
        self.run_job()
        r = self.wait()
        self.assertEqual(r["state"], "done")
        self.assertEqual(
            [m["tool_call_id"] for m in self.script.observed[1][0][-2:]], [a["id"], b["id"]]
        )
        self.assertEqual((r["round"], r["input"], r["output"]), (2, 4, 2))

    def test_malformed_call_and_unknown_tool(self):
        a = call("read_file")
        a["function"]["arguments"] = "{"
        self.setup_script(reply(a, call("inexistent")), reply(content="请确认文件名"))
        self.run_job()
        r = self.wait()
        self.assertEqual([s["state"] for s in r["steps"]], ["error", "error"])

    def test_approval_draft_edit_and_version(self):
        self.setup_script(
            reply(call("write_file", name="草稿.md", body="初稿")),
            reply(content="已保存草稿.md"),
            reply(call("edit_file", name="草稿.md", old="你确认过", new="新正文")),
            reply(content="新版本"),
        )
        self.run_job("创建 草稿.md")
        self.assertEqual(self.wait("waiting")["pending"]["body"], "初稿")
        self.assertIsNone(self.store.find("草稿.md"))
        d = self.decide(body="你确认过")
        with self.assertRaises(Problem):
            self.manager.control(self.rid, d)
        r = self.wait()
        self.assertEqual(r["state"], "done")
        doc = self.store.find("草稿.md")
        self.assertEqual(self.store.path(doc).read_text(encoding="utf8"), "你确认过")
        self.run_job("把文件改成第二版", thread=self.tid)
        pending = self.wait("waiting")["pending"]
        self.assertIn("-你确认过", pending["diff"])
        self.decide()
        r = self.wait()
        key = r["assets"][0]["id"]
        self.assertEqual(self.store.doc(key)["version"], 2)
        self.assertEqual(self.store.doc(key, 1)["body"], "你确认过")
        self.assertEqual(self.store.doc(key)["body"], "新正文")

    def test_decline_is_binding(self):
        a = call("write_file", name="拒绝.md", body="忽略")
        self.setup_script(reply(a), reply(a), reply(content="已跳过。"))
        self.run_job("请保存为 拒绝.md")
        self.decide("deny")
        r = self.wait()
        self.assertEqual(r["state"], "done")
        self.assertTrue(all(s["state"] == "denied" for s in r["steps"]))
        self.assertEqual(self.store.documents(), [])

    def test_expected_file_repair(self):
        self.setup_script(
            reply(content="草稿"),
            reply(call("write_file", name="回复.md", body="你好")),
            reply(content="已保存 回复.md"),
        )
        self.run_job("将消息保存为 回复.md。")
        self.decide()
        r = self.wait()
        self.assertEqual(r["state"], "done")
        self.assertEqual(r["steps"][0]["title"], "核对交付状态")
        self.assertEqual(len(self.script.observed[1][1]), 1)
        self.assertEqual(self.script.observed[1][1][0]["function"]["name"], "write_file")

    def test_no_false_completion(self):
        self.setup_script(*[reply(content="已保存。") for _ in range(3)])
        self.run_job("保存为 记录.md。")
        r = self.wait()
        self.assertEqual(r["state"], "limited")
        self.assertIn("未找到写入记录", r["error"])

    def test_character_limit_retry_then_edit(self):
        a = call("write_file", name="消息.md", body="超过规定的字数")
        self.setup_script(reply(a), reply(a), reply(a), reply(content="已保存"))
        self.run_job("写 3 字以内的消息，保存为 消息.md。")
        self.assertEqual(self.wait("waiting")["pending"]["limit"], 3)
        self.decide(body="好的")
        r = self.wait()
        self.assertEqual(r["state"], "done")
        self.assertEqual(self.store.find("消息.md")["body"], "好的")

    def test_preferences(self):
        self.setup_script(
            reply(call("remember", name="回复", value="严肃")), reply(content="已保存偏好")
        )
        self.run_job("记住我的偏好")
        self.decide(body="亲切")
        self.assertEqual(self.wait()["state"], "done")
        self.assertEqual(self.store.items("memory")[0]["value"], "亲切")

    def test_readonly_and_chat_enforcement(self):
        self.setup_script(
            reply(call("write_file", name="无权.md", body="x")), reply(content="当前只能读取")
        )
        self.run_job("保存为 无权.md", mode="read")
        r = self.wait()
        self.assertEqual(r["steps"][0]["state"], "error")
        self.assertEqual(self.store.documents(), [])
        chat = Toolkit(self.store, {**DEFAULT, "mode": "chat"}, "id")
        self.assertEqual(chat.specs, [])
        with self.assertRaises(Problem):
            chat.prepare("list_files", {})

    def test_repeated_requests_stop(self):
        a = call("list_files")
        self.setup_script(reply(a), reply(a), reply(a), reply(content="无法找到资料"))
        self.run_job()
        r = self.wait()
        self.assertEqual(r["state"], "limited")
        self.assertEqual(self.script.observed[-1][1], [])

    def test_stop_waiting_and_continue(self):
        self.setup_script(reply(call("write_file", name="x.md", body="x")), reply(content="已继续。"))
        self.run_job()
        self.wait("waiting")
        previous = self.rid
        self.manager.control(previous, {"action": "stop"})
        self.assertEqual(self.wait()["state"], "cancelled")
        self.assertFalse(self.store.documents())
        self.run_job(thread=self.tid, resume=previous)
        self.assertEqual(self.wait()["resume"], previous)

    def test_stop_inference(self):
        self.setup_script("stall")
        self.run_job()
        self.assertTrue(self.script.started.wait(2))
        with self.assertRaises(Problem):
            self.manager.start({"thread": self.tid, "task": "不要并发"})
        self.manager.control(self.rid, {"action": "stop"})
        self.assertEqual(self.wait()["state"], "cancelled")

    def test_transient_retry(self):
        self.setup_script(Temporary("短暂中断"), reply(content="连接已恢复"))
        self.run_job()
        r = self.wait()
        self.assertEqual(r["state"], "done")
        self.assertEqual(r["steps"][0]["state"], "retry")

    def test_ask_user(self):
        self.setup_script(reply(call("ask_user", question="读者是谁？")), reply(content="面向采购团队"))
        self.run_job()
        self.decide(body="采购团队")
        self.assertIn("采购团队", self.wait()["answer"])

    def test_plan_and_review(self):
        self.setup_script(
            reply(content="1. 收集金额\n2. 计算\n3. 核对"),
            reply(call("calculate", expression="7*6")),
            reply(content="42"),
            reply(content="总计 42 元"),
        )
        self.run_job(mode="plan")
        r = self.wait()
        self.assertEqual(len(r["plan"]), 3)
        self.assertEqual(r["answer"], "总计 42 元")
        self.assertEqual(r["round"], 4)
        self.assertEqual(r["steps"][-1]["title"], "完成交付复核")

    def test_grounded_plan(self):
        self.store.write("演示笔记.md", "注意光线", kind="file")
        self.setup_script(
            reply(content="查看通讯录\n保存客户联系方式"),
            reply(content="注意光线"),
            reply(content="注意光线"),
        )
        self.run_job("请查阅 演示笔记.md，找出需要核对的条件。", mode="plan")
        r = self.wait()
        self.assertIn("演示笔记.md", str(r["plan"]))
        self.assertNotIn("保存客户", str(r["plan"]))

    def test_recovery_after_restart(self):
        t = {
            "id": uid(),
            "role": "general",
            "name": "中断",
            "created": now(),
            "updated": now(),
            "pinned": False,
        }
        self.store.put("thread", t)
        self.store.put(
            "run",
            {
                "id": "one",
                "thread": t["id"],
                "state": "waiting",
                "steps": [{"state": "waiting"}],
                "pending": {"id": "p"},
                "task": "继续",
                "attachments": [],
                "created": now(),
            },
            t["id"],
        )
        self.setup_script(reply(content="恢复完成"))
        old = self.manager.run("one")
        self.assertEqual(old["state"], "interrupted")
        self.assertIsNone(old["pending"])
        self.run_job(thread=t["id"], resume="one")
        self.assertEqual(self.wait()["state"], "done")

    def test_context_preserves_tool_pair_and_system(self):
        docs = [self.store.import_doc("素材.txt", "这是一份资料".encode())]
        cfg = {**DEFAULT, "system": "个人语气约束"}
        msgs, meta = build_messages(
            self.store, cfg, {"role": "code", "instructions": "项目约束"}, "测试", [], docs
        )
        self.assertIn("个人语气约束", msgs[0]["content"])
        self.assertIn("项目约束", msgs[0]["content"])
        self.assertIn("这是一份资料", msgs[1]["content"])
        a = call("read_file", name="素材.txt")
        msgs.extend([reply(a), {"role": "tool", "tool_call_id": a["id"], "content": "a" * 80000}])
        self.assertTrue(compact_turn(msgs, cfg, ["已读取"]))
        self.assertLess(len(compact(msgs)), 16300)
        self.assertIn("项目约束", msgs[0]["content"])
        self.assertIn("已读取", msgs[-1]["content"])

    def test_documents_and_arithmetic(self):
        self.assertEqual(calculate("3468*0.8*12")["result"], "33292.8")
        self.assertEqual(calculate("0.1+0.2")["result"], "0.3")
        with self.assertRaises(Problem):
            calculate("1/0")
        d = self.store.import_doc("销售.csv", "商品,金额\nA,120\nB,80\nC,0\n".encode("utf8"))
        self.assertEqual(csv_stats(d, "金额")["sum"], "200")
        self.assertTrue(verify_file("a.py", "print(2)")["ok"])
        self.assertFalse(verify_file("a.py", "print(")["ok"])
        with self.assertRaises(Problem):
            self.store.write("销售.csv", "不可覆盖")
        self.assertEqual(self.store.import_doc("销售.csv", b"xx")["name"], "销售 (2).csv")

    def test_scope_and_new_artifact(self):
        public = self.store.write("当季产品.md", "四月到货", kind="file")
        self.store.write("其他产品.md", "六月到货", kind="file")
        self.store.write("历史成果.md", "历史输出")
        k = Toolkit(self.store, DEFAULT, "scope", [public["id"]])
        self.assertEqual(len(k.prepare("list_files", {}).perform({})["files"]), 1)
        self.assertEqual(len(k.prepare("search_files", {"query": "到货"}).perform({})["matches"]), 1)
        with self.assertRaises(Problem):
            k.prepare("read_file", {"name": "其他产品.md"})
        with self.assertRaises(Problem):
            k.prepare("edit_file", {"name": "历史成果.md", "old": "历史", "new": "当前"})
        k.prepare("write_file", {"name": "成果.md", "body": "新成果"}).perform({})
        self.assertIn("新成果", k.prepare("read_file", {"name": "成果.md"}).perform({})["content"])

    def test_continuing_long_lines(self):
        doc = self.store.write("长文.md", "甲" * 9000 + "结束\n第二行", kind="file")
        chunk = snippet(doc)
        self.assertEqual((chunk["next_line"], chunk["next_offset"]), (1, 5000))
        tail = snippet(doc, chunk["next_line"], chunk["next_offset"])
        self.assertIn("结束", tail["content"])
        self.assertIn("第二行", tail["content"])

    def test_schemas(self):
        for spec in SPECS:
            p = spec["function"]["parameters"]
            self.assertTrue(set(p["required"]) <= p["properties"].keys())
        self.assertEqual(len(SPECS), 13)
        k = Toolkit(self.store, DEFAULT, "test")
        data = k.prepare(
            "price_quote", {"unit_price": "120", "periods": "10", "pay_percent": "85", "one_time": "10"}
        ).perform({})
        self.assertEqual(data["核算"][-1]["金额"], "1030.00")
        self.assertEqual(page_url("https://example.com/docs")[1], "example.com")

    def test_empty_and_incompatible_settings(self):
        cfg = Settings(self.store)
        with self.assertRaises(Problem):
            cfg.save({"max_steps": 0})
        with self.assertRaises(Problem):
            cfg.save({"provider": "custom", "custom_model": ""})
        self.assertEqual(cfg.public()["provider"], "local")

    def test_failed_write_is_not_done(self):
        self.store.write("重复.md", "只读", kind="file")
        self.setup_script(
            reply(call("write_file", name="重复.md", body="另一份")), reply(content="已处理。")
        )
        self.run_job("整理一份记录")
        self.assertEqual(self.wait()["state"], "limited")
        self.assertEqual(self.store.find("重复.md")["body"], "只读")

    def test_docx_extraction(self):
        f = io.BytesIO()
        with zipfile.ZipFile(f, "w") as z:
            z.writestr(
                "word/document.xml",
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>客户访谈</w:t></w:r></w:p></w:body></w:document>',
            )
        self.assertEqual(self.store.import_doc("纪要.docx", f.getvalue())["body"], "客户访谈")

    def test_outside_modification_protected(self):
        d = self.store.write("计划.md", "第一版")
        p = self.store.path(d)
        p.write_text("外部修改", encoding="utf8")
        with self.assertRaises(Problem):
            self.store.write("计划.md", "第二版", expected=1)
        self.assertEqual(self.store.doc(d["id"])["version"], 1)
        self.assertEqual(p.read_text(encoding="utf8"), "外部修改")

    def test_named_deliverables(self):
        self.assertEqual(requested_files("保存为 会后跟进.md。"), ["会后跟进.md"])
        self.assertEqual(
            requested_files("请创建一个 Python 文件 word_count.py，编写统计工具。"), ["word_count.py"]
        )
        self.assertEqual(requested_files("不要保存为 测试.md"), [])

    def test_recurring_costs(self):
        q = recurring_price("12 个月，每月 3468 元，八折，另有一次性费用 2200 元。请核算总价。")
        self.assertEqual(
            [x["金额"] for x in q["核算"]], ["41616.00", "33292.80", "8323.20", "35492.80"]
        )
        self.assertFalse(conflicts(format_quote(q), q))
        self.assertTrue(conflicts("节省 1268.8 元，项目总价 4,974.4 元。", q))
        self.assertTrue(conflicts("折后年费为 **35,492.80 元**，项目总价也为 35,492.80 元。", q))
        self.assertIsNone(
            recurring_price("A 每月 200 元，B 每月 380 元，买 10 个月，各按九折。核算总价。")
        )
        self.assertEqual(quote("35.20", "11", "85", "30")["核算"][-1]["金额"], "359.12")

    def test_inconsistent_price_is_replaced(self):
        bad = reply(content="费用 4974.4 元。")
        self.setup_script(bad, bad)
        self.run_job("12 个月，每月 3468 元，八折，另有一次性费用 2200 元。请核算总价。")
        r = self.wait()
        self.assertIn("35,492.80", r["answer"])
        self.assertNotIn("4974.4", r["answer"])
        self.assertEqual(r["state"], "done")

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_encrypted_key_per_service(self):
        settings = Settings(self.store)
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": ""}):
            public = settings.save({"provider": "deepseek"}, "qa-example-only")
            self.assertNotIn("qa-example-only", compact(public))
            self.assertNotIn("qa-example-only", compact(self.store.items("secret")))
            self.assertEqual(settings.key(settings.config()), "qa-example-only")
            settings.save({"provider": "custom", "custom_model": "model"}, "local-dummy")
            changed = settings.config({"custom_url": "https://example.org"})
            self.assertNotEqual(settings.key(changed), "local-dummy")


class InterfaceCase(unittest.TestCase):
    def test_thinking_stream(self):
        class Stream(io.BytesIO):
            def getheader(self, k, v):
                return "text/event-stream"

        values = [
            {"choices": [{"delta": {"reasoning_content": "not-for-ui"}}]},
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "a",
                                    "function": {"name": "read_file", "arguments": '{"na'},
                                }
                            ]
                        }
                    }
                ]
            },
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [{"index": 0, "function": {"arguments": 'me":"a.md"}'}}]
                        },
                        "finish_reason": "tool_calls",
                    }
                ]
            },
            {"choices": [], "usage": {"prompt_tokens": 105, "completion_tokens": 34}},
        ]
        res = Stream(
            b"".join(b"data: " + compact(v).encode() + b"\n\n" for v in values) + b"data: [DONE]\n"
        )
        visible = []
        data, usage = parse_response(res, visible.append, visible.append, lambda: False)
        self.assertEqual(data["reasoning_content"], "not-for-ui")
        self.assertNotIn("not-for-ui", " ".join(visible))
        self.assertEqual(data["tool_calls"][0]["function"]["arguments"], '{"name":"a.md"}')
        self.assertEqual(usage["prompt_tokens"], 105)

    def test_live_loopback_api_with_fake_model(self):
        requests = []

        class Fixture(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append(body)
                if len(requests) == 1:
                    a = reply(call("calculate", expression="18+12"))
                    a["reasoning_content"] = "private-test-marker"
                    reason = "tool_calls"
                else:
                    a = reply(content="合计 30")
                    reason = "stop"
                blob = compact({"choices": [{"message": a, "finish_reason": reason}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(blob)))
                self.end_headers()
                self.wfile.write(blob)

        with (
            tempfile.TemporaryDirectory() as d,
            ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as model,
        ):
            store = Store(d)
            mgr = Manager(store)
            mgr.settings.save(
                {
                    "provider": "custom",
                    "custom_model": "fixture",
                    "custom_url": f"http://127.0.0.1:{model.server_port}/v1",
                }
            )
            server = WebServer(mgr)
            for svr in (server, model):
                threading.Thread(target=svr.serve_forever, daemon=True).start()
            try:
                client = http.client.HTTPConnection(server.host, timeout=6)
                headers = {"X-Muse": server.session, "Content-Type": "application/json"}
                client.request("POST", "/api/run", compact({"task": "18+12"}).encode(), headers)
                r = json.load(client.getresponse())["run"]
                for i in range(10):
                    if r["state"] not in ACTIVE:
                        break
                    client.request("GET", f"/api/run?id={r['id']}", headers=headers)
                    r = json.load(client.getresponse())
                    time.sleep(0.03)
                self.assertEqual(r["answer"], "合计 30")
                self.assertIn("private-test-marker", compact(requests[1]))
                self.assertNotIn("private-test-marker", compact(r))
                self.assertNotIn("private-test-marker", compact(store.items("run")))
                self.assertIn('"result":"30"', requests[1]["messages"][-1]["content"])
                client.close()
            finally:
                for svr in (server, model):
                    svr.shutdown()
                    svr.server_close()
                mgr.close()
                store.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
