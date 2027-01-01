"""Read-only batch totals based on one selected original and one explicit unit price.

The model has no role in selecting a price, a file or a result. Tool results
must agree with an independent row-by-row check before we issue a receipt.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
import unicodedata
from dataclasses import asdict, dataclass
from decimal import Decimal

from storage import Problem


TABLE = re.compile(r"\.(?:csv|tsv)(?![a-z0-9_])", re.I)
COUNT = re.compile(r"总件数|合计件数|共多少件|一共几件|总数量|件数合计|多少件|合计几件|总计几件")
TOTAL = re.compile(r"总金额|总价|总费用|总成本|总货款|合计金额|多少钱|合计费用|合计货款|总计金额")
PRICE = re.compile(
    r"(?:每件(?:的)?(?:单价|价格)?|单价|件价)(?:是|为|按|[:=])?([0-9]+(?:\.[0-9]+)?)元(?:/?每?件)?"
    r"|(?<![0-9.+\-])([0-9]+(?:\.[0-9]+)?)元(?:/件|每件)"
)
EXTRA = re.compile(
    r"折|税|运费|快递费|手续费|安装费|服务费|折扣|优惠|满减|另[加计收]|加收|补贴|返[现利]|赠|"
    r"预付|尾款|分摊|退款|退货|退回|剔除|排除|扣除|减去|去掉|忽略|跳过|不含|部分|仅计|只算|"
    r"只计|筛选|分别计算|按批|每批|分批|逐批|分组|平均|最多|最少|不足|超[过出]|前[0-9一二三四五六七八九十]|"
    r"大于|小于|以上|以下|不超过|不低于|按箱|每箱|美元|美金|人民币以外|港元|欧元|日元|[+$%¥*/=<>±-]|"
    r"不要(?:算|计算|使用|调用)|禁用|禁止|不能用|不使用|不用|不要用|写入|导出|另存|发给|对比|比价|"
    r"口径|解释|原因|说明|建议|排序|翻译|英文|代码|脚本|至多|保留.{0,4}位|四舍五入|只返回|只输出|只给|不计算"
)
PRICE_ERROR = "请明确一个每件单价（人民币元，正数，最多两位小数），例如“每件 18.25 元”。"
SELECT_ERROR = "请指定一份可用的 CSV 或 TSV 原件，或仅附上一份表格。历史成果不能作为原件。"


@dataclass(frozen=True)
class Selection:
    doc_id: str
    name: str
    version: int
    digest: str
    price_yuan: str


@dataclass(frozen=True)
class Calculation:
    selection: Selection
    rows: int
    column: str
    quantity: int
    expression: str
    amount_yuan: str

    def render(self):
        return f"总件数为{self.quantity}件，采购总金额为{self.amount_yuan}元。"

    def record(self):
        return asdict(self)


def requested(task, attachments):
    """Only intercept explicit two-field requests about a table."""
    return bool(
        COUNT.search(task)
        and TOTAL.search(task)
        and (TABLE.search(task) or any(TABLE.search(d["name"]) for d in attachments))
    )


def bind(doc, price):
    if doc["kind"] not in ("file", "sample") or not doc["name"].lower().endswith((".csv", ".tsv")):
        raise Problem(SELECT_ERROR)
    if not isinstance(price, str) or not re.fullmatch(
        r"(?:0|[1-9][0-9]{0,7})(?:\.[0-9]{1,2})?", price
    ) or Decimal(price) <= 0:
        raise Problem(PRICE_ERROR)
    digest = hashlib.sha256(doc["body"].encode("utf8")).hexdigest()
    return Selection(doc["id"], doc["name"], doc["version"], digest, price)


def original(task, docs, attachments):
    """Named originals take precedence. Never silently substitute another attachment."""
    explicit = {d["id"] for d in attachments}
    candidates = [d for d in docs if (d["kind"] == "file" or d["kind"] == "sample" and d["id"] in explicit)
                  and d["name"].casefold().endswith((".csv", ".tsv"))]
    if TABLE.search(task):
        found = [d for d in candidates if d["name"].casefold() in task.casefold()]
        if len(TABLE.findall(task)) != 1 or len(found) != 1:
            raise Problem(SELECT_ERROR)
        doc = found[0]
        # Reject partial matches, e.g. 'items.csv' inside 'other-items.csv'.
        pos = task.casefold().index(doc["name"].casefold())
        if pos and not re.search(
            r"[\s《「“【（(,，:：、。！？\x60\"']$|(?:根据|核算|求|统计|汇总|读取|看|打开|计算|算|表格|原件|文件|附件|用|从|查阅|检查|请|对|在|把|按|查|核对|复核|分析)$",
            task[:pos],
        ):
            raise Problem(SELECT_ERROR)
        task = re.sub(re.escape(doc["name"]), "", task, count=1, flags=re.I)
    else:
        found = [d for d in candidates if d["id"] in explicit]
        if len(found) != 1:
            raise Problem(SELECT_ERROR)
        doc = found[0]
    return doc, task


def select(store, task, docs, attachments):
    doc, task = original(task, docs, attachments)
    raw = re.sub(r"\s+", "", unicodedata.normalize("NFKC", task))
    prices = list(PRICE.finditer(raw))
    if len(prices) != 1:
        raise Problem(PRICE_ERROR)
    match = prices[0]
    price = match[1] or match[2]
    rest = raw[: match.start()] + raw[match.end() :]
    rest = re.sub(r"(?:请)?(?:无[需须]|不(?:要|必|用)?)(?:另存|保存|写入?|生成)(?:任何)?(?:文件)?", "", rest)
    rest = rest.replace("csv_summary", "").replace("calculate", "")
    if EXTRA.search(rest) or re.search(r"[0-9]|(?:[一二两三四五六七八九十百千]+|单价|每件|件价).{0,3}元", rest):
        raise Problem("本次只支持整表统一单价。请去掉额外计费、筛选或输出要求，按实际口径单独核对。")
    # Unrecognized instructions must not be lost when taking the fast path.
    unknown = re.sub(
        r"请|帮我|麻烦|能否|可以|需要|所有|全部|一共|本次|最终|最后|同时|分别|一次|一下|"
        r"只读|答复|回复|结果|须|给出|告诉我|列出|提供|返回|输出|直接|明细|数据|从|用|根据|"
        r"使用|调用|先|再|然后|进行|核算|核对|复核|复算|查阅|检查|打开|读取|读|计算|统计|汇总|"
        r"求和|相加|求|算|查看|查|看|按|把|对|在|以|分析|工具|采购|整表|总计|合计|总共|总|"
        r"货款|金额|成本|费用|多少钱|多少|几|件数|数量|价|件|元|批次|附件|原件|文件|表格|本表|表|列|"
        r"中|里|的|为|是多少|和|并|以及|与|及|有|是|吗|[。!?？！,、:;；()（）《》「」【】\x60\"'“”]", "", rest
    )
    if unknown:
        raise Problem("还有未识别的要求。请仅指定一份批次表、每件单价，并询问总件数和总金额。")
    current = store.doc(doc["id"])
    if current["version"] != doc["version"] or current["name"] != doc["name"]:
        raise Problem("原件版本已变化，请重新选择。")
    return bind(current, price)


def read_batches(doc, check=lambda: None):
    """Parse every row strictly. Repeated batches and summary rows are ambiguous."""
    delim = "\t" if doc["name"].casefold().endswith(".tsv") else ","
    rows = csv.reader(io.StringIO(doc["body"], newline=""), delimiter=delim, strict=True)
    try:
        header = next(rows, [])
        if (len(header) != 2 or header[0] not in ("批次", "批次号", "批号")
                or header[1] not in ("件数", "数量", "数量(件)", "数量（件）")):
            raise Problem("需要两列“批次,件数”。请确认表头、分隔符和数量单位。")
        seen, total = set(), 0
        for i, row in enumerate(rows, 2):
            if i % 250 == 0:
                check()
            if len(row) != 2 or not re.fullmatch(r"(?:0|[1-9][0-9]{0,8})", row[1].strip()):
                raise Problem(f"第 {i} 条记录需复核。件数应为非负整数，不得留空、缺列或多列。")
            key = unicodedata.normalize("NFKC", row[0]).strip().casefold()
            if not key or key in seen or re.search(r"[\r\n]|合计|总计|小计|^total$|^[=+@-]", key):
                raise Problem(f"第 {i} 条记录的批次为空、重复或可能是汇总行，请核对。")
            total += int(row[1])
            seen.add(key)
        if not seen:
            raise Problem("表格只有表头，请提供批次和件数。")
        return len(seen), header[1], total
    except csv.Error as exc:
        raise Problem("无法完整读取原件，请检查分隔符和引号。") from exc


def recompute(store, selection, invoke, check=lambda: None):
    doc = store.doc(selection.doc_id)
    if bind(doc, selection.price_yuan) != selection:
        raise Problem("原件或版本已经变化，请重新选择。")
    rows, column, quantity = read_batches(doc, check)
    stats = invoke("csv_summary", name=doc["name"], column=column)
    expected = dict(name=doc["name"], column=column, rows=rows, count=rows, skipped=0, sum=str(quantity))
    if any(stats.get(k) != v for k, v in expected.items()) or stats.get("error"):
        raise Problem("工具与逐行点算结果不一致，已停止核算。")
    expr = f"{quantity}*{selection.price_yuan}"
    answer = invoke("calculate", expression=expr)
    expected_amount = format((quantity * Decimal(selection.price_yuan)).normalize(), "f")
    if answer.get("result") != expected_amount or answer.get("expression") != expr or answer.get("error"):
        raise Problem("工具返回的算式或金额与复算结果不同，已停止核算。")
    check()
    if bind(store.doc(selection.doc_id), selection.price_yuan) != selection:
        raise Problem("计算过程中原件已变化，请重新核算。")
    return Calculation(selection, rows, column, quantity, expr, expected_amount)
