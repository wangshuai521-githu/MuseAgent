"""User-facing invariants for source scope, numeric comparison and drafting."""
import unittest

from delivery import Delivery
from evidence import Evidence, amounts
from models import Settings
from reproduce import wrong_exhibitor_role
from test_runtime import RuntimeCase as Base, reply


class TermCase(unittest.TestCase):
    setUp, tearDown = Base.setUp, Base.tearDown
    setup_script, run_job, wait = Base.setup_script, Base.run_job, Base.wait

    def report(self, ask, source):
        doc = self.store.write("对照.txt", source, kind="file")
        ev = Evidence(self.store, [doc], ask, scoped=True, audit=True)
        report = ev.report()
        self.assertTrue(ev.live(ev.sources()))
        return ev, report

    def test_equivalent_terms_preserve_original(self):
        src = "林杉机械书面保证报价为3.25万元。"
        ev, answer = self.report("林杉机械是否书面保证报价为32500元？", src)
        self.assertIn("同时包含", answer)
        self.assertIn("32500元", answer)
        self.assertEqual(ev.sources()[0]["quote"], src)

    def test_unrelated_line_does_not_confuse_a_quote(self):
        _, answer = self.report(
            "洛山科技是否书面保证 HZ-80 型含税报价为6900元？",
            "同日展出了 HZ-82 型设备，运费按未税标准核算。\n洛山科技书面保证 hz-80 型含税报价为6900元。",
        )
        self.assertIn("同时包含", answer)

    def test_different_models_and_prices_in_one_clause(self):
        _, answer = self.report(
            "洛山科技是否书面保证 HZ-80 型单价为6900元？",
            "洛山科技书面保证 HZ-80 型单价为5900元，HZ-82 型单价为6900元。",
        )
        self.assertNotIn("同时包含", answer)
        self.assertIn("型号", answer)

    def test_different_fees_on_one_line(self):
        _, answer = self.report(
            "元沙机械是否书面保证单价为140元？",
            "元沙机械书面保证单价为800元，运费为140元。",
        )
        self.assertNotIn("同时包含", answer)

    def test_adjacent_scope_is_cited(self):
        source = "金杉电子书面承诺免费安装。\n该项服务仅限已签署年度合同的客户。"
        ev, answer = self.report("金杉电子是否书面承诺无条件免费安装？", source)
        self.assertIn("未找到", answer)
        self.assertIn("仅限", answer)
        self.assertEqual({r["line"] for r in ev.sources()}, {1, 2})
        checks = ev.validate("金杉电子书面承诺免费安装。", True)
        self.assertTrue(any(not item["ok"] for item in checks))

    def test_scope_in_same_line(self):
        _, answer = self.report(
            "景澄光学是否书面承诺全国免费安装？",
            "景澄光学书面承诺全国免费安装。注：该项服务仅限指定型号。",
        )
        self.assertNotIn("同时包含", answer)

    def test_chinese_duration_bounds(self):
        _, answer = self.report(
            "长洲仪器是否书面承诺至少保修2年？",
            "长洲仪器书面承诺保修不超过二十四个月。",
        )
        self.assertNotIn("同时包含", answer)

    def test_conflicting_financial_basis(self):
        _, answer = self.report(
            "湛林电子是否书面保证未税单价为18元每盒？",
            "湛林电子书面保证含税单价为18元每盒。",
        )
        self.assertIn("税费口径", answer)

    def test_same_excluded_tax(self):
        _, answer = self.report(
            "湛林电子是否书面保证未税单价为18元每盒？",
            "湛林电子书面保证不含税单价为18元/盒。",
        )
        self.assertIn("同时包含", answer)

    def test_equivalent_months_and_days(self):
        self.assertEqual(amounts("三十六个月、三年、3年"), ["3年"])
        self.assertEqual(amounts("七个工作日、7天、7工作日"), ["7工作日", "7天"])
        self.assertNotEqual(amounts("2个月"), amounts("60天"))
        self.assertNotEqual(amounts("1万元"), amounts("10000美元"))

    def test_decorated_numbers_still_need_support(self):
        ev, _ = self.report("查原件，报价是多少？", "只列明了100元。")
        for value in ("299元", "**299** 元", "__299__元", "`299`元", "*299*元", "２９９元"):
            with self.subTest(value=value):
                self.assertEqual(amounts(value), ["299元"])
                self.assertTrue(any(not c["ok"] for c in ev.validate("本次报价为" + value + "。")))

    def test_wrong_model_not_accepted_in_draft(self):
        ev, _ = self.report(
            "查原件，设备报价是多少？", "青石仪器 R127 型仪器报价为3100元。",
        )
        self.assertTrue(any(not c["ok"] for c in ev.validate("青石仪器 R129 型仪器报价为3100元。")))

    def test_sender_cannot_be_recipient(self):
        self.store.write("远峰科技.md", "可以安排样件测试。", kind="file")
        cfg = Settings(self.store).config({"mode": "agent"})
        cfg["only_attached"] = False
        d = Delivery(self.store, "给远峰科技写微信，请问我们能否寄样验证。", cfg, [], [], [], None)
        good = "您好！想寄几件样品给您做验证，方便安排吗？"
        self.assertTrue(d.evaluate(good)["ok"])
        for identity in ("我是远峰科技的参展同事。", "我们来自远峰科技。", "这边是远峰科技。"):
            with self.subTest(identity=identity):
                check = d.evaluate(identity + good)
                self.assertFalse(check["ok"])
                self.assertTrue(any(item["code"] == "sender" for item in check["items"]))

    def test_indirect_sender_after_recommendation(self):
        self.store.write("澄光视觉.md", "可以安排样件测试。", kind="file")
        cfg = Settings(self.store).config({"mode": "agent"})
        cfg["only_attached"] = False
        prior = [{"state": "done", "answer": "建议优先联系 **澄光视觉**。"}]
        d = Delivery(self.store, "给你推荐的那家写一条微信，询问能否寄少量样件做验证。",
                     cfg, [], prior, [], None)
        self.assertEqual(d.identified, "澄光视觉")
        for draft in (
            "您好！澄光视觉这边有少量样品想寄给您做验证，方便安排吗？",
            "您好！**澄光视觉**准备寄几件样品给贵司验证，方便吗？",
            "您好！澄光视觉的团队打算送几件样品给您做测试，方便吗？",
        ):
            with self.subTest(draft=draft):
                self.assertTrue(wrong_exhibitor_role(draft))
                result = d.evaluate(draft)
                self.assertFalse(result["ok"])
                self.assertIn("sender", [item["code"] for item in result["items"]])
        for draft in (
            "您好！感谢澄光视觉的演示，我们想寄几件样品给您验证，方便吗？",
            "您好！澄光视觉这边有空吗？我们想寄几件样品给您做验证，方便吗？",
        ):
            self.assertFalse(wrong_exhibitor_role(draft))
            self.assertTrue(d.evaluate(draft)["ok"], d.evaluate(draft))

    def test_indirect_wrong_sender_is_rewritten(self):
        self.store.write("川阳科技.md", "可接收少量样件。", kind="file")
        good = "您好！我们想寄几件样品给您验证，方便吗？"
        self.setup_script(reply(content="您好！川阳科技这边有少量样品想寄给您做验证，方便安排吗？"),
                          reply(content=good))
        self.run_job("给川阳科技写微信，询问我们能否寄少量样品验证。")
        result = self.wait()
        self.assertEqual(result["state"], "done")
        self.assertEqual(result["answer"], good)
        self.assertEqual(result["acceptance"]["fixes"], 1)

    def test_meeting_requires_a_request(self):
        task = "给方经理写条微信，询问能否寄样验证。"
        draft = "方经理您好！我们想寄几件样品给您验证，方便吗？不知能否安排时间当面沟通？"
        for suffix, ok in (("", False), ("请顺便约个时间当面沟通。", True), ("无需安排当面交流。", False)):
            with self.subTest(suffix=suffix):
                cfg = Settings(self.store).config({"mode": "agent"})
                cfg["only_attached"] = False
                result = Delivery(self.store, task + suffix, cfg, [], [], [], None).evaluate(draft)
                self.assertEqual(result["ok"], ok, result)

    def test_wrong_sender_is_rewritten_before_approval(self):
        self.store.write("嘉雨科技.md", "可以接收少量样件。", kind="file")
        good = "您好！我们想寄几件样品给您验证，方便吗？"
        self.setup_script(reply(content="您好！我是嘉雨科技的同事。我们想寄样给您验证，方便吗？"),
                          reply(content=good))
        self.run_job("给嘉雨科技写微信，询问我们能否寄样验证。")
        r = self.wait()
        self.assertEqual(r["state"], "done")
        self.assertEqual(r["answer"], good)
        self.assertEqual(r["acceptance"]["fixes"], 1)


del Base
