"""从本次允许使用的原件建立可回读的引文。数量相同不代表主体、条件、承诺相同。"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

from evaluator import check
from storage import Problem, compact, source_stamp
from terms import VALIDITY, linked_note, numeric_text, scope_note, value_key, warnings

SOURCES = {"file", "sample"}
CLAIM = re.compile(
    r"承诺|保证|保障|担保|确保|书面确认|签约|签署|包准|达标|合同约定|订立|已同意|已确认|已明确答应"
)
UNCERTAIN = re.compile(
    r"预计|可能|或许|有望|计划|目标|争取|意向|口头|假设|仅供|示例|参考值|需要|尚需|另行|暂不|未定|拟(?:向.{0,8})?(?:书面|正式)?(?:承诺|保证|签订)|"
    r"不(?:会|予|再|能|得)?(?:提供|负责|达到|包含|包括|支持|免费|接受|承担|交付|安装|维修|赠送|履行|完成|安排)|拒绝|排除|不在.{0,8}范围|不含(?!税|增值税)|不适用|非免费|撤销|废止|终止|中止|已被替代|不再有效|"
    r"待定|待核|待确认|待评估|待签|待回复|待协商|取决于|视情况|初步|不确定|不保证|不承诺|"
    r"未(?:作|给|签|能|曾|正式|书面|确认|承诺|保证|明确|达成)|无(?:法|书面|承诺)|取消|撤回|作废|失效|并非|并没|尚未|不构成|是否|如果|若|[?？]|"
    r"以.{0,12}为准|未生效|须经|前提|在.{0,15}条件下|草案|草稿|拟定|暂定|拟议|建议|请求|期望|不再|能否|尚待|需另|仅在|仅当|除非|假如|视.{1,15}而定|并未|不予|不曾"
)
TOPICS = (
    "划痕",
    "试用",
    "报价",
    "单价",
    "价格",
    "交付",
    "交货",
    "保修",
    "维修",
    "准确率",
    "检出率",
    "精度",
    "负载",
    "折扣",
    "安装",
    "发货",
    "质保",
    "退货",
    "退款",
    "换货",
    "免费",
    "免运费",
    "包邮",
    "量产",
    "保密",
    "独家",
    "质检",
    "赔偿",
    "交期",
    "验收",
    "培训",
    "售后",
    "违约金",
    "合同期",
    "合格率",
    "识别率",
    "漏检率",
    "误报率",
    "响应",
    "提供样品",
    "供货",
)
COMPANY = re.compile(
    r"[\u4e00-\u9fffA-Za-z0-9]{1,30}?(?:有限公司|股份公司|公司|集团|视觉|科技|精工|机械|光学|测控|电子|制造|智造|自动化|工业|工程|零售|材料|仪器|仪表|物流|智能|电机|电气|电器|重工|传感|五金|机电|实业|商贸|商行|商社|设备厂|加工厂)"
)
NEGATIVE = re.compile(
    r"未找到|未发现|没有|无法|不能|无从|不支持|未获|尚无|并无|尚未|未见|未提供|未记录|未提|无证据|不确定|待确认|需核实|未明确|找不到|不应|不足以|并未|未承诺|无书面|未说明|未证实|未经|缺少|缺乏|未查|并不|不构成|不代表|不承诺|无相关"
)
ASSERT = re.compile(
    r"已(?:书面|经|正式|明确|经书面|签署|给出|确认)*?(?:承诺|保证|答应|签约|确认|签署|确保)|确实(?:已|有)|明确(?:承诺|保证)|(?:书面|正式)(?:承诺|保证|确认)(?:了|为|达到|[：:])|一定(?:会|达)|有书面承诺"
)
UNIT = re.compile(
    r"(?<![\d.])([0-9]{1,10}(?:\.\d+)?)\s*(%|个工作日|工作日|小时|分钟|个月|万元|美元|人民币|元|天|周|日|年|毫米|厘米|mm|毫秒|ms|千克|kg|吨|台|件|套|次/秒)",
    re.I,
)
STRONG_TOPIC = re.compile(
    r"书面|承诺|保证|准确率|正确率|精确率|识别率|检出率|合格率|误报率|漏检率|报价|价格|单价|交期|保修期|时限|试用期|签约|合同|技术指标|产品能力|交付期限"
)
DOC_REQUEST = re.compile(
    r"资料库|原始资料|原始文件|原件|查阅|查找|检索|根据.{0,6}(?:文件|文档|资料|附件|记录|笔记)|证据|核实|行号|展商|展位|交易会|展会|笔记|原文|哪家|哪份|查证|查一下|比对|查资料"
)
ART_REQUEST = re.compile(
    r"(?:修改|编辑|改写|改成|替换|改为|更新|润色|续写|修复)[^。？；，！\n]{0,16}(?:成果|草稿|旧稿|原稿|文件|上次|之前|[.]\w+)|(?:检查|校验|打开|查看|整理)[^。？；，！\n]{0,12}(?:成果|草稿|旧稿|原稿|上次|之前)|(?:之前|上次|历史|已生成)的?(?:草稿|文件|成果)"
)
SOURCE_LINK = re.compile(
    r"([^\s《》「」『』“”\x60\[\]【】()（）:：，。；、,|'\"<>*]{1,140}\.(?:md|markdown|txt|csv|tsv|pdf|docx|jsonl?|log|py))"
    r"[\x60》」』”\]】)*\"']*\s*(?:[（(,，:：·\s]\s*)?(?:(?:v|版本)\s*(\d+)[\x60）)]*\s*[·，,]?\s*)?"
    r"(?:第\s*|[Ll]|[:：])(\d+)[ \t]*(?:行)?",
    re.I,
)
TYPE_LABEL = {
    "sample": "虚构示例",
    "file": "原件",
    "artifact": "历史成果",
    "confirmation": "本轮用户补充",
}
MAX_DOCUMENTS = 150
MAX_CHARS = 5_000_000


def normalized(s):
    # Strip grouping marks in a number without joining "方案1，7天" into "17天".
    value = unicodedata.normalize("NFKC", s).casefold()
    return re.sub(r"(?<![\d.])\d{1,3}(?:,\d{3})+(?!\d)", lambda m: m[0].replace(",", ""), value)


def amounts(text):
    result = []
    for match in UNIT.finditer(numeric_text(text)):
        value = value_key(match[1], match[2])
        if value not in result:
            result.append(value)
    return result


def _bounds(text):
    """A shared number does not tell us which side of the threshold the author meant."""
    values = defaultdict(set)
    raw = re.sub(r"\s+", "", numeric_text(text))
    for m in UNIT.finditer(raw):
        value = value_key(m[1], m[2])
        before, after = raw[max(0, m.start() - 12) : m.start()], raw[m.end() : m.end() + 8]
        if re.search(
            r"(?:不(?:得|会)?(?:少于|低于|低过|小于|短于)|至少|最低|最少|达到|达|≥|>=)(?:为|是|到|[:=])?$",
            before,
        ):
            relation = "ge"
        elif re.search(
            r"(?:不(?:得|会)?(?:超过|高于|大于|多于|晚于)|至多|最多|最长|最高|上限|≤|<=)(?:为|是|到|[:=])?$",
            before,
        ):
            relation = "le"
        elif re.search(r"(?:高于|超过|多于|大于|晚于|超出|>)$", before):
            relation = "gt"
        elif re.search(r"(?:低于|少于|小于|短于|不到|不足|早于|低过|<)$", before):
            relation = "lt"
        elif re.match(r"以后|之后|后才|后方|后完成|后交付|后发货|后到货|后开始|以上才可", after):
            relation = "gt"
        elif re.match(r"以上|及以上|起(?:步|算|售|订)", after):
            relation = "ge"
        elif re.match(r"以内|之内|内|以下|及以下|之前|前完成", after):
            relation = "le"
        else:
            relation = "eq"
        values[value].add(relation)
    return values


def _bound_conflict(source, claim):
    # Only rely on a stated condition if it implies the requested one at the same threshold.
    compatible = {
        "eq": {"eq"},
        "ge": {"eq", "ge", "gt"},
        "le": {"eq", "le", "lt"},
        "lt": {"lt"},
        "gt": {"gt"},
    }
    observed, asked = _bounds(source), _bounds(claim)
    return any(
        not observed[v] <= compatible[op] for v in observed.keys() & asked.keys() for op in asked[v]
    )


REVOKED = re.compile(r"作废|废止|已取消|撤回|撤销|失效|不再有效|终止|已被替代")


def _unit(value):
    return re.sub(r"^[0-9.]+", "", value)


def policy(task, cfg, attachments, contract):
    """All modes respect attachment scope. Verification never promotes a previous artifact to a source."""
    artifact = any(
        d["kind"] == "artifact"
        and (
            d["name"] in task
            or re.search("检查|校验|整理|查看|阅读|摘录|概括|总结|改写|审阅|润色|修改|草稿", task)
        )
        for d in attachments
    )
    edit = bool(
        (ART_REQUEST.search(task) or artifact)
        and not re.search(
            r"查证|核实|原件|查原文|依据原文|书面|是否承诺|有无保证|已承诺|保证.{0,10}[?？]", task
        )
    )
    audit_term = re.search(r"承诺|保证|担保|书面确认|合同约定|签署|已明确答应|已答应|已同意", task)
    asked = bool(
        (audit_term or (CLAIM.search(task) and DOC_REQUEST.search(task)))
        and (
            re.search(
                r"哪|能否|有无|是否|查|核[对实验]|谁|[？?]|证据|确认一下|列出|判断|找出|有没有|依据",
                task,
            )
            or amounts(task)
        )
        and not contract.message
        and not edit
        and not re.search(
            r"撰写|起草|拟一|(?:写|生成|创建).{0,8}(?:合同草案|承诺书|合同范本)|(?:如何|怎样|怎么|请你|务必|请|必须|要)(?:才能|来)?保证(?!金)|如何确保|怎样确保|(?:如何|怎么|怎样).{0,12}(?:实现|保证|确保)|翻译|解释一下",
            task,
        )
    )
    explicit = bool(
        re.search(r"只(?:查|看|用|根据|检索|依据).{0,6}(?:原件|原始|笔记|原文|附件)|仅以原件", task)
    )
    scoped = bool(
        asked
        or explicit
        or cfg.get("sources_only")
        or (
            not edit
            and (
                contract.message
                or DOC_REQUEST.search(task)
                or (cfg["mode"] == "read" and not any(d["kind"] == "artifact" for d in attachments))
                or (
                    STRONG_TOPIC.search(task)
                    and re.search(
                        r"厂商|公司|对方|报告|附件|原文|报价单|哪|有[没无]|是否|查|资料|供应商",
                        task,
                    )
                )
            )
        )
    )
    if cfg["mode"] == "chat":
        scoped = bool(
            asked or explicit or cfg.get("sources_only") or (contract.message and not edit)
        )
    return scoped, asked


def origin_files(documents, attached, task):
    """Keep examples usable on a fresh installation, never mix them silently into real client work."""
    originals = [d for d in documents if d["kind"] in SOURCES]
    if not any(d["kind"] == "file" for d in originals):
        return originals
    selected = {d["id"] for d in attached}
    return [
        d
        for d in originals
        if d["kind"] == "file"
        or d["id"] in selected
        or Path(d["name"]).stem in task
        or "虚构示例" in task
        or "示例笔记" in task
    ]


def _keywords(task):
    task = re.sub(
        r"请|资料库|查阅|回答|保证|是否|笔记|问题|根据|记录|交易会|哪家|什么|对方|没有|符合|要求|明确|文件名|说明|依据|书面承诺|行号|具体|查找|内容|有关|已经|如何",
        " ",
        task,
    )
    words = re.findall(r"[a-zA-Z0-9_-]{3,}|[\u4e00-\u9fff]{2,}", task)
    return set(
        k
        for term in words[:100]
        for k in (
            [term.casefold()]
            if term.isascii()
            else [term[i : i + 2] for i in range(min(45, len(term) - 1))]
        )
    )


def _origin(doc, line, start, quote):
    return {
        **{k: doc[k] for k in ("id", "name", "version", "kind")},
        "line": line,
        "start": start,
        "quote": quote,
    }


def _chunk(doc, line_no, raw, pos=0):
    start = max(0, min(len(raw) - 240, pos - 76))
    return _origin(doc, line_no, start, raw[start : start + 240])


def _positive(sentence):
    # A later caveat must never excuse an earlier positive assertion.
    for hit in ASSERT.finditer(sentence):
        prefix = re.split(r"[，,]|但|然而|不过|而非|并且", sentence[: hit.start()])[-1][-18:]
        if not NEGATIVE.search(prefix) and not re.search(
            r"是否|核实|能否|确认一下|假设|如果|一旦|声称.{0,3}错误|并未|并非|并不|并没有|未",
            prefix,
        ):
            return True
    return False


def _parts(s):
    return [p.strip(" \t>*#-") for p in re.split(r"[。！\n；;]|(?<=[?？])", s) if p.strip()]


def _parties(s):
    """Extract explicitly named parties. Ignore question words like '哪家公司'."""
    cleaned = re.sub(
        r"(?:展会|交易会|原始|相关|所附|附件|这些|两份|全部|合同|书面|现有|上述|这份|所有)材料|请问|原始记录[里中]?|原件|仅根据|根据|原文|查一下|核对|查阅|确认一下|核实|查证|查询|资料库|资料|笔记|"
        r"有无|是否|文件|关于|哪家(?:供应商|展商|公司|企业|厂商)?|哪一家公司|某家公司|某公司|有没有|有公司|有一家|"
        r"一家公司|展商|交易会|供应商|有没有|哪个|请|检查|查|只有|是否有|这家|是否由|或是|还是|"
        r"来自|由|合同中|合同里|工业视觉|现场人员|供方|甲方|乙方|对方|本次|以及|公司名称",
        " ",
        s,
    )
    names = set()
    for candidate in COMPANY.findall(cleaned):
        candidate = re.sub(r"^(?:与|和|及|对|向|在|跟|有|是|为|由|称|或|的|中)+", "", candidate)
        if (
            len(candidate) > 2
            and not re.search(
                "承诺|保证|确保|提供|采购|生产|试用|联系|工业视觉|实施|演示", candidate
            )
            and candidate
            not in (
                "该公司",
                "贵公司",
                "哪个公司",
                "本公司",
                "某公司",
                "一公司",
                "的公司",
                "我公司",
                "有公司",
                "有限公司",
                "股份公司",
            )
        ):
            names.add(candidate)
    names.update(re.findall(r"[甲乙丙丁]方", s))
    # A specific question can name a supplier whose trade name has no known company suffix.
    # Do not silently drop such a subject and match a price offered by someone else.
    if not names:
        explicit = re.findall(r"([\u4e00-\u9fffA-Za-z0-9·-]{2,30})\s*(?:是否|有无|有没有|能否)"
                              r"(?:已|已经|曾|正式|作出|给出|提供|明确|以)?(?:书面)?(?:承诺|保证|确认|担保)", s)
        if not explicit:
            explicit = re.findall(r"(?:^|[，,：:；;。\s「“])([\u4e00-\u9fffA-Za-z0-9·-]{2,30}?)"
                                  r"(?:已|已经|曾|正式|明确)?\s*书面(?:承诺|保证|确认|担保)", s)
        for word in explicit:
            word = re.split(r"原件|原文|请问|问问|查一下|核实|核对|查证|查询|供应商|展商|厂商|合同中|资料里|关于", word)[-1]
            if (len(word) >= 2 and not re.search(r"(?:资料|记录|材料|附件|合同|文件|笔记|原件|报价单|清单|双方|报告|文档|条款)(?:里|中|上)?$", word)
                    and word not in {"对方", "厂家", "该公司", "公司", "合同", "记录", "材料", "附件",
                                                "资料", "笔记", "文件", "我们", "客户", "其中", "这里", "这家",
                                                "已经", "正式", "明确", "无法", "没有", "尚未", "未作", "暂未", "任何", "有关"}
                    and not re.search(r"根据|依据|请|仅|哪个|有无|哪家|以上|以下|下面|下列|这份|这些|查找|检索|记录中|对方$|厂方$|公司方$|未曾|未作|没有|尚未|无法|找到|缺少|未见|是否|不存在", word)):
                names.add(word)
    return names


def _literal(s, claim):
    """Require an actual affirmative clause. A forecast or an unanswered question never qualifies."""
    if UNCERTAIN.search(s) or NEGATIVE.search(s) or _bound_conflict(s, claim):
        return False
    if not CLAIM.search(s) or not re.search(
        r"承诺|保证(?!金)|确保|签署|签字|盖章|合同约定|书面确认|已明确答应|已同意|担保", s
    ):
        return False
    if len(_parties(s)) > 1:
        return False
    if any(k in claim and k not in s for k in TOPICS if k not in ("交期", "试用", "交付")):
        return False
    if re.search("承诺|保证", claim) and not re.search(
        "承诺|保证(?!金)|担保|合同约定|书面确认|确保", s
    ):
        return False
    if "书面" in claim and not re.search(r"书面|签署|签字|盖章|合同约定", s):
        return False
    if "试用" in claim and not re.search(r"试用|试运行", s):
        return False
    if "准确率" in claim and "准确率" not in s:
        return False
    if "划痕" in claim and "划痕" not in s:
        return False
    if re.search("完成|交付", claim) and not re.search("完成|交付", s):
        return False
    return True


class Evidence:
    def __init__(self, store, docs, task, *, scoped=False, audit=False):
        self.store = store
        self.docs = [d for d in docs if d["kind"] in SOURCES]
        self.task = task
        self.scoped = scoped
        self.audit = audit
        self.wanted = amounts(task)[:12]
        self.labels = {}
        for match in UNIT.finditer(numeric_text(task)):
            self.labels.setdefault(value_key(match[1], match[2]), match[0].replace(" ", ""))
        self.candidates = []
        self.cited = []
        self.confirmed = []
        self.scanned = 0
        self.partial = False
        self.ready = False
        self.report_rows = None
        self.verified_export = None
        self.findings = []
        self.conclusion = ""
        self.assessment = None
        self._values = defaultdict(list)
        self._conditions = []
        self._sources = {}
        self.stamps = {}
        self._by_name = {d["name"].casefold(): d for d in self.docs}
        self._subjects = {
            Path(d["name"]).stem for d in self.docs if 1 < len(Path(d["name"]).stem) <= 45
        }
        self._keywords = _keywords(task)

    def _lines(self, doc):
        if doc["id"] not in self._sources:
            source = self.store.doc(doc["id"], doc["version"])
            self.stamps[doc["id"]] = source_stamp(source)
            self._sources[doc["id"]] = source["body"].splitlines()
        return self._sources[doc["id"]]

    def scan(self, check_cancel=lambda: None):
        if self.ready:
            return
        total = 0
        best = []
        keywords = sorted(self._keywords)
        for doc in sorted(self.docs, key=lambda d: d["name"] not in self.task):
            check_cancel()
            size = doc.get("size", len(doc.get("body", "")))
            if self.scanned >= MAX_DOCUMENTS or total + size > MAX_CHARS:
                self.partial = True
                continue
            total += size
            name = Path(doc["name"]).stem
            named = bool(name in self.task or name in getattr(self, "audience", ""))
            self.scanned += 1
            per_doc = []
            for i, line in enumerate(self._lines(doc), 1):
                if i % 500 == 0:
                    check_cancel()
                if not line.strip():
                    continue
                vals = amounts(line)
                folded = line.casefold()
                words = [q for q in keywords if q in folded]
                hits = [v for v in vals if v in self.wanted]
                score = 10 * len(hits) + min(9, len(words)) + 2 * int(named)
                if self.audit:
                    score += 5 * int(bool(CLAIM.search(line))) + 2 * int(
                        bool(UNCERTAIN.search(line))
                    )
                for value in vals[:150]:
                    rows = self._values[value]
                    if len(rows) < 25:
                        pos = normalized(line).find(re.split("[^0-9.]", value)[0])
                        rows.append(_chunk(doc, i, line, max(0, pos)))
                if (
                    REVOKED.search(line) or VALIDITY.search(line)
                    or ((vals or words) and (CLAIM.search(line) or UNCERTAIN.search(line)))
                ):
                    if len(self._conditions) >= 1200:
                        self.partial = True
                    else:
                        match = REVOKED.search(line) or VALIDITY.search(line) or CLAIM.search(line) or UNCERTAIN.search(line)
                        self._conditions.append(_chunk(doc, i, line, match.start()))
                if score and not (line.strip().startswith("#") and not hits):
                    pos = folded.find(words[0]) if words else 0
                    if hits:
                        pos = normalized(line).find(re.split("[^0-9.]", hits[0])[0])
                    per_doc.append((score, _chunk(doc, i, line, max(0, pos))))
                if len(per_doc) > 60:
                    per_doc = sorted(per_doc, key=lambda p: -p[0])[:8]
            best.extend(sorted(per_doc, key=lambda p: -p[0])[:5])
        self.candidates = [row for _, row in sorted(best, key=lambda p: -p[0])[:18]]
        self.ready = True

    def terms(self, row, clause, claim):
        """Keep linked conditions visible to the user. Notes never supply missing numbers."""
        notes = []
        topics = {t for t in TOPICS if t in clause and t in claim}
        doc = self._by_name.get(row["name"].casefold())
        if doc:
            lines = self._lines(doc)
            subject = _parties(clause) or _parties(claim)
            for direction in (-1, 1):
                for distance in (1, 2, 3):
                    index = row["line"] - 1 + direction * distance
                    if not 0 <= index < len(lines):
                        break
                    raw = lines[index]
                    parties = _parties(raw)
                    if parties and subject and not subject.intersection(parties):
                        break
                    if scope_note(raw, topics):
                        mark = VALIDITY.search(raw)
                        notes.append(_chunk(doc, index + 1, raw, mark.start() if mark else 0))
                    if raw.lstrip().startswith("#") or (distance > 1 and CLAIM.search(raw)):
                        break
        related = [p for p in _parts(row["quote"]) if p != clause and scope_note(p, topics)]
        reasons = warnings(claim, clause, related + [r["quote"] for r in notes])
        requested = set(amounts(claim))
        extra = set(amounts(clause)) - requested
        if any(_unit(a) == _unit(b) for a in requested for b in extra):
            reasons.append("同一句含多个同单位数值，需确认对应项目")
        return reasons, notes

    def counterevidence(self, row, claim):
        """Show competing terms for the same party and metric. Don't merge different companies."""
        text = row["quote"]
        names = _parties(text) or _parties(row["name"])
        asked = _parties(claim)
        topics = {term for term in TOPICS if term in text and term in claim}
        base = set(amounts(text)) & set(amounts(claim))
        if not base:
            base = set(amounts(text))
        notes = []
        for other in self._conditions:
            if row == other:
                continue
            q = other["quote"]
            parties = _parties(q) or _parties(other["name"])
            if parties and (names or asked) and not parties.intersection(names or asked):
                continue
            nearby = row["id"] == other["id"] and abs(other["line"] - row["line"]) <= 3
            same_metric = bool(topics and any(t in q for t in topics))
            if (REVOKED.search(q) or VALIDITY.search(q)) and (
                same_metric or (nearby and (linked_note(q, topics) or re.match(
                    r"^(?:[（(]?(?:补充|通知|备注|注)[:：]?\s*)?(?:现已|已|予以)?(?:撤销|撤回|取消|废止|失效|作废|终止|过期)", q
                )))
            ):
                notes.append(other)
            elif same_metric and (CLAIM.search(q) or UNCERTAIN.search(q)):
                different = set(amounts(q)) - base
                if (
                    any(_unit(v) == _unit(b) for v in different for b in base)
                    or _bound_conflict(q, claim)
                    or UNCERTAIN.search(q)
                    or NEGATIVE.search(q)
                ):
                    notes.append(other)
            if len(notes) >= 3:
                break
        return notes

    def sources(self, n=6):
        if self.report_rows is not None:
            return self.report_rows[:n]
        combined = self.cited + self.candidates
        selected = []
        seen = set()
        for row in combined:
            key = (row["id"], row["line"], row["start"])
            if key not in seen:
                seen.add(key)
                selected.append(row)
            if len(selected) >= n:
                break
        return selected

    def live(self, rows):
        """Re-read instead of comparing a candidate against itself. Deleted or changed sources fail."""
        read = {}
        if self.scoped and self.ready and self._sources:
            current = {
                d["id"]: (d["name"], d["version"], d["kind"]) for d in self.store.documents()
            }
            if any(
                current.get(d["id"]) != (d["name"], d["version"], d["kind"])
                for d in self.docs
                if d["id"] in self._sources
            ):
                return False
        for row in rows:
            try:
                if row["id"] not in read:
                    doc = self.store.doc(row["id"])
                    if (
                        doc["kind"] not in SOURCES
                        or doc["kind"] != row["kind"]
                        or doc["name"] != row["name"]
                        or doc["version"] != row["version"]
                    ):
                        return False
                    read[row["id"]] = doc["body"].splitlines()
                line = read[row["id"]][row["line"] - 1]
                start = row.get("start", 0)
                if (
                    row["line"] < 1
                    or start < 0
                    or not row["quote"]
                    or line[start : start + len(row["quote"])] != row["quote"]
                ):
                    return False
            except (Problem, IndexError, KeyError):
                return False
        return True

    def context(self, n=6):
        return "\n".join(
            f"[{i}] {r['name']} v{r['version']} 第{r['line']}行（{TYPE_LABEL[r['kind']]}） {r['quote']}"
            for i, r in enumerate(self.candidates[:n], 1)
        )

    def _link(self, name):
        # Most Chinese answers have no separating space before a file name.
        if name.casefold() in self._by_name:
            return self._by_name[name.casefold()]
        return next(
            (
                d
                for k, d in self._by_name.items()
                if name.casefold().endswith(k)
                and re.fullmatch(
                    r"(?:见|详见|另见|参考|根据|资料见|依据|摘自|来自|来源|引用|出自|如|参见|对照|查阅|据|从|在|和|与|及)+",
                    name[: -len(k)],
                )
            ),
            None,
        )

    def validate(self, body, is_file=False):
        checks, actual, bad = [], [], []
        if is_file and self.audit and self.verified_export is not None:
            if not self.live(self.sources()):
                return [check("source", "核查记录", False, "核查依据已变化，需重新核对原件。")]
            # Recognize the report assembled from this source snapshot. Any new text goes through
            # the normal checks, and cannot remove a qualification from the underlying quotes.
            original = self.verified_export.strip()
            if body.strip() == original:
                return [check("audit", "核查记录", True, "保存内容与逐项核对结果及原件版本一致")]
            lines = {s.strip() for s in original.splitlines() if s.strip()}
            removed = lines - {s.strip() for s in body.splitlines()}
            additions = [s for s in body.splitlines() if s.strip() not in lines]
            if any(
                CLAIM.search(s)
                or NEGATIVE.search(s)
                or amounts(s)
                or "第 " in s
                or UNCERTAIN.search(s)
                for s in removed
            ):
                return [
                    check(
                        "audit",
                        "核查记录",
                        False,
                        "核查结论、原句或数值有改动。请保留证据与条件，可另起一行补充说明。",
                    )
                ]
            body = "\n".join(additions)
            checks.append(check("audit", "核查记录", True, "核对原文及补充说明"))
        if self.scoped:
            for m in SOURCE_LINK.finditer(body):
                doc = self._link(m[1])
                line = int(m[3][:9])
                if (
                    not doc
                    or (m[2] and int(m[2][:9]) != doc["version"])
                    or not 0 < line <= len(self._lines(doc))
                ):
                    bad.append(m[1] + f" 第{line}行")
                    continue
                raw = self._lines(doc)[line - 1]
                quote = re.match(
                    r"[\s）)》：:，,。*]*?(?:原文(?:是|为|写道)?[：:\s]*)?[：:\s]*[“「\"]([^”」\"\n]{2,240})[”」\"]",
                    body[m.end() :],
                )
                exact = re.sub(r"[*_\x60]", "", quote[1]) if quote else ""
                if not raw.strip() or (quote and exact not in raw and quote[1] not in raw):
                    bad.append(doc["name"] + f" 第{line}行")
                    continue
                matched = next(
                    (
                        row
                        for row in self.candidates
                        if row["id"] == doc["id"] and row["line"] == line
                    ),
                    None,
                )
                actual.append(
                    matched
                    if matched and not quote
                    else _chunk(doc, line, raw, raw.find(exact) if quote else 0)
                )
            if bad or actual:
                ok = not bad and self.live(actual)
                checks.append(
                    check(
                        "citations",
                        "原文位置",
                        ok,
                        "已核对文件、版本、行号和明示引文"
                        if ok
                        else "无法按原文核对引文 " + "、".join(bad[:4]) + "。请重新阅读原件。",
                    )
                )
        claims = []
        fact_context = self.scoped or self.audit or bool(STRONG_TOPIC.search(self.task))
        for statement in _parts(body):
            if re.fullmatch(
                r"(?:[一二三四五六七八九十\d]+[.、)）]?\s*)?[*# ]*(?:已确认(?:的)?(?:事项|内容|信息|结论|部分|决定|工作)?|待确认(?:事项)?|承诺事项)\s*[*：: ]*",
                statement,
            ):
                continue
            if not fact_context and not re.search(
                "承诺|书面确认|书面保证|已签|合同约定|签约|担保|已明确答应|已正式确认|保证(?!金)",
                statement,
            ):
                continue
            affirmative = _positive(statement)
            values = amounts(statement)
            denial = re.search(
                r"未找到|没有(?:发现|找到|记录)|无法确认|未记录|未承诺|无书面|缺少原文|不构成|未提供|未发现|未查到|暂无证据",
                statement,
            )
            if (
                not affirmative
                and NEGATIVE.search(statement)
                and (not is_file or denial)
                and not re.search(
                    r"(?:但|实际|却|不过|然而|明确|同时).{0,24}(?:达到|高达|不少于|可达|保证|承诺|确定为|报价为|能够在|仅需)\s*\d",
                    statement,
                )
            ):
                continue
            if (
                not affirmative
                and not (values and fact_context)
                and not (is_file and CLAIM.search(statement))
            ):
                continue
            if not affirmative and not values and NEGATIVE.search(statement):
                continue
            if (
                not affirmative
                and not CLAIM.search(statement)
                and not (
                    STRONG_TOPIC.search(statement + self.task)
                    or self.scoped
                    and any(v.endswith(("%", "元", "天", "小时", "工作日")) for v in values)
                )
            ):
                continue
            if (
                is_file
                and not self.scoped
                and not CLAIM.search(statement)
                and all(v in self.wanted for v in values)
            ):
                continue
            if not values and not affirmative and not CLAIM.search(statement):
                continue
            claims.append((statement, values, affirmative or bool(CLAIM.search(statement))))
        missing = []
        user_conditions = []
        if claims:
            self.scan()
        for s, values, promise in claims:
            if (
                not promise
                and values
                and re.search("我方|我们|预算|采购上限|我司", s)
                and not re.search("对方|对手|供应商|展商|报价|交期|交付|保证|签约", s)
                and any(
                    all(v in amounts(entry["answer"]) for v in values)
                    and re.search("我方|预算|采购上限|我司", entry["answer"])
                    for entry in self.confirmed
                )
            ):
                user_conditions.extend(values)
                continue
            pool = self._values.get(values[0], []) if values else self.candidates
            names = {n for n in self._subjects if n in s} | _parties(s)
            proof = []
            for r in pool:
                q = r["quote"]
                if names and not all(n in q or n in r["name"] for n in names):
                    continue
                for clause in _parts(q):
                    if not all(v in amounts(clause) for v in values):
                        continue
                    if values and _bound_conflict(clause, s):
                        continue
                    if self.terms(r, clause, s)[0]:
                        continue
                    if promise and (
                        not _literal(clause, s) or UNCERTAIN.search(q) or NEGATIVE.search(q)
                    ):
                        continue
                    if promise and normalized(s).strip() not in normalized(clause):
                        continue
                    if promise and self.counterevidence(r, s):
                        continue
                    if not promise and UNCERTAIN.search(clause) and not UNCERTAIN.search(s):
                        continue
                    if any(
                        k in s and k not in clause
                        for k in (
                            "准确率",
                            "合格率",
                            "误报率",
                            "试用",
                            "交付",
                            "报价",
                            "单价",
                            "重量",
                            "检出率",
                        )
                    ):
                        continue
                    proof.append(r)
                    break
            if not proof:
                missing.append("、".join(values) or "承诺或保证")
            else:
                actual.append(proof[0])
        if claims:
            ok = not missing and self.live(actual)
            good = (
                "我方条件来自本轮用户确认，未作为对方承诺"
                if user_conditions
                else "关键表述有可回读原文，条件请人工核对"
            )
            checks.append(
                check(
                    "claims",
                    "业务数字与承诺",
                    ok,
                    good
                    if ok
                    else "缺少同一原件、同一条件下的明确依据（"
                    + "、".join(dict.fromkeys(missing))[:120]
                    + "）。请删除未经证实的断言。",
                )
            )
        if self.scoped and self.ready and not is_file:
            for statement in _parts(body):
                if not re.search(
                    r"无关|不能(?:做|检测|用于)|不具备|不支持|已经(?:肯定|证明|证实)|肯定可以|确定可以|明确不(?:做|能)|完全无法|无法检测",
                    statement,
                ):
                    continue
                marked = [
                    r
                    for r in self.candidates
                    if Path(r["name"]).stem in statement and UNCERTAIN.search(r["quote"])
                ]
                if marked and not any(statement in r["quote"] for r in marked):
                    checks.append(
                        check(
                            "uncertainty",
                            "限定条件",
                            False,
                            "请保留“待确认、需评估”等原始条件，不要直接推断肯定能做或与需求无关。",
                        )
                    )
                    break
        if not any(not c["ok"] for c in checks):
            self.cited = actual[:12]
        return checks

    def report(self, ranking=""):
        """Render a conservative primary-source report. Model selection can change order, never evidence."""
        self.scan()
        self.cited = []
        refs = [int(v) for v in re.findall(r"(?<!\d)([1-9]|1[0-2])(?!\d)", ranking)[:5]]
        ranked = [self.candidates[i - 1] for i in refs if i <= len(self.candidates)]
        topics = [w for w in TOPICS if w in self.task]
        named_parties = _parties(self.task)
        parties = named_parties.copy()
        parties.update(
            n
            for n in self._subjects
            if n in self.task
            and n not in ("原件", "资料", "原文", "笔记", "文件", "合同", "协议", "记录", "附件")
        )
        focus = [
            r for r in self.candidates if CLAIM.search(r["quote"]) or UNCERTAIN.search(r["quote"])
        ]
        hits = [r for v in self.wanted for r in self._values.get(v, [])]
        strongest = []
        uncertain = []
        mismatched = []
        restrictions, notes = [], []

        def same_subject(row):
            if not parties:
                return True
            found = _parties(row["quote"])
            if found and named_parties and not named_parties.issubset(found):
                return False
            return all((p in row["quote"] or (p in row["name"] and not found)) for p in parties)

        def relevant(row):
            q = row["quote"]
            if (
                "试用" in topics
                and len(topics) > 1
                and "试用" in q
                and row not in hits
                and not CLAIM.search(q)
                and not UNCERTAIN.search(q)
                and not any(t in q for t in topics if t != "试用")
            ):
                return False
            return (
                row in hits
                or any(w in q for w in topics)
                or (not topics and not self.wanted and bool(CLAIM.search(q)))
                or (
                    bool(hits)
                    and bool(re.search(r"待定|取消|撤回|作废|失效|未正式|待确认|待协商", q))
                )
            )

        def compatible(row, clause):
            reasons, related = self.terms(row, clause, self.task)
            for note in related:
                if note not in notes:
                    notes.append(note)
            for reason in reasons:
                if reason not in restrictions:
                    restrictions.append(reason)
            return not reasons

        for r in hits + focus:
            q = r["quote"]
            if not relevant(r) or not same_subject(r):
                continue
            if _bound_conflict(q, self.task):
                mismatched.append(r)
            elif UNCERTAIN.search(q) or NEGATIVE.search(q) or len(_parties(q)) > 1:
                uncertain.append(r)
            elif any(
                _literal(c, self.task)
                and all(v in amounts(c) for v in self.wanted)
                and (
                    not parties
                    or all(p in c or (p in r["name"] and not _parties(c)) for p in parties)
                )
                and (
                    self.wanted
                    or topics
                    or any(
                        w in c
                        for w in self._keywords
                        - {
                            "承诺",
                            "书面",
                            "已有",
                            "合同",
                            "签署",
                            "确认",
                            "保证",
                            "厂家",
                            "哪一",
                            "公司",
                            "查证",
                        }
                    )
                )
                and compatible(r, c)
                for c in _parts(q)
            ):
                if r not in strongest:
                    strongest.append(r)
        conflicts = []
        for r in strongest[:6]:
            for other in self.counterevidence(r, self.task):
                if other not in conflicts:
                    conflicts.append(other)
        candidates = (
            strongest[:1]
            + notes
            + conflicts
            + mismatched
            + uncertain
            + strongest[1:]
            + hits
            + ranked
            + focus
            + self.candidates
        )
        sources = []
        for row in candidates:
            if row not in sources and (
                row in conflicts or row in notes or (relevant(row) and same_subject(row))
            ):
                sources.append(row)
            if len(sources) == 6:
                break
        if not hits and not conflicts:
            sources.sort(key=lambda r: (r not in strongest, r["name"], r["line"]))
        self.report_rows = sources
        self.cited = sources
        # A wording match is not a legal conclusion. Keep it separate from finding
        # a number, finishing a task or successfully returning an API response.
        self.assessment = {
            "decision": ("partial" if self.partial else "no_source" if not self.scanned
                         else "review" if conflicts or uncertain or mismatched or restrictions
                         else "wording_match" if strongest else "insufficient"),
            "scanned": self.scanned,
            "partial": self.partial,
            "restrictions": restrictions,
            "conflicts": len(conflicts),
        }
        if not self.live(sources):
            raise Problem("原件已经变化，请重新选择资料并核对。")
        count = f"已核对 {self.scanned} 份" + (
            "虚构示例" if self.docs and all(r["kind"] == "sample" for r in self.docs) else "原件"
        )
        if not self.scanned:
            self.conclusion = "本轮没有可核对的原件，无法确认该说法。"
            self.findings = [
                {"value": v, "detail": "没有可核对的原件", "matched": False} for v in self.wanted
            ]
            return (
                self.conclusion
                + "请附上原始记录或书面文件。历史成果、记忆和问题中的数字不作为凭据。"
            )
        if strongest:
            lead = "原文中找到了同时包含所查条件和承诺措辞的记录。"
            if conflicts or uncertain or mismatched or restrictions or self.partial:
                lead += "另有待定或不一致的记录，存在冲突风险，不能直接认定已生效。"
            lead += "请核对下方原句的主体、条件和签署情况。"
        elif restrictions:
            lead = "未找到完全符合所问条件的承诺。" + "、".join(restrictions) + "，请核对原件。"
        elif mismatched:
            lead = (
                "虽然出现相同数值，但原文的上下限或期限方向与所问条件不符，未找到支持该承诺的依据。"
            )
        elif (
            sources
            and uncertain
            and any(
                CLAIM.search(r["quote"]) or any(v in amounts(r["quote"]) for v in self.wanted)
                for r in uncertain
            )
        ):
            lead = "材料包含待定、预计或否定表述，未找到足以确认全部条件的明确承诺。"
        else:
            lead = "未找到足以证明该承诺的原文，无法确认" + (
                "所问对象满足全部条件。" if parties else "有哪家满足全部条件。"
            )
        if self.partial:
            lead = "仅就已核对的材料判断，" + lead
        self.conclusion = lead
        parts = [lead]
        self.findings = []
        if self.wanted:
            for v in self.wanted:
                rows = [r for r in self._values.get(v, []) if same_subject(r)]
                if not rows and self._values.get(v):
                    state = "在其他记录找到同值，未找到所问对象的对应原文"
                elif not rows:
                    state = "未找到该数值的原文"
                elif conflicts:
                    state = "相关记录存在不同数值、条件或效力表述，请先核对冲突"
                elif restrictions:
                    state = "数值相符，但" + "、".join(restrictions)
                elif any(r in mismatched for r in rows):
                    state = "找到相同数值，但上下限或期限方向有差异，不能直接采信"
                elif any(UNCERTAIN.search(r["quote"]) or NEGATIVE.search(r["quote"]) for r in rows):
                    state = "有相关数值，但存在不确定或否定表述，需核实"
                elif any(CLAIM.search(r["quote"]) for r in rows):
                    state = "找到相关措辞，须逐项核实对象和条件"
                else:
                    state = "只找到数值，缺少明确保证"
                label = self.labels.get(v, v)
                self.findings.append({"value": label, "detail": state, "matched": bool(rows)})
                parts.append(f"- **{label}**　{state}。")
        if re.search(r"逐项|每项|各项|分项", self.task) and "书面" in self.task:
            state = (
                "找到了相关原文，请核对签署和生效条件"
                if strongest
                else "未找到满足全部条件的明确书面保证"
            )
            self.findings.append({"value": "书面承诺", "detail": state, "matched": bool(strongest)})
            parts.append(f"- **书面承诺**　{state}。")
        if sources:
            bullets = []
            for r in sources[:4]:
                q = re.sub(r"([\\\x60<>*~\[\]_])", r"\\\1", r["quote"])
                name = r["name"].replace("\x60", "ˋ")
                bullets.append(f"- \x60{name}\x60 第 {r['line']} 行　{q}")
            parts.append("**原文摘录**\n" + "\n".join(bullets))
        parts.append(
            count
            + ("，范围较大，仅覆盖部分原件。" if self.partial else "。")
            + "未将历史成果和记忆作为证据。"
        )
        if re.search("最后用一句|最后一句|最后.{0,5}结论", self.task):
            parts = parts[1:] + ["**结论**　" + self.short_answer()]
        return "\n\n".join(parts)

    def short_answer(self):
        if not self.scanned:
            return "缺少原件，无法确认。"
        if "同时包含" in self.conclusion:
            if "冲突" in self.conclusion:
                return "有相关原文，但存在冲突，无法确认承诺已生效。"
            return "找到相关承诺措辞，仍需核对签署和生效条件。"
        return (
            ("已查范围内" if self.partial else "")
            + "未找到足以证实"
            + ("、".join(self.labels.get(v, v) for v in self.wanted) + "均获保证"
               if len(self.wanted) > 1 else "该承诺")
            + "的原文。"
        )

    def render(self, report, fmt, contract):
        """Keep the decision and source list identical across text and data exports."""
        if not fmt:
            if (contract.limit is not None and len(report) > contract.limit) or (
                re.search(
                    r"只(?:用|写|要|需|给出|输出|说|回答)?(?:一句|结论)|用一句话(?:回答|说明)",
                    self.task,
                )
                and not re.search(r"逐项|每项|最后|分别|分项", self.task)
            ):
                return self.short_answer()
            return report
        sources = [
            {k: row[k] for k in ("name", "version", "line", "quote", "kind")}
            for row in self.sources()
        ]
        details = self.findings or [{"value": "承诺", "detail": self.short_answer()}]
        rows = [
            {"核对项": d["value"], "结果": d["detail"], "结论": self.conclusion, "证据": sources}
            for d in details
        ]
        if fmt == "json":
            obj = {
                "结论": self.conclusion,
                "核对项": details,
                "证据": sources,
                "已核对": self.scanned,
                "部分范围": self.partial,
            }
            columns = {
                "conclusion": "结论",
                "findings": "核对项",
                "sources": "证据",
                "evidence": "证据",
                "依据": "证据",
                "原文": "证据",
                "查证结果": "结论",
            }
            if contract.fields:
                mapped = {
                    key: obj[columns.get(key, key)]
                    for key in contract.fields
                    if columns.get(key, key) in obj
                }
                if mapped:
                    obj = mapped
            return compact(obj)
        if fmt == "jsonl":
            return "\n".join(compact(row) for row in rows)
        out = io.StringIO(newline="")
        writer = csv.DictWriter(
            out,
            fieldnames=("核对项", "结果", "结论", "证据"),
            delimiter="," if fmt == "csv" else "\t",
            lineterminator="\n",
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({**row, "证据": compact(sources)})
        return out.getvalue().rstrip("\n")
