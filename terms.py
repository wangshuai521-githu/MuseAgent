"""Comparison of explicit terms in a claim and one source clause.

These functions never create a positive claim. Raw source coordinates and
quotes are kept separately so a reviewer can inspect every restriction.
"""
from __future__ import annotations

import re
import unicodedata
from decimal import Decimal

MODEL = re.compile(r"(?<![a-z0-9])([a-z]{1,10}[-_]?\d{1,10}(?:[-_]?[a-z][a-z0-9]*)?)(?![a-z0-9])")
EDITION = re.compile(r"(?:入门|标准|基础|高级|旗舰|专业|企业|家庭|增强|精简|豪华|通用|试用|免费|付费|教育|个人|定制|普通|海外|国内|升级|商用|限量)版")
PACKAGE = re.compile(r"(?:每|/)\s*(箱|袋|包|件|台|套|组|盒|瓶|支|桶|吨|千克|公斤|米|平方米|卷|批|对|个)")
TRIGGER = re.compile(
    r"(签约|合同签订|签订合同|合同生效|下单|订购|验收|签收|收货|发货|到货|收款|付款|交付|"
    r"(?:收到|收齐|支付|付清)?(?:首款|首付|预付款|定金|订金|尾款|货款|全款)(?:到账)?)"
    r"(?:完成|通过|之)?(?:之日起|之日|后|起|翌日)"
)
LIMIT = re.compile(
    r"仅限|仅(?:适用|针对|对|面向|向|供|在)|限于|限定|限[定在本]|"
    r"前提|达到.{0,8}方可|满.{1,9}(?:才|可|方|件|台|元)|除外|不适用|另需|须满足|需满足|起订|门槛为"
)
NOTE = re.compile(
    r"^(?:(?:本|该|以上|上述|此|以下|适用|服务|优惠|注意|补充|备注|附注|范围).{0,8})?"
    r"(?:条款|范围|服务|订单|优惠|政策|权益|约定|条件|仅限|限定|仅适用|仅针对|仅面向|仅对|"
    r"前提|须满足|需满足|适用|仅供|除外|税费|计价|起算|型号)"
)
SCOPE = {
    "地区": re.compile(r"全国|任意地区|所有地区|不限地区|全国范围"),
    "订单": re.compile(r"全部订单|所有订单|任何订单|任意订单|每一笔订单"),
    "条件": re.compile(r"无条件|无附加条件|不设门槛|不限条件|不受限制|没有附加条件"),
}
DIGITS = {c: str(i) for i, c in enumerate("零一二三四五六七八九")}
DIGITS["两"] = "2"
CHINESE = re.compile(
    r"(?<![零一二两三四五六七八九十百千万第0-9])"
    r"([一二三四五六七八九]?十[一二三四五六七八九]?|[零一二两三四五六七八九])"
    r"(?=\s*(?:年|个月|天|个工作日|工作日|小时|分钟|周|万元|元))"
)


def numeric_text(text):
    """Only normalize well-defined small integers and inline presentation marks."""
    def replace(m):
        number = m[1]
        if "十" not in number:
            return DIGITS[number]
        a, b = number.split("十")
        return DIGITS.get(a, "1") + DIGITS.get(b, "0")

    clean = unicodedata.normalize("NFKC", text).casefold()
    clean = re.sub(r"\*{2,3}|__|\x60+", "", clean)
    clean = re.sub(r"(?<!\d)([*_])([0-9]+(?:[.,][0-9]+)*)\1(?!\d)", r"\2", clean)
    clean = re.sub(r"(?<![\d.])\d{1,3}(?:,\d{3})+(?!\d)", lambda m: m[0].replace(",", ""), clean)
    return CHINESE.sub(replace, clean)


def value_key(number, unit):
    """Do not equate business days with days or turn days into calendar months."""
    value = Decimal(number)
    if unit == "万元":
        value *= 10000
        unit = "元"
    if unit == "个月" and value > 0 and value % 12 == 0:
        value /= 12
        unit = "年"
    if unit == "个工作日":
        unit = "工作日"
    return format(value.normalize(), "f") + unit


def tax(text):
    excluded = re.search(r"未税|税前|不含税|未含税|[不未]含增值税|税费另计|另加税", text)
    included = re.search(r"(?<![不未])含税|税后|(?<![不未])含增值税", text)
    return {name for name, found in (("未税", excluded), ("含税", included)) if found}


def scope_note(text, topics):
    line = text.lstrip(" \t#*->•")
    line = re.sub(r"^(?:注|备注|附注|注意|补充)[:：]\s*", "", line)
    if NOTE.search(line) and (LIMIT.search(line) or any(p.search(line) for p in SCOPE.values())):
        return True
    if LIMIT.search(line) and any(w in line for w in topics):
        return True
    return bool(re.search(
        r"^(?:(?:该|本|上述|以下|以上|此)(?:项|条款|服务|设备|产品|报价|价格|单价|合同|承诺|优惠))"
        r".{0,10}(?:仅|只|范围|适用|起算|限|税|每|按|除|作废|失效|取消|条件|须|需满足)", line
    ))


def warnings(question, clause, notes=()):
    """Compare one clause and tightly associated scope notes. Do not stitch facts together."""
    q = numeric_text(question)
    s = numeric_text(clause)
    context = "\n".join([s, *(numeric_text(n) for n in notes)])
    reasons = []
    checks = (
        ("型号", lambda t: set(MODEL.findall(t))),
        ("产品版本", lambda t: set(EDITION.findall(t))),
        ("计价单位", lambda t: set(PACKAGE.findall(t))),
        ("税费口径", tax),
        ("计时起点", lambda t: set(TRIGGER.findall(t))),
    )
    for label, getter in checks:
        expected = getter(q)
        if expected and (len(expected) != 1 or expected != getter(context)):
            reasons.append(label + "不一致或未写明")
    if LIMIT.search(context) and not (LIMIT.search(q) and all(
        n.strip("。！？;；") in q for n in notes
    ) and (not LIMIT.search(s) or s.strip("。！？;；") in q)):
        reasons.append("原文附有适用范围或门槛")
    for label, pattern in SCOPE.items():
        if pattern.search(q) and not pattern.search(context):
            reasons.append(f"未明确覆盖所问{label}")
    return reasons
