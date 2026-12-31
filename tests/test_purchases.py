"""Integration and invalidation tests for the two-field batch calculation."""
import hashlib
import json
import unittest
from unittest.mock import patch

import purchasing as pc
from actions import calculate, csv_stats
from harness import Manager
from models import Local
from storage import Problem
from test_runtime import RuntimeCase as Base, reply

SOURCE = "批次,件数\nA,7\nB,18\nC,36\n"
TASK = "根据 星灯.csv 算总件数和采购总金额，每件18.25元。只读，不写文件。"


class BatchCase(unittest.TestCase):
    setUp, tearDown = Base.setUp, Base.tearDown
    setup_script, run_job, wait = Base.setup_script, Base.run_job, Base.wait

    def sample(self, name="星灯.csv", body=SOURCE):
        return self.store.write(name, body, kind="file", source="模拟明细")

    def expect_review(self, task, **args):
        self.run_job(task, mode="read", **args)
        run = self.wait()
        self.assertEqual(run["state"], "limited", (task, run["status"], run.get("answer")))
        self.assertFalse(run.get("calculation") or run["answer"] or run["receipts"])
        self.assertEqual(run["model_requests"], 0)
        self.assertEqual(run["acceptance"]["verdict"], "unresolved")
        self.assertTrue(run["error"])
        return run

    def test_receipt_is_derived_and_read_only(self):
        self.setup_script(reply(content="61件，错误金额为9999元。"))
        doc = self.sample()
        self.store.write("历史.csv", "批次,件数\nA,9999")
        for mode in ("agent", "read"):
            self.run_job(TASK, mode=mode)
            r = self.wait()
            self.assertEqual(r["state"], "done", r["error"])
            self.assertEqual(r["answer"], "总件数为61件，采购总金额为1113.25元。")
            self.assertEqual(r["model_requests"], 0)
            self.assertFalse(self.script.observed)
            self.assertEqual(r["source_ids"], [doc["id"]])
            self.assertFalse(r["assets"] or r["receipts"] or r["evidence"])
            self.assertEqual(r["acceptance"]["verdict"], "checked")
            self.assertEqual([s["name"] for s in r["steps"]], ["csv_summary", "calculate"])
            calc = r["calculation"]
            self.assertEqual((calc["rows"], calc["quantity"], calc["expression"]), (3, 61, "61*18.25"))
            self.assertEqual(calc["selection"]["digest"], hashlib.sha256(doc["body"].encode()).hexdigest())
            self.assertEqual(calc["selection"]["version"], doc["version"])
            self.assertEqual(json.loads(r["steps"][0]["output"])["skipped"], 0)
            self.assertEqual(self.store.get("run", r["id"])["calculation"], calc)

    def test_attachment_decimal_and_tsv(self):
        self.setup_script()
        doc = self.sample("柠檬.tsv", "批号\t数量（件）\nL1\t0\nL2\t3\n")
        self.run_job("算附件总件数、合计金额，0.07元/件。", mode="read", attachments=[doc["id"]])
        run = self.wait()
        self.assertEqual(run["answer"], "总件数为3件，采购总金额为0.21元。", run["error"])
        self.assertEqual(run["calculation"]["column"], "数量（件）")

    def test_tool_hint_is_not_a_csv_output_request(self):
        self.setup_script()
        self.sample()
        self.run_job(TASK + "请用 csv_summary 求和，再用 calculate 核算。", mode="read")
        self.assertEqual(self.wait()["state"], "done")

    def test_selection_never_leaves_attachment_scope(self):
        self.setup_script()
        other = self.sample("另表.csv")
        target = self.sample()
        self.expect_review(TASK, attachments=[other["id"]])
        self.expect_review(TASK.replace("星灯.csv", "附件"), attachments=[target["id"], other["id"]])
        self.expect_review(TASK.replace("星灯.csv", "缺失.csv"), attachments=[target["id"]])
        self.expect_review(TASK.replace("星灯.csv", "旧星灯.csv"))
        self.expect_review(TASK.replace("星灯.csv", "星灯.csv、另表.csv"))

    def test_never_selects_a_historical_artifact(self):
        self.setup_script()
        old = self.store.write("星灯.csv", SOURCE)
        self.expect_review(TASK, attachments=[old["id"]])

    def test_invalid_prices(self):
        self.setup_script()
        self.sample()
        for price in ("-2", "0", "00.02", "1.234", "1,000", "100000000", "1e3", "约10", ""):
            with self.subTest(price=price):
                self.expect_review(TASK.replace("18.25", price))

    def test_extra_terms_stop_without_a_total(self):
        self.setup_script()
        self.sample()
        for extra in ("再打八折", "每件还要付5元", "另外包邮，运费另算", "加税",
                      "只算第一批", "每件20元", "减去退货", "加收服务费", "排除B批", "只统计红色"):
            with self.subTest(extra=extra):
                self.expect_review(TASK + extra)

    def test_never_silently_drops_rows(self):
        self.setup_script()
        for i, row in enumerate(("B,3", "a,13", ",1", "D,", "E,-7", "F,1.5", "G,0,3", "G",
                                 "H,01", "合计,61", '"K,1', "X,9999999999", " X,10\n\nY,20")):
            with self.subTest(row=row):
                name = f"采购{i}.csv"
                self.sample(name, SOURCE + row)
                self.expect_review(TASK.replace("星灯.csv", name))

    def test_unknown_schema(self):
        self.setup_script()
        for i, source in enumerate(("批次,件数", "批次,箱数\nA,4", "件数,件数\n3,4", "批次,件数,单价\nA,1,1")):
            name = f"新表{i}.csv"
            self.sample(name, source)
            self.expect_review(TASK.replace("星灯.csv", name))

    def test_changed_before_calculation(self):
        doc = self.sample()
        first = pc.bind(doc, "3.1")
        for change in ({"version": 2}, {"body": SOURCE + "D,5"}, {"id": "another"}):
            with patch.object(self.store, "doc", return_value={**doc, **change}):
                with self.assertRaises(Problem):
                    pc.recompute(self.store, first, lambda *a, **kw: self.fail("Stale source was used"))

    def test_source_changed_between_tools(self):
        doc = self.sample()
        def invoke(tool, **kw):
            if tool == "csv_summary":
                return csv_stats(doc, kw["column"])
            return calculate(kw["expression"])
        changed = {**doc, "body": SOURCE + "D,7"}
        with patch.object(self.store, "doc", side_effect=[doc, changed]):
            with self.assertRaisesRegex(Problem, "原件已变化"):
                pc.recompute(self.store, pc.bind(doc, "3.10"), invoke)

    def test_does_not_accept_false_or_missing_tool_outputs(self):
        doc = self.sample()
        for malformed in ({"skipped": 1}, {"sum": "0"}, {"result": "15"}, {"expression": "1+1"}):
            def invoke(tool, **kw):
                if tool == "csv_summary":
                    return {**csv_stats(doc, kw["column"]), **malformed}
                return {**calculate(kw["expression"]), **malformed}
            with self.subTest(malformed=malformed), self.assertRaises(Problem):
                pc.recompute(self.store, pc.bind(doc, "3.1"), invoke)

    @patch.object(Local, "ready", return_value=False)
    def test_clean_install_computes_without_model(self, _ready):
        self.manager = Manager(self.store)
        self.sample()
        self.run_job(TASK, mode="read")
        self.assertEqual(self.wait()["state"], "done")
        self.assertEqual(len(self.manager.overview()), 1)
        with self.assertRaisesRegex(Problem, "安装本地模型"):
            self.run_job("写篇自由短文", mode="agent")
        self.assertEqual(len(self.manager.overview()), 1)

    @patch.object(Local, "ready", return_value=False)
    def test_clean_install_audit_without_model(self, _ready):
        self.manager = Manager(self.store)
        self.sample("售后.txt", "白鸟科技书面承诺保修三年。")
        self.run_job("白鸟科技是否书面承诺保修36个月？", mode="read")
        result = self.wait()
        self.assertEqual(result["state"], "done", result.get("error"))
        self.assertIn("同时包含", result["answer"])
        self.assertEqual(result["model_requests"], 0)

    def test_chat_cannot_invoke_tools(self):
        self.setup_script(reply(content="请切换到只读模式。"))
        self.sample()
        self.run_job(TASK, mode="chat")
        self.assertFalse(self.wait().get("calculation"))
        self.assertTrue(self.script.observed)


del Base
