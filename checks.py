"""Independent, deterministic checks for simple recurring-price quotes."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

from storage import Problem


def money(value):
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def number(value, maximum, allow_zero=True):
    raw = str(value).replace(",", "").strip()
    if not re.fullmatch(r"\d{1,14}(?:\.\d{1,6})?", raw):
        raise Problem("请提供不含单位的普通十进制数字。")
    result = Decimal(raw)
    if result > maximum or (not allow_zero and result == 0):
        raise Problem("请检查金额、期数和折扣，超出计算范围。")
    return result


def quote(unit_price, periods, pay_percent="100", one_time="0"):
    unit = number(unit_price, 10**12)
    n = number(periods, 1000000, False)
    rate = number(pay_percent, 100)
    fee = number(one_time, 10**12)
    if n != n.to_integral_value():
        raise Problem("期数必须是正整数。")
    base = money(unit * n)
    subtotal = money(unit * n * rate / 100)
    rows = [
        ("折前费用", f"{unit} × {n}", base),
        ("折后费用", f"{base} × {rate}%", subtotal),
        ("节省金额", f"{base} − {subtotal}", base - subtotal),
        ("合计", f"{subtotal} + {fee}", money(subtotal + fee)),
    ]
    return {
        "每期原价": str(unit),
        "期数": int(n),
        "实付百分比": str(rate),
        "一次性费用": str(fee),
        "核算": [{"项目": k, "算式": f, "金额": str(v)} for k, f, v in rows],
    }


def recurring_price(task):
    """Only extract an unambiguous, single quoted monthly fee. Decline ambiguous prose."""
    if len(task) > 650 or not re.search(
        r"核算|总价|总计|折后|总成本|总费用|合计|总额|总共|一共|节省|预算", task
    ):
        return
    if re.search(
        r"美元|港元|欧元|日元|[¥$€]|免息|同比|增长|递增|首月|阶梯|利息|税|运费|折上折|赠送|多方案|分别按|减免|假如|写(?:个|一段).*?(?:程序|代码)|脚本",
        task,
    ):
        return
    s = re.sub(r"(?<=\d),(?=\d{3}\b|\d{3}[.,元])", "", task)
    num = r"(\d{1,10}(?:\.\d{1,4})?)"
    units = re.findall(
        r"(?:每月|月租|月费|每个月)(?:原价|单价|费用|价格|服务费|收费|为|是|需|约|[:：\s])*\s*"
        + num
        + r"\s*元",
        s,
    )
    periods = re.findall(r"(\d{1,4})\s*个?月", s)
    if len(units) != 1 or len(periods) != 1:
        return
    fees = re.findall(
        r"一次性(?:实施费|安装费|服务费|费用|成本|收费|投入|支出|开通费)?(?:为|是|约|[:：\s])*"
        + num
        + r"\s*元",
        s,
    )
    fees += re.findall(num + r"\s*元\s*(?:的)?一次性", s)
    if len(fees) > 1 or len(re.findall(num + r"\s*元", s)) != 1 + len(fees):
        return
    chinese = {
        "一": 10,
        "二": 20,
        "三": 30,
        "四": 40,
        "五": 50,
        "六": 60,
        "七": 70,
        "八": 80,
        "九": 90,
        "九五": 95,
        "八五": 85,
        "七五": 75,
        "六五": 65,
    }
    raw = re.findall(r"(\d(?:\.\d)?|[一二三四五六七八九]五?)\s*折", s)
    if len(raw) != 1 or re.search(r"\d\d折|[%％]", s):
        return
    rate = chinese.get(raw[0])
    if rate is None:
        rate = Decimal(raw[0]) * 10
    if not rate:
        return
    try:
        return quote(units[0], periods[0], str(rate), fees[0] if fees else "0")
    except Problem:
        return


def format_quote(data):
    top = f"按每期 {data['每期原价']} 元、共 {data['期数']} 期、实付 {data['实付百分比']}% 核算"
    if Decimal(data["一次性费用"]):
        top += f"，另计一次性费用 {data['一次性费用']} 元"
    top += "。"
    rows = ["| 项目 | 算式 | 金额（元） |", "| --- | --- | ---: |"]
    for row in data["核算"]:
        rows.append(f"| {row['项目']} | {row['算式']} | {Decimal(row['金额']):,.2f} |")
    return top + "\n\n" + "\n".join(rows)


def conflicts(answer, data):
    known = {Decimal(row["金额"]) for row in data["核算"]}
    known.update(Decimal(data[k]) for k in ("每期原价", "一次性费用", "实付百分比", "期数"))
    known.add(money(Decimal(data["每期原价"]) * Decimal(data["实付百分比"]) / 100))
    amounts = [
        Decimal(v.replace(",", ""))
        for v in re.findall(r"(?<![\d,.])([0-9][0-9,]*(?:\.\d+)?)\s*\**\s*元", answer)
        if len(v) < 30
    ]
    amount = Decimal(data["核算"][-1]["金额"])
    flat = answer.replace(",", "").replace("，", "")
    clean = flat.replace("*", "").replace(" ", "")
    for label, expected in (
        ("折前年费|折前总价|折前费用", data["核算"][0]["金额"]),
        ("折后年费|折后费用|折后服务费|折后全年费用", data["核算"][1]["金额"]),
        ("节省金额|共节省|节省|优惠金额", data["核算"][2]["金额"]),
        ("项目总价|总费用|总计|含实施费合计", data["核算"][3]["金额"]),
    ):
        for match in re.finditer(
            r"(?:" + label + r")(?:为|是|共|约|约为|[:：=])*(\d+(?:\.\d+)?)元", clean
        ):
            if Decimal(match.group(1)) != Decimal(expected):
                return True
    numbers = {Decimal(m) for m in re.findall(r"(?<![\d.])\d+(?:\.\d+)?(?![\d.])", flat) if len(m) < 35}
    return any(v not in known for v in amounts) or amount not in numbers
