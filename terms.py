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
    r"仅限|仅(?:适用|针对|对|面向|向|供|在|当)|限于|限定|限[定在本]|限前.{1,8}(?:名|位|单|家)|"
    r"前提|达到.{0,8}方可|满.{1,9}(?:才|可|方|件|台|元)|除外|不适用|另需|须满足|需满足|起订|门槛为|"
    r"(?:起购|最低采购|最低订货|最小订购|最小订单)(?:数)?量|"
    r"(?:采购量|订货量|订购量|购买量|下单量|订单量|单次采购|累计采购|采购数量|订单数量|订单金额)"
    r".{0,6}(?:不少于|至少|不足|未满|低于|不低于|少于|超过|达到|满|限定|须|需)|"
    r"(?:价格|单价|报价|费用).{0,6}(?:另议|另算|另计|面议|待议)|(?:不足|低于|未满|少于).{1,12}(?:件|台|套|箱|元).{0,10}(?:另议|另算|另计)"
)
VALIDITY = re.compile(
    r"过期|已到期|未生效|尚未.{0,8}生效|不再适用|不再执行|未盖章|未签署|"
    r"被.{0,12}(?:替代|取代|覆盖)|以.{0,16}为准|须经.{0,18}(?:后|方|生效)|"
    r"有效期(?:至|为|限|截)|有效至|截止至|现(?:已)?(?:调整|改|变更)为|修订为|"
    r"(?:签字|签署|签章|盖章|签订|审批|批准|付款|确认).{0,12}(?:方|才|始|生效|有效)|"
    r"(?:经|待|须|需|必须).{0,12}(?:签字|签署|签章|盖章|签订|审批|批准|审核)(?:后|方|才|通过|确认)|"
    r"草案|草稿|讨论稿|征求意见稿|暂定版|拟定稿|待签(?:字|署|章)?|尚待审批|尚未确认|待双方确认|未定稿"
)
RELATED = re.compile(
    r"^(?:(?:该|本|上述|以上|以下|下述|此|原|前述)(?:项|份|则|笔|条)?(?:内容|文件|条款|承诺|保证|约定|协议|合同|服务|优惠|报价|价格|单价|保修|费用|政策)|"
    r"(?:上述|以上|前述|本条|此条|该条)(?:内容|所述|规定)?(?:已|须|需|尚|不|作废|仅)|"
    r"仅当|限前|现(?:已)?(?:调整|改|变更)为|修订为|有效期|有效至|须经|经双方|双方(?:签字|签署|签章|盖章)|"
    r"(?:计价|结算|付款|支付|报价|交易)?(?:币种|币别|货币)|草案|草稿|讨论稿|待签署)"
)
FOREIGN = {
    "美元": r"美元|美金|(?<![a-z])usd(?![a-z])|[$]",
    "欧元": r"欧元|(?<![a-z])eur(?![a-z])|€",
    "港元": r"港元|港币|(?<![a-z])hkd(?![a-z])",
    "日元": r"日元|日币|(?<![a-z])jpy(?![a-z])",
    "英镑": r"英镑|(?<![a-z])gbp(?![a-z])|£",
}


def currencies(text):
    found = {name for name, pattern in FOREIGN.items() if re.search(pattern, text)}
    if re.search(r"人民币|(?<![a-z])(?:rmb|cny)(?![a-z])", text):
        found.add("人民币")
    return found


def linked_note(text, topics):
    line = re.sub(r"^(?:(?:注|备注|附注|注意|补充(?:协议|通知|说明|条款)?|说明|修订|更正)[:：]\s*)+",
                  "", text.lstrip(" \t#*->•"))
    if (RELATED.search(line) or any(t in line for t in topics)
            or re.search(r"(?:上述|前述|以上|此|该)(?:条款|承诺|约定|协议|合同|报价|价格|单价|规定|政策|保证|服务)", line)):
        return True
    return bool({"报价", "单价", "价格", "金额"} & set(topics)
                and re.match(r"^(?:(?:此为|这是|此系|仅为|本次|当前|以上为|以下为)?(?:报价|价格|单价)|订货量|采购量|下单量|订单量|订购量|购买量|订单金额|订单数量|"
                             r"采购数量|单次采购|累计采购|不足|未满|少于|低于|最低|最小订单|起购|"
                             r"结算(?:时|以|按)|以.{1,5}结算|按.{1,5}结算|本币种|本合同)", line))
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
    if linked_note(text, topics) and (
        VALIDITY.search(text) or LIMIT.search(text) or re.search(r"币种|币别|结算货币", text)
        or currencies(numeric_text(text))
    ):
        return True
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
    if VALIDITY.search(context):
        reasons.append("存在变更、期限或生效条件，需核对有效版本")
    if re.search(r"\d\s*(?:万?元|人民币|美元|欧元|港元|日元)|报价|单价|价格", q):
        asked, stated = currencies(q), currencies(context)
        if (asked and asked != stated) or len(stated) > 1 or (not asked and stated - {"人民币"}):
            reasons.append("币种不一致或未写明")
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
