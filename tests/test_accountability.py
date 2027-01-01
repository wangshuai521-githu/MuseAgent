"""Document scope, approval identity and run metadata. Synthetic workspaces only."""
import json
import unittest
from unittest.mock import patch

from test_runtime import RuntimeCase as Base, call, reply
from evidence import Evidence
from models import Temporary
from storage import Problem, content_hash, source_stamp, uid


class Decisions(unittest.TestCase):
    setUp, tearDown = Base.setUp, Base.tearDown
    setup_script, run_job, wait, decide = Base.setup_script, Base.run_job, Base.wait, Base.decide
    claim = "云川仪器书面承诺单价为820元。"
    question = "查原件，云川仪器是否书面承诺单价为820元？"

    def audit(self, body):
        doc = self.store.write(uid() + ".txt", body, kind="file")
        ev = Evidence(self.store, [doc], self.question, scoped=True, audit=True)
        text = ev.report()
        self.assertTrue(ev.live(ev.sources()))
        return ev, text

    def test_expired_superseded_or_pending_terms(self):
        for note in ("备注：本报价已经过期。", "本单价已被补充协议替代。", "本条款尚未生效。",
                     "以上约定须经双方盖章后生效。", "现改为930元，以本条为准。",
                     "本报价有效期截至2024年12月31日。", "仅当年采购量达标时生效。"):
            with self.subTest(note=note):
                ev, answer = self.audit(self.claim + "\n" + note)
                self.assertEqual(ev.assessment["decision"], "review", answer)
                self.assertIn(note, answer)
                self.assertTrue(any(not c["ok"] for c in ev.validate(self.claim, is_file=True)))

    def test_currency_or_proposal_is_not_a_promise(self):
        for text in ("云川仪器书面承诺单价为820元（币种为美元）。",
                     "云川仪器拟书面承诺单价为820元。", self.claim + "\n币种：EUR。",
                     "云川仪器书面承诺单价为820元，限前20名。"):
            with self.subTest(text=text):
                ev, answer = self.audit(text)
                self.assertNotEqual(ev.assessment["decision"], "wording_match", answer)

    def test_unrelated_revocation_and_positive_control(self):
        for suffix in ("", "\n本周食堂菜单已撤销。", "\n参观证已过期。", "\n备注：运费按美元结算。"):
            with self.subTest(suffix=suffix):
                ev, answer = self.audit(self.claim + suffix)
                self.assertEqual(ev.assessment["decision"], "wording_match", answer)
                self.assertIn("核对", answer)

    def test_dated_notice_revokes_matching_claim(self):
        ev, answer = self.audit(self.claim + "\n次日补充通知：上述条款已作废。")
        self.assertEqual(ev.assessment["decision"], "review")
        self.assertIn("冲突", answer)
        self.assertIn("作废", answer)

    def test_partial_and_empty_never_positive(self):
        ev = Evidence(self.store, [], self.question, scoped=True, audit=True)
        ev.report()
        self.assertEqual(ev.assessment["decision"], "no_source")
        for code in ("a", "b"):
            self.store.write(code + ".txt", self.claim, kind="file")
        with patch("evidence.MAX_DOCUMENTS", 1):
            ev = Evidence(self.store, self.store.documents(), self.question, scoped=True, audit=True)
            ev.report()
        self.assertEqual(ev.assessment["decision"], "partial")
        self.assertTrue(ev.assessment["partial"])

    def test_only_approved_text_bound_to_read_inputs(self):
        doc = self.store.write("工序.txt", "入库待复核", kind="file")
        self.setup_script(reply(call("read_file", name="工序.txt")),
                          reply(call("write_file", name="记录.md", body="初稿")),
                          reply(content="已保存记录。"))
        self.run_job("将本次笔记保存为 记录.md。")
        draft = self.wait("waiting")["pending"]
        self.assertEqual(draft["inputs"], [source_stamp(doc)])
        self.decide(body="复核后归档")
        run = self.wait()
        receipt, = run["receipts"]
        self.assertEqual(receipt["inputs"], draft["inputs"])
        self.assertEqual(receipt["id"], draft["id"])
        self.assertEqual(receipt["sha256"], content_hash("复核后归档"))
        self.assertEqual(receipt["approved_sha256"], receipt["sha256"])
        self.assertEqual(self.store.read_back(self.store.find("记录.md")), "复核后归档")
        self.assertNotIn("入库待复核", json.dumps(receipt["inputs"], ensure_ascii=False))

    def test_disappearing_input_before_approval(self):
        doc = self.store.write("说明.txt", "等待确认", kind="file")
        self.setup_script(reply(call("read_file", name="说明.txt")),
                          reply(call("write_file", name="摘要.md", body="一份摘要")))
        self.run_job("请将这份摘要保存为 摘要.md。")
        self.wait("waiting")
        self.store.remove_input(doc["id"])
        with self.assertRaisesRegex(Problem, "依据已被移除"):
            self.decide()
        self.decide("deny")
        self.assertFalse(self.wait()["receipts"])
        self.assertIsNone(self.store.find("摘要.md"))

    def test_replaced_input_after_approval(self):
        doc = self.store.write("规格.txt", "旧规格", kind="file")
        stamp = source_stamp(doc)
        self.store.remove_input(doc["id"])
        self.store.write(doc["name"], "旧规格", kind="file")
        with self.assertRaises(Problem):
            self.store.write("结果.md", "通过", operation={"id": uid(), "root": uid(), "inputs": [stamp]})
        self.assertFalse(self.store.items("operation"))
        self.assertFalse(self.store.find("结果.md"))

    def test_body_changed_after_approval(self):
        op = {"id": uid(), "root": uid(), "approved_sha256": content_hash("通过")}
        with self.assertRaisesRegex(Problem, "审批稿不一致"):
            self.store.write("结果.md", "已改", operation=op)
        self.assertFalse(self.store.items("operation"))
        self.assertFalse(self.store.find("结果.md"))

    def test_attempt_metadata_is_redacted_and_ordered(self):
        self.setup_script(Temporary("retry"), reply(content="已核对。"))
        self.run_job("仅答复是否核对代号 DEMO-Z35。", mode="chat")
        run = self.wait()
        events = run["requests"]
        self.assertEqual([x["status"] for x in events], ["temporary", "ok"])
        self.assertEqual([x["number"] for x in events], [1, 2])
        self.assertEqual([x["attempt"] for x in events], [1, 2])
        self.assertEqual((events[1]["input"], events[1]["output"]), (2, 1))
        self.assertIsNone(events[0]["input"])
        self.assertTrue(all(x["duration_ms"] >= 0 for x in events))
        self.assertNotIn("DEMO-Z35", json.dumps(events))
        self.assertEqual(len(events), run["model_requests"])

    def test_failed_attempt_cannot_be_a_success(self):
        self.setup_script(Problem("测试中断"))
        self.run_job("只读摘要", mode="chat")
        run = self.wait()
        self.assertEqual(run["state"], "failed")
        self.assertEqual(run["requests"][0]["status"], "failed")

    def test_claim_in_separate_clause_needs_its_own_receipt(self):
        for text in ("尚未发送给对方，但报告已保存。", "没有写入文件，但已成功下单。", "已为您退款。"):
            with self.subTest(text=text):
                self.setup_script(*[reply(content=text) for _ in range(3)])
                self.run_job("现在处理到哪了？", mode="read")
                result = self.wait()
                self.assertEqual(result["state"], "limited")
                self.assertNotIn(text, result["answer"])
                self.assertFalse(result["receipts"])
                self.manager.close()

    def test_uncertainty_is_not_success_claim(self):
        self.setup_script(reply(content="未保存，无法确认退款成功。"))
        self.run_job("现在处理到哪了？", mode="read")
        self.assertEqual(self.wait()["state"], "done")


del Base
