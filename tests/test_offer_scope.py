"""Prevent similarly named vendors or ancillary clauses from granting an unconditional price."""
import unittest
from test_runtime import RuntimeCase as Base
from evidence import Evidence, _parties
from storage import uid


class OfferScope(unittest.TestCase):
    setUp, tearDown = Base.setUp, Base.tearDown
    name = "晴岑仪表"
    offer = "晴岑仪表书面承诺单价为438元。"

    def check_offer(self, body, match, vendor=None):
        target = vendor or self.name
        doc = self.store.write(uid() + ".txt", body, kind="file")
        ev = Evidence(self.store, [doc], f"查原件，{target}是否书面承诺单价为438元？", scoped=True, audit=True)
        text = ev.report()
        self.assertEqual(ev.assessment["decision"] == "wording_match", match, text)
        self.assertTrue(ev.live(ev.sources()))
        return ev, text

    def test_multiple_foreign_currency_terms(self):
        for note in ("结算币种为港币。", "币别：JPY。", "结算货币为英镑。", "本报价单以港元结算。",
                     "按美元结算。", "本次报价采用 EUR。"):
            with self.subTest(note=note):
                ev, text = self.check_offer(self.offer + "\n" + note, False)
                self.assertIn(note, text)
                self.assertIn("币种", text)
                self.assertFalse(all(item["ok"] for item in ev.validate(self.offer, is_file=True)))

    def test_unsigned_and_conditional_notes(self):
        for note in ("上述承诺经双方签字后方可生效。", "本协议双方盖章后生效。", "本报价为待签署版本。",
                     "经双方签章才有效。", "订货量不足二百件时单价另议。",
                     "该价格仅适用于首单满300件的客户。", "最低订货量为300件。"):
            with self.subTest(note=note):
                ev, text = self.check_offer(self.offer + "\n" + note, False)
                self.assertIn(note, text)
                self.assertFalse(all(item["ok"] for item in ev.validate(self.offer, is_file=True)))

    def test_related_draft_in_nearby_nonempty_lines(self):
        for note in ("以下内容为草案，尚未确认。", "附注：此为报价草案。", "本文件为讨论稿。"):
            with self.subTest(note=note):
                ev, text = self.check_offer(note + "\n\n日期见页眉。\n" + self.offer, False)
                self.assertIn(note, text)
                self.assertFalse(all(item["ok"] for item in ev.validate(self.offer, is_file=True)))

    def test_other_vendor_and_contained_name(self):
        for firm in ("望岑仪表", "新晴岑仪表", "晴岑仪器"):
            with self.subTest(firm=firm):
                self.check_offer(self.offer.replace(self.name, firm), False)

    def test_freeform_trade_names(self):
        for firm in ("青夏小铺", "燕巢服务社", "Aurora17"):
            with self.subTest(firm=firm):
                self.check_offer(self.offer.replace(self.name, firm), True, firm)
                self.check_offer(self.offer.replace(self.name, "新" + firm), False, firm)
                self.check_offer(self.offer, False, firm)

    def test_pronouns_not_names(self):
        for q in ("问问对方是否书面承诺", "供应商是否书面保证", "请查原文是否有书面承诺",
                  "两份资料是否已保证10天交付？", "这几份报价单是否承诺免运费？", "合同中是否书面保证？"):
            self.assertFalse(_parties(q), q)

    def test_linked_price_revocation(self):
        ev, text = self.check_offer(self.offer + "\n补充说明：上述价格已撤回。", False)
        self.assertIn("撤回", text)
        self.assertTrue(ev.assessment["conflicts"])

    def test_unrelated_adjacent_terms_and_separate_supplier(self):
        for note in ("本币种为人民币。", "会议纪要尚未签字。", "参观证待签署。", "工牌有效期截至去年。",
                     "附注：运费按美元结算。", "午餐菜单为草稿。", "望岑仪表报价以港元结算。"):
            with self.subTest(note=note):
                self.check_offer(self.offer + "\n" + note, True)


del Base
