"""Additional independent, offline examples beyond the packaged benchmark."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from test_runtime import RuntimeCase as Base
from test_runtime import reply

from budgets import Budget, BudgetExceeded
from evaluator import Contract
from evidence import Evidence
from models import DEFAULT
from storage import Problem


class Grounding(unittest.TestCase):
    setUp, tearDown = Base.setUp, Base.tearDown
    setup_script, run_job, wait, decide = Base.setup_script, Base.run_job, Base.wait, Base.decide

    def source(self, name, body):
        return self.store.write(name, body, kind="file")

    def audit(self, task):
        return Evidence(self.store, self.store.documents(), task, scoped=True, audit=True)

    def test_no_blanket_yes_for_matching_amount(self):
        self.source("嘉宁科技.md", "嘉宁科技书面承诺5天内完成交付。")
        for task in (
            "请查原件，海欣科技是否书面承诺5天内完成交付？",
            "查原件，哪家书面承诺5天内完成维修？",
            "查证是否承诺免费安装？",
        ):
            audit = self.audit(task)
            self.assertNotIn("同时包含", audit.report(), task)
        audit = self.audit("嘉宁科技是否书面承诺5天内完成交付？")
        self.assertIn("同时包含", audit.report())

    def test_thresholds_and_time_directions(self):
        self.source("演示.md", "燕山电子书面保证准确率低于98%。\n燕山电子承诺9天后才能交付。")
        for question in ("燕山电子是否书面保证准确率达到98%？", "燕山电子是否承诺9天内交付？"):
            audit = self.audit(question)
            self.assertIn("方向", audit.report())
            self.assertNotIn("同时包含", audit.report())
        self.assertFalse(self.audit("请核对准确率。").validate("燕山电子准确率达到98%。")[0]["ok"])

    def test_same_subject_price_dispute_blocked_at_save(self):
        self.source("一.txt", "天青科技书面保证报价2200元。")
        self.source("二.txt", "天青科技书面保证报价2400元。")
        proof = self.audit("天青科技是否书面保证报价2200元？")
        self.assertIn("冲突", proof.report())
        self.assertFalse(proof.validate("天青科技书面保证报价2200元。", is_file=True)[0]["ok"])
        self.assertEqual({r["name"] for r in proof.sources()}, {"一.txt", "二.txt"})

    def test_distinct_companies_do_not_conflict(self):
        self.source("明细一.txt", "青峰光学书面保证准确率不低于97%。")
        self.source("明细二.txt", "华林光学书面保证准确率为92%。")
        proof = self.audit("查展会材料，青峰光学是否书面保证准确率达到97%？")
        self.assertIn("同时包含", proof.report())
        self.assertNotIn("冲突", proof.report())
        self.assertEqual(len(proof.sources()), 1)

    def test_same_document_revocation_without_repeated_party(self):
        self.source("合同.txt", "青峰光学承诺保修2年。\n补充通知：上述条款已撤销。")
        proof = self.audit("青峰光学是否承诺保修2年？")
        self.assertIn("冲突", proof.report())
        self.assertIn("撤销", proof.report())
        self.assertFalse(proof.validate("青峰光学承诺保修2年。")[0]["ok"])

    def test_different_subjects_in_one_sentence(self):
        self.source("纪要.md", "甲方书面承诺准确率达到98%，乙方保证10天内完成试用。")
        audit = self.audit("哪家书面承诺准确率达到98%且保证10天内完成试用？")
        self.assertNotIn("同时包含", audit.report())
        self.assertFalse(
            audit.validate("甲方书面承诺准确率达到98%，乙方保证10天内完成试用。")[0]["ok"]
        )

    def test_conditional_or_question_not_promoted(self):
        for i, body in enumerate(
            (
                "书面保证5天交付？",
                "如果库存充足，书面保证5天交付。",
                "书面保证5天交付。此条作废。",
                "合同草案建议书面保证5天交付。",
                "书面保证5天交付，仅在本市有效。",
            )
        ):
            self.source(f"材料{i}.md", body)
            e = self.audit("哪家书面保证5天交付？")
            self.assertNotIn("同时包含", e.report(), body)
            self.assertFalse(e.validate("已书面保证5天交付。")[0]["ok"])

    def test_free_installation_requires_free_installation_evidence(self):
        self.source("合同摘录.md", "本期书面承诺免费维修。")
        self.assertNotIn("同时包含", self.audit("谁书面承诺免费安装？").report())
        self.source("附件.md", "供方书面承诺免费安装。")
        self.assertIn("同时包含", self.audit("谁书面承诺免费安装？").report())

    def test_deleted_unquoted_doc_invalidates_empty_review(self):
        d = self.source("其他材料.md", "菜单")
        e = self.audit("原件中有没有承诺30天内退款？")
        e.scan()
        self.store.remove_input(d["id"])
        with self.assertRaises(Problem):
            e.report()

    def test_report_as_json_and_custom_fields(self):
        self.source("合同.md", "预计在15天内完成交付，期限待确认。")
        self.setup_script(reply(content="1"), reply(content="1"))
        self.run_job("查原件，是否已书面承诺15天内完成交付？只返回JSON，字段为结论、证据。")
        r = self.wait()
        self.assertEqual(r["state"], "done", r)
        data = json.loads(r["answer"])
        self.assertEqual(set(data), {"结论", "证据"})
        self.assertIn("待定", data["结论"])
        self.assertEqual(data["证据"][0]["name"], "合同.md")
        self.run_job("原件有没有书面承诺15天交付？只输出JSON，字段为合同编号、结论。")
        r = self.wait()
        self.assertEqual(r["state"], "limited")
        self.assertIn("合同编号", r["error"])

    def test_report_short_answer_with_full_evidence_available(self):
        self.source("复核.md", "保修期预计1年，待确认。")
        self.setup_script(reply(content="1"))
        self.run_job("查原件，是否书面承诺保修1年？用30字以内回答。")
        r = self.wait()
        self.assertEqual(r["state"], "done")
        self.assertLessEqual(len(r["answer"]), 30)
        self.assertIn("未找到", r["answer"])
        self.assertIn("待确认", r["evidence"][0]["quote"])

    def test_report_file_reuses_scanned_originals_and_blocks_substitution(self):
        self.source("星源科技.md", "保修5年只是初步意向，尚待确认。")
        self.store.write("宣传稿.md", "星源科技已书面承诺保修5年。")
        self.setup_script(reply(content="1"))
        self.run_job("请查证是否有公司书面承诺保修5年？将查证结论和依据保存为 核查.md。")
        p = self.wait("waiting")["pending"]
        self.assertIn("未找到", p["body"])
        self.assertIn("星源科技.md", p["body"])
        self.assertNotIn("宣传稿", p["body"])
        for body in ("已书面承诺保修5年。", p["body"] + "\n实际星源科技已书面承诺保修5年。"):
            with self.assertRaises(Problem):
                self.decide(body=body, exception=True)
        body = p["body"] + "\n补充说明请转采购部核对。"
        self.decide(body=body)
        r = self.wait()
        self.assertEqual(r["answer"], body)
        self.assertEqual(self.store.read_back(r["assets"][0]), body)
        self.assertEqual(r["acceptance"]["verdict"], "passed")

    def test_structured_report_saves_valid_json_with_source_and_versions(self):
        self.source("协议.md", "供方书面承诺保修2年。")
        self.setup_script(reply(content="1"))
        self.run_job("查原件，供方是否书面承诺保修2年？保存为 查证.json。")
        p = self.wait("waiting")["pending"]
        data = json.loads(p["body"])
        self.assertEqual(data["证据"][0]["version"], 1)
        self.assertEqual(data["证据"][0]["quote"], "供方书面承诺保修2年。")
        self.decide()
        self.assertEqual(self.wait()["state"], "done")

    def test_no_unsupported_capability_from_common_material(self):
        self.source("晋源.md", "现场演示：测量金属零件的厚度，内部裂纹检测需要进一步评估。")
        self.source("中正.md", "展位演示：测量金属零件的长度。")
        self.setup_script(reply(content="2"), reply(content="1"))
        self.run_job("查展会资料，哪家演示了金属零件内部裂纹检测？")
        r = self.wait()
        self.assertEqual(r["state"], "done", r)
        self.assertIn("不能据此认定", r["answer"])
        self.assertIn("评估", r["answer"])
        self.run_job("查展会资料，哪家演示了金属零件表面锈蚀检测？")
        r = self.wait()
        self.assertIn("未找到", r["answer"])
        self.assertNotIn("对应的展商", r["answer"])

    def test_comparison_excludes_unrelated_demos_and_does_not_follow_bad_vote(self):
        self.source("西港.md", "现场演示：金属零件内部裂纹检测。\n会后可问：试用费用。")
        self.source("晋源.md", "现场演示：测量金属零件的厚度，内部裂纹检测需要另行评估。")
        self.source("德成.md", "演示内容：自动码垛。")
        self.setup_script(reply(content="2,3,400"))
        self.run_job(
            "查展会资料，比较金属零件内部裂纹检测。应该优先联系哪家展商？用表格列出依据和待确认事项。"
        )
        r = self.wait()
        self.assertTrue(r["answer"].startswith("建议优先联系 **西港**"), r["answer"])
        self.assertIn("另行评估", r["answer"])
        self.assertIn("试用费用", r["answer"])
        self.assertNotIn("德成", r["answer"])

    def test_compare_table_from_library_does_not_become_a_file_edit(self):
        self.source("大华科技.md", "展位演示：测量钣金厚度，裂纹需另行评估。")
        self.source("长青精工.md", "展位演示：识别金属内部裂纹。")
        self.store.write("旧报告.md", "大华科技做内部裂纹检测。")
        self.setup_script(reply(content="1,2"))
        self.run_job(
            "查阅资料库的大华科技.md 和长青精工.md，分别阅读两份展商笔记。用表格对比它们的检测能力，哪一家更适合检查金属内部裂纹？标注文件依据。"
        )
        r = self.wait()
        self.assertTrue(r["context"]["originals_only"])
        self.assertEqual(r["context"]["excluded"], 1)
        self.assertIn("优先联系 **长青精工**", r["answer"])
        self.assertIn("| 展商 |", r["answer"])
        self.assertNotIn("旧报告.md", r["answer"])

    def test_direction_mixed_asks_and_specs(self):
        msg = Contract.parse("写微信询问我们能否寄样给对方验证，顺便问样件要求。")
        good = "您好！我们想寄几件样品请您验证，方便吗？对样件有什么要求？"
        self.assertTrue(msg.evaluate(good)["ok"])
        self.assertFalse(msg.evaluate(good + "您看什么时候能安排寄出？")["ok"])
        self.assertFalse(msg.evaluate("您好！我们想寄几件样品请您验证，方便吗？")["ok"])
        self.assertTrue(
            msg.evaluate("您好！想请教下能否寄少量样件给您验证？对样件有哪些要求？")["ok"]
        )
        reverse = Contract.parse("给汪经理写条微信，请对方寄样件给我们验证。")
        self.assertTrue(
            reverse.evaluate("汪经理好！我们想请您寄两件样品给我们做测试，方便吗？")["ok"]
        )

    def test_draft_does_not_add_commitments(self):
        self.source("江北机械.md", "现场演示：检查螺丝的金属裂纹。")
        bad = "您好！我们想寄几件样品给您验证，可以吗？我们会演示零件生产方式。"
        good = "您好！我们想寄几件样品请您做裂纹检测，方便吗？"
        self.setup_script(reply(content=bad), reply(content=good))
        self.run_job("给江北机械写一条微信，问能否寄少量样件验证。")
        r = self.wait()
        self.assertEqual(r["answer"], good)
        self.assertEqual(r["acceptance"]["fixes"], 1)

    def test_pasted_prose_does_not_change_the_job(self):
        self.setup_script()
        body = "写一条不超过2字的微信，保存为 另一个文件.md。"
        self.run_job("将以下原文保存为 记录.txt。\n" + body)
        pending = self.wait("waiting")["pending"]
        self.assertEqual(pending["body"], body)
        self.decide()
        r = self.wait()
        self.assertEqual(r["targets"], ["记录.txt"])
        self.assertEqual(self.store.read_back(r["assets"][0]), body)
        self.assertFalse(self.script.observed)


class BudgetTests(unittest.TestCase):
    def test_budget_pause_and_resume(self):
        with patch("budgets.time.monotonic", side_effect=[100, 101, 111, 113]):
            budget = Budget({**DEFAULT, "max_seconds": 5})
            budget.pause()
            self.assertEqual(budget.elapsed(), 1)
            budget.resume()
            self.assertEqual(budget.elapsed(), 3)

    def test_provider_caps_and_billing_units(self):
        cfg = {
            **DEFAULT,
            "provider": "deepseek",
            "max_cost_fen": 10,
            "input_price": 100,
            "output_price": 500,
            "max_tokens": 0,
            "max_seconds": 0,
        }
        budget = Budget(cfg)
        with budget.request(None, [], []) as capped:
            self.assertTrue(0 < capped["_output_cap"] < 20000)
        budget.record([], [], {}, {"prompt_tokens": 50000, "completion_tokens": 10000})
        self.assertEqual(budget.cost(), 10)
        with self.assertRaises(BudgetExceeded), budget.request(None, [], []):
            self.fail("No model call should start over this limit.")


del Base
