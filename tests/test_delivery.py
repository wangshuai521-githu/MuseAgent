"""Regression tests for user-visible checks. No network, personal data or billing."""

from __future__ import annotations

import threading
import unittest

from test_runtime import RuntimeCase as Base
from test_runtime import Script, call, reply

from actions import Toolkit, verify_file
from evaluator import Contract, length_limit, required_fields
from evidence import Evidence, amounts
from harness import ACTIVE, Manager, requested_files
from models import DEFAULT, Settings
from prompts import build_messages, compact_turn
from storage import Problem, compact


class Barrier(Script):
    def __init__(self, responses):
        super().__init__(responses)
        self.interrupted = threading.Event()
        self.pausing = threading.Event()

    def complete(self, *args, **kwargs):
        if self.responses[0] == "pause":
            self.responses.pop(0)
            self.started.set()
            self.pausing.set()
            self.release.wait(3)
        return super().complete(*args, **kwargs)

    def interrupt(self):
        self.interrupted.set()
        self.release.set()


# Reuse the original run helpers without discovering the older tests a second time.
class Checks(unittest.TestCase):
    setUp, tearDown = Base.setUp, Base.tearDown
    setup_script, run_job, wait, decide = Base.setup_script, Base.run_job, Base.wait, Base.decide

    def test_offset_validation_roundtrip(self):
        d = self.store.write("长行.txt", "A" * 10003 + "尾\n后续行\n\n下一段", kind="file")
        kit = Toolkit(self.store, DEFAULT, "long")
        a = {"name": d["name"]}
        chunks = []
        while True:
            part = kit.prepare("read_file", a).perform({})
            chunks.append(part)
            if part["next_line"] is None:
                break
            a.update(start=part["next_line"], offset=part["next_offset"])
        self.assertEqual([p["next_offset"] for p in chunks], [5000, 10000, 0])
        self.assertIn("尾", chunks[-1]["content"])
        self.assertIn("4 | 下一段", chunks[-1]["content"])
        for bad in [-2, 1.5, True, "5000", 500001, None]:
            with self.subTest(bad=bad), self.assertRaises(Problem):
                kit.prepare("read_file", {"name": d["name"], "offset": bad}).perform({})

    def test_format_gate(self):
        for name, body in (
            ("f.json", '{"a":}'),
            ("f.json", '{"a":NaN}'),
            ("f.json", '{"a":1,"a":2}'),
            ("f.jsonl", "{}\n[]\n{\n"),
            ("f.csv", "a,b\n1,2,3"),
            ("f.tsv", "x\ty\n1"),
            ("f.py", "def a(:\n"),
            ("f.json", "\n"),
            ("f.csv", "a,a\n1,2"),
        ):
            with self.subTest(name=name, body=body):
                self.assertFalse(verify_file(name, body)["ok"])
                with self.assertRaises(Problem):
                    Toolkit(self.store, DEFAULT, "f").prepare(
                        "write_file", {"name": name, "body": body}
                    ).perform({})
                self.assertIsNone(self.store.find(name))
        self.assertTrue(verify_file("f.csv", 'a,b\n"1,2",3\n')["ok"])
        self.assertTrue(verify_file("f.json", "false")["ok"])

    def test_shape_and_length(self):
        for label, limit in (
            ("少于80字", 79),
            ("八十字以内", 80),
            ("最多 12 个字", 12),
            ("一百二十字内", 120),
            ("不超过八字", 8),
            ("少于 1 字", 0),
        ):
            self.assertEqual(length_limit(label), limit)
        self.assertEqual(requested_files("保存为 a.json 和 b.csv。"), ["a.json", "b.csv"])
        self.assertEqual(required_fields("必填字段是 name、price。"), ("name", "price"))
        j = Contract.parse("必须包含 name、price 两个字段。")
        for body in ("{}", "[]", '{"name":"a","price":null}', '[{"name":"a","price":3},{}]'):
            self.assertFalse(j.evaluate(body, "x.json")["ok"])
        self.assertTrue(j.evaluate('{"name":"苹果","price":0}', "x.json")["ok"])
        c = Contract.parse("表头为公司、数量。")
        for body in ("公司,其他\na,1", "数量,公司\n1,a", "公司,数量\na,"):
            self.assertFalse(c.evaluate(body, "t.csv")["ok"])
        self.assertTrue(c.evaluate("公司,数量\na,0", "t.csv")["ok"])

    def test_bad_json_never_done(self):
        f = reply(call("write_file", name="价格.json", body='{"price":}'))
        self.setup_script(
            f,
            reply(content="文件已保存，任务已完成。"),
            reply(content="完成。"),
            reply(content="已完成。"),
        )
        self.run_job("保存为 价格.json。")
        r = self.wait()
        self.assertEqual(r["state"], "limited", r)
        self.assertFalse(r["acceptance"]["saved"])
        self.assertNotIn("已完成", r["answer"])
        self.assertIsNone(self.store.find("价格.json"))

    def test_broken_approval_edit_is_never_committed(self):
        f = reply(call("write_file", name="价格.json", body='{"price":1}'))
        self.setup_script(f, reply(content="已保存。"))
        self.run_job("请保存为 价格.json，必填字段为 price。")
        r = self.wait("waiting")
        p = r["pending"]
        for body in ('{"price":}', "{}", '{"count":2}', "null"):
            with self.assertRaises(Problem):
                self.manager.control(
                    self.rid, {"id": p["id"], "action": "allow", "body": body, "exception": True}
                )
            self.assertIsNone(self.store.find("价格.json"))
            self.assertEqual(self.manager.run(self.rid)["state"], "waiting")
        self.decide(body='{"price":2}')
        r = self.wait()
        self.assertEqual(r["acceptance"]["verdict"], "passed")
        self.assertTrue(r["acceptance"]["edited"])
        self.assertEqual(self.store.read_back(r["assets"][0]), '{"price":2}')

    def test_invalid_proposal_then_repair(self):
        f = reply(call("write_file", name="记录.csv", body="公司,数量\n甲,12,1"))
        good = reply(call("write_file", name="记录.csv", body="公司,数量\n甲,12"))
        self.setup_script(f, good, reply(content="已保存。"))
        self.run_job("生成表格，保存为 记录.csv，列名为公司、数量。")
        self.decide()
        r = self.wait()
        self.assertEqual(r["state"], "done")
        self.assertEqual(self.store.find("记录.csv")["version"], 1)
        self.assertEqual(r["acceptance"]["fixes"], 1)
        self.assertTrue(r["receipts"][0]["validation"]["ok"])

    def test_forced_bad_format_returns_to_editor(self):
        f = reply(call("write_file", name="坏.json", body='{"qty":}'))
        self.setup_script(f, f, f, reply(content="已保存。"))
        self.run_job("保存为 坏.json。")
        p = self.wait("waiting")["pending"]
        self.assertFalse(p["validation"]["can_except"])
        with self.assertRaises(Problem):
            self.decide(exception=True)
        self.decide(body='{"qty":3}')
        self.assertEqual(self.wait()["acceptance"]["verdict"], "passed")

    def test_length_exception_is_distinct(self):
        f = reply(call("write_file", name="短信.txt", body="太长的一段文字。"))
        self.setup_script(f, f, f, reply(content="交付通过"))
        self.run_job("写 3 字以内的内容，保存为 短信.txt。")
        p = self.wait("waiting")["pending"]
        self.assertTrue(p["validation"]["can_except"])
        with self.assertRaises(Problem):
            self.decide()
        self.decide(exception=True)
        r = self.wait()
        self.assertEqual(r["state"], "exception")
        self.assertEqual(r["acceptance"]["verdict"], "exception")
        self.assertTrue(r["receipts"][0]["exception"])
        self.assertNotIn("交付通过", r["answer"])
        self.assertTrue(self.store.path(self.store.find("短信.txt")).exists())

    def test_message_quality(self):
        c = Contract.parse(
            "发给李经理一条不超过八十字的微信跟进消息，询问能否寄少量样件做验证，不要承诺试用时间。"
        )
        good = "李经理您好！我们想寄几件样品给您做验证，方便吗？"
        self.assertTrue(c.evaluate(good)["ok"])
        for bad in (
            good + "具体试用安排待确认。",
            good + "会后可问安装条件。",
            "## 标题\n" + good,
            good + "看对方方便安排。",
            good + "不承诺试用时间。",
            good + "预计三天完成试用。",
            "李经理您好！请您给我们寄几件样品做测试。",
            good.replace("李经理", "王经理"),
        ):
            with self.subTest(bad=bad):
                self.assertFalse(c.evaluate(bad)["ok"])
        c = Contract.parse("起草微信，询问对方能否寄样给我方测试。")
        self.assertTrue(c.evaluate("您好！方便请您寄几件样品给我们做验证吗？")["ok"])
        self.assertFalse(c.evaluate(good)["ok"])

    def test_draft_isolated_and_edited(self):
        self.store.write(
            "甲视觉.md", "展位演示：划痕检测。\n会后可问：样件数量待确认。", kind="file"
        )
        self.store.write("旧稿.md", "旧稿专用内容")
        self.store.remember("习惯", "记忆中的已确认事实")
        bad = "您好！会后可问报价。我们可以寄几件样品给您测试吗？"
        good = "您好！我们想寄几件样品，请问方便验证吗？"
        self.setup_script(reply(content=bad), reply(content=good))
        self.run_job("给甲视觉写条微信，80字以内，询问我方能否寄样验证，保存为 短稿.md。")
        p = self.wait("waiting")["pending"]
        self.assertEqual(p["body"], good)
        context = compact(self.script.observed)
        for forbidden in ("记忆中的已确认事实", "旧稿专用内容", "会后可问：样件", "写入工具"):
            self.assertNotIn(forbidden, context)
        self.assertEqual(len(self.script.observed), 2)
        with self.assertRaises(Problem):
            self.decide(body=good + "已书面承诺7天内交货。", exception=True)
        revised = "你好！我们能寄几件样品给您验证吗？"
        self.decide(body=revised)
        r = self.wait()
        self.assertEqual(r["answer"], revised)
        self.assertEqual(r["acceptance"]["verdict"], "passed")
        self.assertTrue(r["acceptance"]["edited"])

    def test_confirmation_is_separate_from_evidence(self):
        self.store.write("原件.md", "试用待确认。", kind="file")
        self.setup_script(
            reply(call("ask_user", question="联系人是谁？")), reply(content="联系人是赵经理。")
        )
        self.run_job("查原件后问我联系人。")
        self.decide(body="赵经理")
        r = self.wait()
        self.assertEqual(r["confirmations"][0]["answer"], "赵经理")
        self.assertNotIn("赵经理", compact(r["evidence"]))

    def test_artifact_and_memory_excluded(self):
        a = self.store.write("原件.md", "展商演示划痕检测，试用时间待确认。", kind="file")
        b = self.store.write(
            "历史.md", "这是人工草稿，严禁传给核对模型。已书面承诺99.9%并保证7天。"
        )
        self.store.remember("旧报价", "旧约定")
        self.setup_script(reply(content="有公司已承诺7天。"))
        self.run_job(
            "只查原件，有哪家已书面承诺准确率99.9%，并保证7天完成试用？",
            attachments=[a["id"], b["id"]],
        )
        r = self.wait()
        self.assertNotIn("历史.md", compact(self.script.observed))
        self.assertNotIn("旧约定", compact(self.script.observed))
        self.assertNotIn("严禁传给", compact(r["evidence"]))
        self.assertEqual(r["context"]["excluded"], 1)
        self.assertIn("未找到", r["answer"])
        self.assertNotIn("有公司已承诺", r["answer"])

    def test_reference_verification(self):
        d = self.store.write("比选.md", "现场演示。\n费用尚需核对。", kind="file")
        ev = Evidence(self.store, [d], "根据资料核实费用。", scoped=True)
        ev.scan()
        self.assertTrue(ev.validate("「比选.md」第 2 行：“费用尚需核对。”")[0]["ok"])
        for bad in ("「比选.md」第 2 行：“已经降价。”", "《比选.md》第9行", "《杜撰.md》第1行"):
            with self.subTest(bad=bad):
                self.assertFalse(ev.validate(bad)[0]["ok"])
        self.assertTrue(ev.live(ev.cited))
        self.store.remove_input(d["id"])
        self.assertFalse(ev.live(ev.cited))

    def test_conflicting_and_unrelated_numbers(self):
        self.store.write("甲公司.md", "测得合格率99.9%。\n预计7天完成试用。", kind="file")
        self.store.write("乙公司.md", "乙公司书面承诺准确率99.9%。", kind="file")
        self.store.write("丙公司.md", "丙公司保证7天内完成试用。", kind="file")
        e = Evidence(
            self.store,
            self.store.documents(),
            "哪家书面承诺准确率99.9%并保证7天完成试用？",
            scoped=True,
            audit=True,
        )
        self.assertIn("未找到", e.report())
        self.assertFalse(e.validate("甲公司已书面承诺准确率99.9%，并保证7天完成试用。")[0]["ok"])
        self.assertFalse(e.validate("甲公司准确率为99.9%。")[0]["ok"])
        self.assertEqual(
            amounts("报价１，２００元，承诺 7 天和 99.90％"), ["1200元", "7天", "99.9%"]
        )

    def test_separate_numbers_do_not_merge_across_commas(self):
        self.assertEqual(amounts("方案1，7天内交付，选项2,90%通过"), ["7天", "90%"])
        self.assertEqual(amounts("含税1,209,980.50元"), ["1209980.5元"])

    def test_originals_only_no_hidden_lookup(self):
        self.store.write("私有文件.md", "隐藏原件的特殊内容", kind="file")
        b = self.store.write("旧稿.md", "不正确的内容")
        self.setup_script(reply(content="胡乱总结。"))
        self.run_job("请查原件，已书面承诺试用7天吗？", attachments=[b["id"]])
        r = self.wait()
        self.assertFalse(r["evidence"])
        self.assertEqual(r["context"]["originals"], 0)
        self.assertNotIn("隐藏原件", compact(r))
        self.assertEqual(self.script.observed, [])

    def test_invalid_claim_in_normal_answer_not_released(self):
        self.store.write("原件.md", "对方只说了可以拿样件验证，试用待确认。", kind="file")
        fake = reply(content="已书面承诺准确率为99.9%和7天内完成试用。")
        self.setup_script(fake, fake, fake)
        self.run_job("根据原件概括展商情况。", mode="read")
        r = self.wait()
        self.assertEqual(r["state"], "limited")
        self.assertNotIn("已书面承诺", r["answer"])
        self.assertFalse(all(c["ok"] for c in r["acceptance"]["items"]))

    def test_persisted_version_rechecked_after_write(self):
        self.script = Barrier(
            [
                reply(call("write_file", name="笔记.md", body="原文")),
                "pause",
                reply(content="已保存。"),
            ]
        )
        self.manager = Manager(self.store, self.script)
        self.run_job("保存为 笔记.md。")
        self.decide()
        self.assertTrue(self.script.pausing.wait(2))
        self.store.path(self.store.find("笔记.md")).write_text("外部变更", encoding="utf8")
        self.script.release.set()
        r = self.wait()
        self.assertNotEqual(r["state"], "done")
        self.assertIn("磁盘", r["error"])

    def test_after_script_errors_no_writes(self):
        self.setup_script(
            reply(call("ask_user", question="需要保存吗？")), *[reply(content="已完成。")] * 3
        )
        self.run_job("保存为 结果.md。")
        self.decide("deny")
        r = self.wait()
        self.assertNotEqual(r["state"], "done")
        self.assertIsNone(self.store.find("结果.md"))

    def test_budget_settings(self):
        settings = Settings(self.store)
        for k in ("max_tokens", "max_seconds", "max_cost_fen"):
            with self.assertRaises(Problem):
                settings.save({k: -1})
        settings.save({"max_tokens": 4})
        self.setup_script(reply(content="OK"))
        self.run_job()
        r = self.wait()
        self.assertEqual(r["state"], "limited")
        self.assertFalse(self.script.observed)
        self.assertIn("预算", r["error"])

    def test_budget_time(self):
        Settings(self.store).save({"max_seconds": 1})
        self.script = Barrier(["pause", reply(content="超时")])
        self.manager = Manager(self.store, self.script)
        self.run_job("等待测试")
        r = self.wait()
        self.assertEqual(r["state"], "limited")
        self.assertIn("时长", r["error"])

    def test_queue_stop(self):
        self.script = Barrier(["pause", reply(content="可以结束第一个请求。")])
        self.manager = Manager(self.store, self.script)
        self.run_job("第一个")
        first = self.rid
        self.assertTrue(self.script.started.wait(1))
        self.run_job("第二个")
        self.assertEqual(self.wait("queued")["state"], "queued")
        self.manager.control(self.rid, {"action": "stop"})
        self.assertEqual(self.wait()["state"], "cancelled")
        if self.manager.run(first)["state"] in ACTIVE:
            self.manager.control(first, {"action": "stop"})

    def test_prompt_recovery_stays_with_task(self):
        cfg = {**DEFAULT, "history_pairs": 1}
        base, meta = build_messages(
            self.store,
            cfg,
            {"role": "general"},
            "不可丢弃原任务",
            [{"state": "done", "task": "早先的", "answer": "旧回答"}],
            [],
        )
        base.extend(
            [
                reply(call("read_file", name="文档.txt")),
                {"role": "tool", "content": "X" * 20000},
                reply(content="初始回答"),
                {"role": "user", "content": "修正文件名"},
            ]
        )
        self.assertTrue(compact_turn(base, cfg, ["执行过"]))
        self.assertIn("不可丢弃原任务", compact(base))
        self.assertIn("修正文件名", compact(base))
        self.assertNotIn("旧回答", compact(base))

    def test_inline_format_repair(self):
        self.setup_script(reply(content='{"price":}'), reply(content='{"price":12}'))
        self.run_job("只返回合法JSON，必填字段为 price。")
        r = self.wait()
        self.assertEqual(r["answer"], '{"price":12}')
        self.assertEqual(r["acceptance"]["fixes"], 1)
        self.assertFalse(r["assets"])

    def test_prompt_leak_is_a_hard_failure(self):
        f = reply(
            call(
                "write_file",
                name="备忘.md",
                body="【交付检查】需要实际调用文件工具提交 备忘.md，经用户确认后才算交付。",
            )
        )
        self.setup_script(f, f, f, reply(content="已保存。"))
        self.run_job("写一篇记录，保存为 备忘.md。")
        p = self.wait("waiting")["pending"]
        self.assertFalse(p["validation"]["can_except"])
        with self.assertRaises(Problem):
            self.decide(exception=True)
        self.decide(body="实际需要的记录。")
        self.assertEqual(self.wait()["state"], "done")

    def test_verbatim_save_skips_model(self):
        self.setup_script()
        self.run_job("将以下原文保存为 「前台 1.txt」。\n原文保留不变。")
        p = self.wait("waiting")["pending"]
        self.assertEqual(p["body"], "原文保留不变。")
        self.decide()
        r = self.wait()
        self.assertEqual(r["state"], "done")
        self.assertFalse(self.script.observed)
        self.assertEqual(self.store.read_back(r["assets"][0]), "原文保留不变。")

    def test_explicit_user_condition_not_supplier_commitment(self):
        self.setup_script(reply(content="我方预算为2000元。"))
        self.run_job("我确认：我方预算为2000元。请根据原件整理预算。")
        r = self.wait()
        self.assertEqual(r["state"], "done")
        self.assertEqual(r["confirmations"][0]["source"], "task")
        self.assertFalse(r["evidence"])
        e = Evidence(self.store, [], "按原件核实报价", scoped=True)
        e.confirmed = r["confirmations"]
        self.assertFalse(e.validate("供应商已承诺报价2000元。")[0]["ok"])

    def test_bad_version_is_not_valid_citation(self):
        d = self.store.write("工艺.md", "工序A", kind="file")
        e = Evidence(self.store, [d], "核对工艺", scoped=True)
        self.assertFalse(e.validate("工艺.md v2 第 1 行")[0]["ok"])
        self.assertTrue(e.validate("工艺.md v1 第 1 行")[0]["ok"])
        k = Toolkit(self.store, DEFAULT, "read")
        with self.assertRaises(Problem):
            k.prepare("read_file", {"name": "工艺.md v2"})
        self.assertEqual(
            k.prepare("read_file", {"name": "工艺.md v1"}).perform({})["content"], "1 | 工序A"
        )

    def test_scoped_hidden_artifact_never_used_even_when_attached(self):
        d = self.store.write("生成稿.md", "隐蔽测试数据")
        self.setup_script(reply(call("read_file", name="生成稿.md")), reply(content="没有原件。"))
        self.run_job("请根据原件整理展商资料。", attachments=[d["id"]])
        r = self.wait()
        self.assertNotIn("隐蔽测试数据", compact(self.script.observed))
        self.assertFalse(r["references"])
        self.assertNotIn("隐蔽测试数据", compact(r))

    def test_deny_file_finishes_before_repeat(self):
        self.setup_script(
            reply(call("write_file", name="草稿.txt", body="正文")),
            reply(call("ask_user", question="再保存一次好吗？")),
        )
        self.run_job("写一份笔记，保存为 草稿.txt。")
        self.decide("deny")
        r = self.wait()
        self.assertEqual(r["acceptance"]["verdict"], "declined")
        self.assertEqual(len(self.script.observed), 1)

    def test_length_review_updates_from_second_call(self):
        self.setup_script(
            reply(content="先查资料\n整理答案"),
            reply(content="可以"),
            reply(content="这个结果超过了上限"),
        )
        self.run_job("回答最多3字。", mode="plan")
        r = self.wait()
        self.assertNotEqual(r["state"], "done")
        self.assertNotIn("这个结果超过", r["answer"])


del Base
