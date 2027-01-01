"""Regressions for unit-use calculations, including two observed model failures."""
import unittest
from unittest.mock import patch

from test_runtime import RuntimeCase as Base, call, reply
from actions import Toolkit
from consumption import rate, valid_formula
from storage import Problem

TASK = "请根据 明细.csv 计算总件数和材料总用量，每件用23克，不保存文件。"
SOURCE = "批次,件数\n甲,17\n乙,28\n丙,36\n"


class UnitUse(unittest.TestCase):
    setUp, tearDown = Base.setUp, Base.tearDown
    setup_script, run_job, wait = Base.setup_script, Base.run_job, Base.wait

    def trace(self, formula, *, mode="read", body=SOURCE, task=TASK):
        self.store.write("明细.csv", body, kind="file")
        self.setup_script(reply(call("read_file", name="明细.csv")),
                          reply(call("calculate", expression=formula)) if formula else reply(content="81件。"),
                          reply(content="79 件，1813 克。已发送。"))
        self.run_job(task, mode=mode)
        return self.wait()

    def test_correct_tool_wrong_model_text(self):
        r = self.trace("(17+28+36)*23", mode="agent")
        self.assertEqual(r["answer"], "总件数为81件，材料总用量为1863克。")
        self.assertEqual(r["consumption"]["formula_source"], "proposal")
        self.assertFalse(r["consumption"]["repair"])
        self.assertEqual(r["acceptance"]["fixes"], 0)
        self.assertEqual([x["tools"] for x in r["requests"]], [2, 1, 0])
        self.assertFalse(r["assets"] or r["receipts"])
        self.assertTrue(all(s["name"] in ("read_file", "calculate") for s in r["steps"]))

    def test_precedence_error_is_repaired_and_labelled(self):
        r = self.trace("17+28+36*23")
        self.assertEqual(r["state"], "done")
        self.assertEqual(r["consumption"]["formula_source"], "controller")
        self.assertEqual(r["consumption"]["repair"], "unbound_formula")
        self.assertEqual(r["acceptance"]["fixes"], 1)
        self.assertEqual(r["consumption"]["expression"], "81*23")
        self.assertIn("1863克", r["answer"])
        self.assertFalse(any(s.get("args", {}).get("expression") == "17+28+36*23" for s in r["steps"]))

    def test_missing_calculator_is_explicit(self):
        r = self.trace(None)
        self.assertEqual(r["consumption"]["repair"], "missing_formula")
        self.assertEqual(r["acceptance"]["fixes"], 1)
        self.assertIn("1863", self.script.observed[-1][0][-1]["content"])

    def test_decimal_units_and_unseen_rows(self):
        r = self.trace("0.125*43", body="批号,数量\n北,9\n南,34\n", task=TASK.replace("23克", "0.125千克"))
        self.assertEqual(r["answer"], "总件数为43件，材料总用量为5.375千克。")
        self.assertEqual(r["consumption"]["per_item"], "0.125")
        self.assertIsNone(r["consumption"]["repair"])

    def test_ambiguous_request_never_executes(self):
        for phrase in ("每件用23克，损耗5%", "每件用23克，另加2克", "每件用0克",
                       "每件用23克，只算第一批", "每件用-23克", "每件用1 2克", "每件用23克，换成千克"):
            with self.subTest(phrase=phrase), self.assertRaises(Problem):
                rate(phrase)

    def test_multiset_and_rate_are_bound_even_if_amount_matches(self):
        for formula in ("(5+3+5)*7", "7*13", "13 * 7"):
            self.assertTrue(valid_formula(formula, [5, 5, 3], "7"))
        for formula in ("91", "91*1", "5+5+3*7", "(3+10)*7", "(3+5+5)*(-7)", "13**7", "13*7+0"):
            self.assertFalse(valid_formula(formula, [5, 5, 3], "7"))

    def test_duplicate_batch_stops_before_model(self):
        r = self.trace("81*23", body=SOURCE + "甲,10\n")
        self.assertEqual(r["state"], "limited")
        self.assertFalse(r["answer"] or self.script.observed)

    def test_out_of_scope_file_is_not_substituted(self):
        a = self.store.write("另表.csv", SOURCE, kind="file")
        self.store.write("明细.csv", SOURCE, kind="file")
        self.setup_script()
        self.run_job(TASK, mode="read", attachments=[a["id"]])
        r = self.wait()
        self.assertEqual(r["state"], "limited")
        self.assertFalse(r["answer"] or self.script.observed)

    def test_attempt_to_write_instead_of_read(self):
        self.store.write("明细.csv", SOURCE, kind="file")
        self.setup_script(reply(call("write_file", name="other.md", body="请保存")))
        self.run_job(TASK, mode="agent")
        r = self.wait()
        self.assertEqual(r["state"], "limited")
        self.assertIsNone(self.store.find("other.md"))
        self.assertFalse(r["pending"] or r["receipts"])

    def test_tool_result_not_trusted(self):
        prepare = Toolkit.prepare

        def malfunction(kit, name, args):
            action = prepare(kit, name, args)
            if name == "calculate":
                action.perform = lambda _: {"expression": "81*23", "result": "1813"}
            return action

        with patch.object(Toolkit, "prepare", malfunction):
            r = self.trace("81*23")
        self.assertEqual(r["state"], "limited")
        self.assertNotIn("consumption", r)
        self.assertFalse(r["answer"])

    def test_incomplete_table_read_cannot_stand_in_for_whole_source(self):
        r = self.trace("1*23", body="批次,件数\n" + "".join(f"A{i},1\n" for i in range(125)))
        self.assertEqual(r["state"], "limited")
        self.assertFalse(r["answer"])

    def test_no_read_does_not_fall_back_to_a_guessed_quantity(self):
        self.store.write("明细.csv", SOURCE, kind="file")
        self.setup_script(*[reply(content="81件，1863克") for _ in range(3)])
        self.manager.settings.save({"max_steps": 3})
        self.run_job(TASK, mode="read")
        r = self.wait()
        self.assertEqual(r["state"], "limited")
        self.assertFalse(r["answer"] or r.get("consumption"))


del Base
