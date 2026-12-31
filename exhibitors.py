"""比较有明确演示记录的展商。选择阶段只接收原件片段，交付时保留原句与条件。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from evidence import UNCERTAIN, _chunk, _keywords
from storage import Problem

DEMO = re.compile(
    r"展位演示|现场演示|演示项目|演示内容|展示了|现场展示|演示了|实际演示|演示[：:]|实测[：:]|展品[：:]"
)
TODO = re.compile(
    r"待确认|会后可问|待核实|未明确|待定|待评估|还需|另行评估|有待|未确定|待回复|待验证|待协商"
)
HESITANT = re.compile(
    r"另行评估|尚需|待确认|待定|不确定|暂不|未(?:展示|演示|确认|说明|测试)|无(?:法|相关)|没有|不具备|不支持|并非|不能|不适[合用]|尚无|不做|未能|不包括|需要.{0,5}(?:评估|核实|确认|验证)|预计|可能|拟于|计划"
)
NON_DEMO = re.compile(
    r"^(?:主题|联系人|展位号|电话|设备编号|会后可问|下一步|备注|安排|疑问|待办|项目背景|采购需求|测试要求)[：:]"
)
DIRECT = re.compile(
    r"安装条件|试用安排|试用计划|样件|是否能直接|直接确定|有无演示|态度|还需|意见|待定|待确认"
)
ACTION = re.compile(r"联系|推荐|更适合|更符合|更合适|优先|该选|选择哪|比较|对比")
EXCLUDED = re.compile(
    r"保存|写入|记住|创建|生成|起草|输出.{0,5}(?:json|csv)|写一|[0-9一二两三四五六七八九十]+字|邮件|发给|翻译|核算|统计|计算|改写|润色|报价|调研|联系人|电话|网页|编程|代码|制定|设计|原理|任务清单|演示脚本|合同|单价|准确率|百分比|[0-9]+[%％]",
    re.I,
)


def md(s):
    return re.sub(r"([\\\x60<>*~\[\]_|])", r"\\\1", s)


@dataclass
class Record:
    title: str
    heading: str
    source: dict
    score: int
    clear: bool
    conditional: bool

    @property
    def quote(self):
        return self.source["quote"]

    @property
    def link(self):
        return f"「{md(self.source['name'])}」第 {self.source['line']} 行"


def topic_terms(task, names):
    body = task
    for n in names:
        body = body.replace(n, " ")
    body = re.sub(
        r"\.(?:md|txt|csv|pdf|docx)\b|查阅|资料库|请|展会|交易会|展商|展位|供应商|展览|笔记|资料|原文|演示|对比|比较|依据|分析|哪个|哪家|公司|现场|分别|说明|能力|我要|检测能力|检查能力|适合|是否|优先|联系|找出|标注|两家|对于|需要|应该|只给出|标明|回答|指出|注明|文件|查找|态度|结论|确认|方案|哪些|提供|详细|注明|用表格|表格|更合适|引用|注明|给出|什么|列出|项目|查一下|信息|业务|内容|提到|试用安排|能否|直接|确定|以及|行号|条件|并且|记录了|对方|提问|只能|相关|性能|发现|进行|情况|用来|擅长|关于|请问|原件|查证|依据|查找|哪一|谁的|谁能|一家|还有|可以|注明|实际",
        " ",
        body,
    )
    body = re.sub(
        r"检查|检测|测量|支持|技术|生产|配合|验证|适用|功能|设备|方案|处理|用途|适合|现场",
        " ",
        body,
    )
    return _keywords(body) - {"是否", "能否", "可以", "样子", "如果", "目前", "比较"}


def _terms(s, terms):
    s = s.casefold()
    return {word for word in terms if word in s}


def requested_capabilities(task):
    """Only award a capability match on its distinguishing feature, never just on the workpiece."""
    features = set(
        re.findall(
            r"划痕|裂纹|凹坑|锈蚀|锈斑|磕碰|气孔|污点|缺口|色差|毛刺|异物|划伤|缺陷|变形|"
            r"厚度|直径|段差|平面度|粗糙度|垂直度|高度|深度|宽度|精密度|间隙|尺寸|重量|"
            r"搬运|分拣|码垛|焊接|点胶|打标|贴标|盘点|装配|打包|装卸|拣选|定位|读码|计数",
            task,
        )
    )
    if features:
        return features
    # "某某检测" may describe a new capability. Keep its final noun even outside known vocabulary.
    for m in re.finditer(
        r"([\u4e00-\u9fff]{2})(?:的)?(?:检测|检查|识别|测量|监测)(?=[？?。的能和及，,；\s]|$)", task
    ):
        if m[1] not in (
            "进行",
            "我要",
            "需要",
            "可以",
            "能够",
            "能否",
            "是否",
            "适合",
            "演示",
            "实现",
            "支持",
            "用来",
            "用于",
            "具备",
            "负责",
            "方面",
            "工业",
            "视觉",
            "自动",
            "在线",
            "现场",
        ):
            features.add(m[1])
    return features


def _selection_score(text, terms, required=()):
    # Split before a negative qualification. An unrelated demonstrated capability must not inherit
    # a second capability mentioned only as "requires further evaluation".
    clauses = re.split(r"[。；，,;！?？]\s*|(?:但是|不过|而且|但|然而)", text)
    matched = set()
    pending = set()
    confirmed = set()
    possible = set()
    for clause in clauses:
        hits = _terms(clause, terms)
        if HESITANT.search(clause):
            pending |= hits
            possible |= _terms(clause, required)
        else:
            matched |= hits
            confirmed |= _terms(clause, required)
    if required and (not set(required) <= confirmed or possible):
        return 0, len(possible | pending)
    return len(matched), len(pending)


def shortlist(ev):
    task = ev.task
    if (
        not ev.scoped
        or ev.audit
        or EXCLUDED.search(task)
        or len(task) > 450
        or not ev.docs
        or ev.partial
        or not re.search("哪家|展商|展会|展位|供应商|演示|交易会|测控|试用安排|先联系|参展", task)
    ):
        return None
    if not re.search(
        r"哪家|哪一|什么|试用安排|是否|谁|待确认|对比|比较|先联系|态度|更适合|演示.{0,6}了什么|能否",
        task,
    ):
        return None
    names = [Path(d["name"]).stem for d in ev.docs]
    named = [n for n in names if n in task]
    terms = topic_terms(task, names)
    direct = bool(DIRECT.search(task) and named and not ACTION.search(task))
    compare = bool(ACTION.search(task))
    if not terms and not direct and not named:
        return None
    # In a comparison, weight the requested use over the shared industry category.
    decision = re.search(
        r"(?:适合|我要|用于|用来|目标是|需求是|想要|适用于)([^，。！？?；\n]{2,70})", task
    )
    precise = topic_terms(decision[1], names) if decision else set()
    if not precise and compare:
        parts = re.split(r"[，。；\n]", task)
        groups = [
            topic_terms(part, names)
            for part in parts
            if re.search(r"划痕|测量|检查|表面|检测|搬运|识别|机器人|分拣|仓储", part)
        ]
        precise = max(groups, key=len, default=set())
    if direct and "试用安排" in task:
        precise = {"试用", "安排"}
    if not precise:
        precise = terms
    criteria = requested_capabilities(decision[1] if decision else task) if not direct else set()
    precise = precise | criteria
    all_rows, follow, context = [], {}, []
    for doc in ev.docs:
        name = Path(doc["name"]).stem
        if named and name not in named and (not compare or len(named) > 1):
            continue
        lines = ev._lines(doc)
        if len(lines) > 300 or any(len(x) > 1100 for x in lines):
            continue
        title = next(
            (
                s.strip("# \t")
                for s in lines[:3]
                if s.strip().startswith("#") and 1 < len(s.strip("# \t")) < 40
            ),
            name,
        )
        labelled = any(DEMO.search(s) for s in lines)
        if not labelled and not (title == name and any(re.match(r"主题[：:]", s) for s in lines)):
            continue
        for i, s in enumerate(lines, 1):
            if not s.strip() or s.lstrip().startswith("#"):
                continue
            pos = next((s.find(w) for w in sorted(precise) if w in s), 0)
            row = _chunk(doc, i, s, max(0, pos))
            snippet = row["quote"]
            if TODO.search(s) or s.startswith("会后"):
                follow.setdefault(doc["id"], []).append(row)
            if (
                direct
                and name in named
                and ((not precise and TODO.search(s)) or _terms(snippet, precise))
            ):
                if not re.match(r"^(?:主题|联系人|电话)[：:]", s):
                    all_rows.append(
                        Record(
                            title,
                            name,
                            row,
                            len(_terms(snippet, precise)),
                            not bool(HESITANT.search(snippet)),
                            bool(HESITANT.search(snippet)),
                        )
                    )
                continue
            if direct or NON_DEMO.search(s):
                continue
            if not (DEMO.search(s) or (not labelled and not UNCERTAIN.search(s))):
                continue
            yes, no = _selection_score(snippet, precise, criteria)
            # A shared domain label by itself cannot prove the requested capability.
            if not yes and not no and not (name in named and compare):
                if criteria and DEMO.search(s):
                    context.append(
                        Record(title, name, row, len(_terms(snippet, precise)), False, False)
                    )
                continue
            all_rows.append(Record(title, name, row, yes, yes > 0, no > 0))
    if not all_rows:
        all_rows = [r for r in context if r.score] or context
    if not all_rows:
        return None
    all_rows.sort(key=lambda x: (-x.score, not x.conditional, x.title, x.source["line"]))
    if len(all_rows) > 12:
        return None
    return all_rows, follow, direct, compare


def rank_prompt(pool):
    return "\n".join(f"[{n}] {r.title}　{r.quote}" for n, r in enumerate(pool, 1))


def assemble(ev, selection, options):
    pool, follow, direct, compare = options
    valid = sorted(
        {
            int(x)
            for x in re.findall(r"(?<!\d)(?:1[0-2]|[1-9])(?!\d)", selection)
            if 1 <= int(x) <= len(pool)
        }
    )
    voted = [pool[n - 1] for n in valid]
    scores = [r.score for r in pool if r.clear]
    # Model choice may break ties in presentation order, never invent a source or upgrade a condition.
    best = max(scores, default=0)
    first = [r for r in pool if r.clear and r.score == best]
    first.sort(key=lambda r: r not in voted)
    records = list(dict.fromkeys(r.title for r in first))
    chosen = first[:4] if first else pool[:3]
    if direct:
        chosen = pool[:3]
    elif compare or (first and any(r.conditional for r in pool)):
        chosen = chosen + [r for r in pool if r not in chosen and (r.conditional or compare)][:4]
    if not chosen:
        return "", []
    if direct:
        row = chosen[0]
        lead = f"**{md(row.title)}** 的记录如下。"
        if row.conditional:
            lead = f"**{md(row.title)}** 的记录保留了条件，仍需核实。"
    elif not first:
        if any(r.conditional for r in chosen):
            lead = "目前仅找到需要进一步确认的记录，不能据此认定已演示这项能力。"
        else:
            lead = "未找到明确演示所问能力的记录。以下是现有演示内容，供核对。"
    elif (
        compare
        and len(records) == 1
        and re.search(r"联系|推荐|更适合|更符合|更合适|优先|该选|选择哪", ev.task)
    ):
        lead = f"建议优先联系 **{md(records[0])}**。它的演示记录与需求直接相关。"
    elif len(records) == 1:
        lead = f"对应的展商是 **{md(records[0])}**。"
    else:
        lead = "有多份演示记录与需求相关，仅凭现有材料无法排出明确先后。"
    used = []
    entries = []
    for row in chosen:
        if row.source in used:
            continue
        used.append(row.source)
        quote = md(row.quote)
        title = md(row.title)
        kind = (
            "需进一步评估"
            if row.conditional and not row.clear
            else ("有演示记录" if row.clear else "其他演示")
        )
        if direct:
            entries.append(f"- {row.link}　{quote}")
        elif compare and "表格" in ev.task:
            entries.append(f"| {title} | {kind} | {quote} | {row.link} |")
        else:
            entries.append(f"- **{title}**　{quote}（{row.link}）")
    if compare and not direct and "表格" in ev.task:
        entries[:0] = ["| 展商 | 判断 | 原文 | 出处 |", "| --- | --- | --- | --- |"]
    if not direct and re.search("待确认|待核|会后|追问|还需|进一步|下一步|跟进", ev.task):
        more = []
        for row in chosen:
            for line in follow.get(row.source["id"], []):
                if line in used or len(used) >= 10:
                    continue
                more.append(
                    f"- **{md(row.title)}**　{md(line['quote'])}（「{md(line['name'])}」第 {line['line']} 行）"
                )
                used.append(line)
        if more:
            entries += ["\n**待确认事项**", *more]
    if not ev.live(used):
        raise Problem("展商笔记已变化，请重新核对。")
    answer = lead + "\n\n" + "\n".join(entries)
    return answer, used
