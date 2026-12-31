"""交付约束只从用户任务提取。模型提稿、人工改稿和磁盘回读共用这一套检查。"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass

from actions import strict_json, verify_file


def number(s):
    if s.isdecimal():
        return int(s)
    digits = {c: i for i, c in enumerate("零一二三四五六七八九")}
    digits.update(两=2, 〇=0)
    total = pending = 0
    for c in s:
        if c in digits:
            pending = digits[c]
        else:
            total += (pending or 1) * {"十": 10, "百": 100, "千": 1000}[c]
            pending = 0
    return total + pending


def length_limit(task):
    n = r"(\d{1,6}|[零一二两三四五六七八九十百千〇]{1,9})"
    m = re.search(
        r"(不超过|不得超过|不能超过|上限(?:为|是)?|最多|至多|少于|低于|小于|不多于|限制在)\s*"
        + n
        + r"\s*个?字(?:符)?|"
        + n
        + r"\s*个?字(?:符)?(?:以内|之内|内|以下)",
        task,
    )
    if not m:
        return None
    return max(0, number(m[2] or m[3]) - int(m[1] in ("少于", "低于", "小于")))


def required_fields(task):
    m = re.search(
        r"(?:必填字段|必需字段|必须字段|字段名|字段|列名|表头|列标题|键名)\s*"
        r"(?:按顺序|依次|分别|至少|必须|需|应当|应)?\s*(?:包含|包括|含有|有|含|是|为|用|设为|[:：])"
        r"\s*[:：]?\s*([^。\r\n；;！？]{1,260})",
        task,
    )
    if not m:
        m = re.search(
            r"(?:必须|至少|需要|需)?(?:包含|包括|含有|含)\s*([^。；\r\n]{1,160}?)\s*(?:这[几一二两三四五六七八九十\d]+个?)?(?:字段|列|键)(?:[。，；\s]|$)",
            task,
        )
    if not m:
        return ()
    raw = re.split(
        r"[，,](?=(?:并|再|每|数据|内容|请|其中|不要|\d+\s*月|保存|文件|要求|共|需|按|注意))|\s+(?:三个|两个|字段|并|保存为)",
        m[1],
    )[0]
    raw = re.sub(r"(?:这?[一二两三四五六七八九十\d]+个)?(?:字段|列名|列|键名)$", "", raw).strip(
        " []【】"
    )
    raw = re.sub(r"[（(][^()（）]*(?:必填|可选|非空|整数|字符串|数字)[^()（）]*[）)]", "", raw)
    parts = [
        s.strip(" \t'\"‘’“”「」\x60")
        for s in re.split(r"[,，、|/]|(?:和|以及|与)(?=[A-Za-z_\"'\x60\u4e00-\u9fff])", raw)
    ]
    if (
        not parts
        or len(parts) > 35
        or any(not re.fullmatch(r"[\w.%-][\w.%()（） /-]{0,45}", x) for x in parts)
    ):
        return ()
    return tuple(dict.fromkeys(parts))


def check(code, label, ok, detail, waivable=False):
    return {"code": code, "label": label, "ok": bool(ok), "detail": detail, "waivable": waivable}


def verdict(items):
    failed = [c for c in items if not c["ok"]]
    return {
        "items": items,
        "ok": not failed,
        "can_except": bool(failed) and all(c["waivable"] for c in failed),
        "issues": [c["detail"] for c in failed],
    }


DAILY_MINUTES = re.compile(
    r"(?:每天|每日|一天)(?:只有|只用|最多|可用|约|能用|可安排|安排|有|不超过|投入|学习|练习|可投入){0,3}\s*(\d{1,4})\s*分钟"
)
WEEK_SPAN = re.compile(
    r"([一二两三四五六七八九十\d]{1,2})\s*周(?:内|时间|学习|的|计划|做|完成|制定|安排|训练|开发)"
)


def agent_practice_plan(task):
    """Optional local exercises only for a plain Python Agent study request.

    Leave custom subjects, other projects, level and scheduling constraints to the model.
    """
    span, daily = WEEK_SPAN.search(task), DAILY_MINUTES.search(task)
    if (
        not span
        or not daily
        or not re.search(r"Python\s*(?:Agent|智能体)\s*(?:开发|编写|编程|构建)", task, re.I)
    ):
        return ""
    weeks, minutes = number(span[1]), int(daily[1])
    if not 2 <= weeks <= 12 or not 15 <= minutes <= 180:
        return ""
    remaining = re.sub(
        r"Python|Agent|智能体|开发|编写|编程|构建|学习|入门|实践|实战|练习|任务|项目|计划|规划|安排|课程|设计|时间|具体|每天|每日|只[有用]|最多|可用|分钟|先用|使用|调用|工具|步骤|阶段|列出|列|制定|逐周|每周|分周|按周|验收|方法|方式|办法|标准|说明|写|给我|我想|希望|需要|帮我|请|用|再|和|与|的|一份|周|[一二两三四五六七八九十\d，。！？、,.\s]",
        "",
        task,
        flags=re.I,
    )
    if remaining:
        return ""
    lessons = (
        ("写出输入和输出样例", "缺失问题会提示补充"),
        ("用 Python 接入本机模型", "两条问题各返回一条回答"),
        ("对照两版提示词", "能指出同一输入的回答差异"),
        ("定义只读查询工具", "文件名错误时返回明确原因"),
        ("解析工具调用参数", "参数类型错误时停止调用"),
        ("把结果交回 Agent", "回答可定位到笔记原句"),
        ("编写任务循环", "拿到最终回答时退出"),
        ("设置轮数上限", "相同的无效请求会停下"),
        ("增加写入审批", "拒绝后文件数不变"),
        ("核对输出和证据", "旧稿不能证明新承诺"),
        ("记录并恢复进度", "重启后同一文件只写一次"),
        ("运行回归测试", "能列出失败项和复现步骤"),
    )
    lines = [
        "以 Python 笔记助手为练习项目，逐周完善同一个 Agent。",
        "",
        "| 阶段 | 每天用时 | 具体练习 | 验收方法 |",
        "| --- | --- | --- | --- |",
    ]
    for i in range(weeks):
        segment = lessons[i * len(lessons) // weeks : (i + 1) * len(lessons) // weeks]
        practice, checks = ("，".join(column) for column in zip(*segment))
        lines.append(f"| 第 {i + 1} 周 | {minutes} 分钟 | {practice} | {checks} |")
    return "\n".join(lines)


def day_limit_table(task, answer):
    """Use the requested daily cap in simple weekly plans, removing unrequested projected totals."""
    m = DAILY_MINUTES.search(task)
    if (
        not m
        or not re.search(r"按周|逐周|每周|分周", task)
        or re.search(r"总计|总共|累计|总时长|总时间|一共|合计|每周.{0,6}天", task)
    ):
        return answer
    rows = answer.splitlines()
    column = None
    for i, row in enumerate(rows):
        if not row.strip().startswith("|"):
            column = None
            continue
        cells = row.split("|")
        if column is None:
            column = next(
                (
                    j
                    for j, cell in enumerate(cells)
                    if re.fullmatch(
                        r"(?:每日|每天)?(?:时间|时长|用时|时间分配|时间安排|学习时长)(?:[（(]分钟[）)])?",
                        cell.strip(" *"),
                    )
                ),
                None,
            )
        elif (
            len(cells) > column
            and re.search(r"共|合计|总计|累计", cells[column])
            and re.search(r"(?:\d+|[一二三四五六七八九十])\s*周|[Ww]eek", row)
        ):
            cells[column] = f" 每天 {m[1]} 分钟 "
            rows[i] = "|".join(cells)
    return "\n".join(rows)


def weekly_check(task, answer):
    span = WEEK_SPAN.search(task)
    if (
        not span
        or not re.search("逐周|每周|按周|分周", task)
        or not re.search("计划|学习|安排|练习|训练", task)
    ):
        return []
    count = number(span[1])
    if not 2 <= count <= 12:
        return []
    mistakes = []
    daily = DAILY_MINUTES.search(task)
    if daily:
        given = int(daily[1])
        column = None
        for line in answer.splitlines():
            if not line.strip().startswith("|"):
                column = None
                continue
            cells = [item.strip(" *") for item in line.strip().strip("|").split("|")]
            if column is None:
                column = next(
                    (i for i, c in enumerate(cells) if re.search(r"每天|每日|分钟[/／]天", c)), None
                )
            elif column < len(cells):
                value = re.fullmatch(
                    r"(?:(?:每天|每日)\s*)?(\d{1,4})\s*(?:分钟|分|min)?", cells[column], re.I
                )
                if value and int(value[1]) > given:
                    mistakes.append(f"表格每天用时不得超过 {given} 分钟")
                    break
        for a, b in re.findall(
            r"(?:每日|每天|一天)(?:投入|学习|练习|安排|共|约|用)?\s*(\d{1,5})\s*分钟|(\d{1,5})\s*分钟\s*[/／]\s*[日天]",
            answer,
        ):
            if int(a or b) > given:
                mistakes.append(f"每天不得超过 {given} 分钟")
                break
    if any(
        int(a or b) > count * 7
        for a, b in re.findall(r"第\s*(\d{1,3})\s*天|\b[Dd]ay\s*(\d{1,3})\b", answer)
    ):
        mistakes.append(f"总共 {count} 周，请检查日程天数")
    for start, end in re.findall(
        r"(?:\b[Dd]ay\s*|第\s*)(\d{1,3})\s*(?:-|到|至|–|~|～)\s*(\d{1,3})(?:\s*天|\b)", answer
    ):
        if int(start) > count * 7 or int(end) > count * 7:
            mistakes.append(f"总共 {count} 周，日程不应超过 {count * 7} 天")
            break
    weeks = {
        number(a or b)
        for a, b in re.findall(
            r"第?\s*([一二两三四五六七八九十\d]{1,2})\s*周|[Ww]eek\s*(\d{1,2})", answer
        )
    }
    for a in re.findall(r"(?m)^\s*\|\s*[* ]*(\d{1,2})[* ]*\|", answer):
        weeks.add(int(a))
    if not set(range(1, count + 1)) <= weeks:
        mistakes.append(f"请按第 1 周到第 {count} 周逐项列出具体安排")
    if any(
        number(v) > count
        for v in re.findall(r"第\s*([一二两三四五六七八九十\d]{1,2})\s*周", answer)
    ):
        mistakes.append(f"请勿安排第 {count} 周之后的任务")
    if "验收" in task and not re.search("验收|检验|通过标准|达成标准|检查|测试|自测", answer):
        mistakes.append("缺少验收办法")
    if re.search(r"agent\s*(?:开发|编写|编程|构建)|智能体(?:开发|编写|构建)", task, re.I) and not (
        re.search(r"agent|智能体", answer, re.I)
        and re.search(
            r"工具调用|功能调用|调用工具|动作循环|任务循环|执行循环|行动循环|观测|观察结果|函数调用|tool.?call|function.?call|模型调用|模型接口|语言模型|调用模型|提示词|大模型|LLM",
            answer,
            re.I,
        )
    ):
        mistakes.append("学习目标是开发 Agent，请安排模型、工具调用和任务循环的实际练习")
    return [
        check(
            "schedule",
            "逐周安排",
            not mistakes,
            "。".join(mistakes) if mistakes else f"已覆盖 {count} 周",
        )
    ]


DATED_TASK = re.compile(
    r"由?(?P<who>[\u4e00-\u9ffeA-Za-z]{1,10}?)(?:负责|将在|须在|在|需在|于|应在)?"
    r"(?P<when>(?:本|下|这)?(?:周|星期|礼拜)[一二三四五六日天]|今天|明天|后天|\d{1,2}月\d{1,2}[号日])"
    r"(?P<by>之前|以前|前|当天|上午|下午|晚上)?"
    r"(?P<what>(?:交|发|提|复|查|核|完|审|准|校|改|修|签|联系|回|报|跟进|收|验|汇|出|确认|整|上线|安排|开会|设计|制作|开展|测试).{0,45})"
)
PENDING = re.compile(
    r"待确认|还需|待定|是否|未定|有待|尚未|未确定|未必|[?？]|暂定|再议|预计|可能|计划在"
)


def minute_lines(raw):
    return [v.strip() for v in re.split(r"[，,。；;\n]", raw) if v.strip()]


def dated_item(sentence):
    m = DATED_TASK.fullmatch(sentence)
    if (
        not m
        or PENDING.search(sentence)
        or re.search(
            r"上周|上星期|已|计划|截至|还没|不能|需要|请|不|明天|昨天|没有|务必|要求|务须|[和与、]",
            m["who"],
        )
        or re.search(r"通过了|确定了|完成了|提交了|确认了|已经|尚未|由.{1,5}负责", m["what"])
    ):
        return None
    return m["who"], m["when"] + (m["by"] or ""), m["what"]


def minute_table(request, raw):
    """Preserve the stated actors and deadlines when every short sentence is unambiguous."""
    if (
        not all(k in request for k in ("确认", "待办", "责任人", "期限"))
        or re.search(
            r"总结|分析|原因|背景|风险|评价|建议|概括|发言|按时间|逐字|翻译|扩写|排序|优先级|参与|地点|其他|另外|段落|不要表格|无需表格",
            request,
        )
        or re.search(r"[|<>\x60*#\[\]]", raw)
    ):
        return ""
    lines = minute_lines(raw)
    if not 2 <= len(lines) <= 20:
        return ""
    agreed, work = [], []
    for line in lines:
        if action := dated_item(line):
            person, deadline, goal = action
            work.append((goal, person, deadline))
        elif (
            re.fullmatch(
                r".{0,32}(?:确认了|通过了|决定了|已确认|已通过|已确定|敲定了|已完成).{1,40}", line
            )
            and not PENDING.search(line)
            and not re.search("不|还没|未|可能|预计", line)
        ):
            agreed.append(line)
        elif m := re.fullmatch(
            r"(.{2,20}?)(?:还需要|还需|需要|需|有待|待)(?:由)?(.{1,12}?)(?:进一步)?确认", line
        ):
            if not re.search("团队|小组|经理|部门|同事|主管|总监|老师|[部工组方总]$|^小.", m[2]):
                return ""
            work.append(("确认" + m[1], m[2], "待确认"))
        else:
            return ""
    if not agreed or not work:
        return ""
    return (
        "# 会议纪要\n\n## 已确认事项\n\n"
        + "\n".join("- " + item + "。" for item in agreed)
        + "\n\n## 待办事项\n\n| 待办 | 责任人 | 期限 |\n| --- | --- | --- |\n"
        + "\n".join("| " + " | ".join(row) + " |" for row in work)
    )


def check_minutes(raw, body):
    lines = [re.sub(r"[\s*_]", "", s) for s in re.split(r"[。\n；;]", body)]
    issues = []
    for sentence in minute_lines(raw):
        if not (item := dated_item(sentence)):
            continue
        owner, deadline, action = item

        def matches(line):
            if owner not in line or deadline not in line or PENDING.search(line):
                return False
            if re.search(r"已(?:经|于)?(?:完成|提交|处理|交付|复核)|取消|不再|无法", line):
                return False
            key = re.sub(r"^(?:负责|按时|完成|进行|提交|安排|开展|交付)", "", action)
            return (
                not key
                or key in line
                or (key.startswith("交") and re.search(r"提?交.*" + re.escape(key[1:]), line))
            )

        if not any(matches(v) for v in lines):
            issues.append(f"请将「{sentence}」列为已安排的待办，同一行保留负责人、事项和期限")
    return issues[:4]


@dataclass(frozen=True)
class Contract:
    limit: int | None
    fields: tuple
    message: bool
    recipient: str
    direction: str
    avoid_time: bool
    verify_sample: bool
    sample_specs: bool
    installation: bool
    thanks: bool
    polite: bool

    @classmethod
    def parse(cls, task):
        instruction = re.sub(
            r"[^\s。，；：“”「」\x60]{1,125}\.(?:txt|md|csv|json|py|markdown)\b",
            " ",
            task,
            flags=re.I,
        )
        message = bool(
            re.search(r"微信|短信|可(?:以)?直接发(?:出|送|给)|跟进消息|私信", instruction)
            and re.search(r"写|起草|拟|发给|生成|草拟|改成|润色|给.+微信|一条|回复", task)
            and not re.search(
                r"(?:分析|总结|提取|研究|统计|翻译).{0,10}(?:微信|短信)(?:记录|聊天|内容)", task
            )
        )
        recipient = ""
        if message:
            m = re.search(
                r"(?:发给|给|致|收件人[为是：:]?\s*)\s*([\u4e00-\u9fa5]{1,3}?(?:经理|主任|总监|老师|工|总|先生|女士))(?=[，。、\s写发的一：:或]|$)",
                task,
            )
            if m:
                recipient = m[1]
        sample = message and bool(re.search(r"样件|样品|寄样|送样|小样|试样", task))
        direction = ""
        if sample and re.search(r"寄|寄样|送样|送去|邮寄|寄送", task):
            direction = (
                "in"
                if re.search(
                    r"(?:对方|贵方|他们|供应商|展商|贵司)(?:能否|可否|是否可以|是否方便|方便|把样品|把样件)?(?:给我|向我|[寄送发](?!样给对方))"
                    r"|(?:给我们|给我方|请对方|请贵司|对方能否|对方是否可以).{0,4}(?:寄|送)|(?:寄|送).{0,6}给我(?:方|们)?",
                    task,
                )
                else "out"
            )
        specs = sample and bool(
            re.search(
                r"(?:样件|样品|寄样|送样)(?:的|有何|有什么|有什么具体|有哪些|有无|有)?(?:要求|条件|规格|注意事项)",
                task,
            )
        )
        sample = sample and bool(re.search(r"测试|检测|试用|检验|验证|测评|试验|试测|评估", task))
        return cls(
            length_limit(task),
            required_fields(task),
            message,
            recipient,
            direction,
            bool(
                re.search(
                    r"(?:不要|不|避免|不得|不能|勿|别|不可).{0,8}(?:承诺|保证|提及|写|提).{0,8}(?:时间|日程|时限|日期|周期|工期|期限|交期|天内)",
                    task,
                )
            ),
            sample,
            specs,
            bool(
                re.search(r"安装(?:的|所需的?)?(?:条件|要求|空间|环境)", task)
                and not re.search(
                    r"(?:别|不用|不要|不能|无需|不必|不提).{0,5}安装|(?:我们|我方|我司)(?:能否|是否|能不能|能|可以|会|将)?(?:提供|满足).{0,6}安装",
                    task,
                )
            ),
            bool(re.search(r"(?:感谢|致谢|道谢|表示谢意|谢谢)", task)),
            bool(re.search(r"礼貌|客气|正式|尊敬|尊称", task)),
        )

    def summary(self):
        parts = []
        if self.limit is not None:
            parts.append(f"正文不超过 {self.limit} 字")
        if self.fields:
            parts.append("必填字段 " + "、".join(self.fields))
        if self.message:
            parts.append(f"写给{self.recipient or '收件人'}的消息正文")
            if self.direction:
                parts.append("我方寄样给对方" if self.direction == "out" else "请对方寄样给我方")
            if self.verify_sample:
                parts.append("询问样件验证")
            if self.sample_specs:
                parts.append("询问样件要求")
            if self.installation:
                parts.append("询问安装条件")
            if self.thanks:
                parts.append("向对方致谢")
            if self.polite:
                parts.append("使用礼貌称呼")
        if self.avoid_time:
            parts.append("不承诺时间")
        return parts

    def message_checks(self, body):
        clean = body.strip()
        notes = re.search(
            r"(?m)^\s*(?:[#>*•-]|[0-9][、.]|(?:主题|标题|正文|[微短]信(?:消息|草稿|内容)?|备注|提示|说明|建议|结论|分析|附注|收件人|发件人|背景|PS|小贴士)\s*[:：])"
            r"|(?:以下是|以下为|可以这样|这是.{0,10}(?:消息|草稿)|写作|内部提醒|仅供参考|不超过\d+字|字数|已保存|请确认是否|如果需要|如需调整|希望这[条段]|根据.{0,8}笔记|原文|参考资料|\.md\b|草稿|请勿|请注意[:：]|不要(?:写|提|向|承诺)|不(?:要|宜|得|做|作|再|可|能)?(?:承诺|保证)|看对方|询问对方| (?:标题|微信)[:：])"
            r"|(?:\[[^\]]{1,30}\]|\{.{1,20}\}|【(?:姓名|客户|公司|称呼|收件人).*?】|待填|××|[xX]{2,})",
            clean,
        )
        direct = re.search(
            r"您|你好|大家好|各位|咱|咱们|贵[司方公司]|你们|我们|我方|麻烦|请问|能否|可以吗|方便|谢谢|好[！!,，]|[？?]|Hi\b|Hello",
            clean,
            re.I,
        )
        notes = notes or re.search(
            r"(?:会后|后续|回头|届时|跟进时)(?:可|需|应|要|再|建议|不妨).{0,4}(?:问|了解|核实|确认|提醒|联系|沟通)|"
            r"待(?:确认|核实|定|跟进|补充|验证|协商)|暂[不无]|看(?:客户|对方|他方)|(?:展位演示|待办事项|行动建议|写作要求|沟通要点)[：:]|"
            r"以上(?:信息|内容|仅供)|不作任何|请根据|以对方|建议.{0,3}(?:询问|联系)|不涉及.{0,3}承诺|只写.{0,3}正文|根据实际情况调整|为了帮您|请提供(?:以下|原文|客户)|请补充(?:称呼|信息)|帮您改写",
            clean,
        )
        if self.recipient:
            direct = direct or self.recipient in clean
        items = [
            check(
                "voice",
                "可发送的正文",
                not notes and direct,
                "无标题、分析或内部提醒"
                if not notes and direct
                else "直接对收件人说话，删去标题、分析、占位符和内部提醒。",
                True,
            )
        ]
        if self.recipient:
            ok = self.recipient in clean
            items.append(
                check(
                    "recipient",
                    "指定称呼",
                    ok,
                    f"使用了「{self.recipient}」"
                    if ok
                    else f"正文须使用称呼「{self.recipient}」。",
                    True,
                )
            )
        if self.polite:
            ok = re.search("您|贵|请问|劳烦|烦请|谢谢|麻烦", clean)
            items.append(
                check(
                    "tone", "礼貌用语", ok, "含礼貌用语" if ok else "使用礼貌称呼或请求语。", True
                )
            )
        if self.verify_sample:
            mentions = re.search("样件|样品|样本|寄样|送样|小样|零件|试样|样料", clean)
            request = re.search(
                "请问|可否|能否|是否|方便|可以|麻烦|如何|安排|[?？吗]|请贵|请您|烦请|劳烦|劳驾",
                clean,
            )
            test = re.search("验|测试|检测|试用|试测|试样|试一|测一|试一下|评估|试试", clean)
            ok = mentions and request and test
            items.append(
                check(
                    "sample",
                    "样件验证",
                    ok,
                    "已询问样件验证" if ok else "请明确询问能否用样件做验证或测试。",
                    True,
                )
            )
        if self.direction:
            incoming = re.search(
                r"(?:寄|送)[^，。！？,!?]{0,9}给我|寄到我|寄来|寄回|发给我|给我们寄|为我们寄"
                r"|(?:您|贵司|贵方|你们)(?!好)[^，。！？,!?我收接]{0,15}(?:寄|寄送|发送)(?:给|出|一|几|些|样|少|过来|来)"
                r"|(?:请(?!问|教|示|您确认)|麻烦|烦请|您能否|您是否方便|可否请|能否请)(?:贵司|您)?[^，。！？,!?我收接]{0,5}(?:寄|送|提供)[^，。！？,!?]{0,5}样"
                r"|(?:何时|什么时候|哪天)(?:能否|能|可以|方便)?(?:安排)?(?:发货|寄出|发出|寄样)(?!给您)",
                clean,
            )
            outgoing = re.search(
                r"(?:我们|我司|我方|我这边|我想|我能|我可以|咱们|由我|我拟|我准备|让我们)"
                r"(?![^，。！？,!?]{0,9}(?:请您|您|贵方|贵司|收到|接收))[^，。！？,!?]{0,12}(?:寄|送|邮|快递|发样)"
                r"|(?:寄|送)[^，。！？,!?]{0,12}(?:给您|给贵|贵司|给你们|到您|到贵|请您)|向(?:您|贵).{0,4}寄",
                clean,
            )
            ok = (
                (outgoing and not incoming)
                if self.direction == "out"
                else (incoming and not outgoing)
            )
            label = "我方寄样给对方" if self.direction == "out" else "请对方寄样给我方"
            items.append(
                check(
                    "direction",
                    "寄样方向",
                    ok,
                    label if ok else "请明确写出寄样方向，" + label + "。",
                    True,
                )
            )
        if self.sample_specs:
            ok = re.search(
                r"(?:样品|样件|寄样|送样|规格|数量|尺寸).{0,14}(?:要求|注意|规格|限制|条件|准备|多少|几件)|(?:要求|需要|准备).{0,10}(?:样件|样品|规格|数量|尺寸)",
                clean,
            )
            items.append(
                check(
                    "sample_specs",
                    "样件要求",
                    ok,
                    "已询问样件要求" if ok else "请询问对方对样件的要求。",
                    True,
                )
            )
        if self.installation:
            request = re.search(
                r"(?:请问|请教|请您|请贵|可否|方便|能否|希望|想|咨询|麻烦|了解|问一下|请提供|烦请|劳烦)[^。!！?？\n]{0,28}安装"
                r"|安装[^。!！?？\n]{0,24}(?:什么|如何|需要|要求|哪些|有何|多少|[?？]|多大|能否|方便|告知|请教)",
                clean,
            )
            reversed_ask = re.search(
                r"(?:我方|我们|我司|我这边|我能)(?:能否|是否可以|可以|能不能|是否能|方便|能|会|是否|可)?(?:向您|给您|为您|向贵司|给贵司)?(?:提供|满足|说明|告知|介绍)[^，。！？\n]{0,10}安装"
                r"|(?:您|贵[司方])(?:能否|是否|方便)?(?:满足|符合)[^，。！？\n]{0,8}安装条件",
                clean,
            )
            ok = (
                request
                and not reversed_ask
                and re.search(
                    r"安装.{0,16}(?:条件|空间|需求|要求|注意|环境|多大|如何|[?？])", clean
                )
            )
            items.append(
                check(
                    "installation",
                    "安装条件",
                    ok,
                    "已向对方询问安装条件"
                    if ok
                    else "请向对方询问设备需要什么安装条件，不要询问我方能否提供。",
                    True,
                )
            )
        if self.thanks:
            thanks = re.search("谢谢|感谢|多谢|辛苦", clean)
            items.append(
                check("thanks", "致谢", thanks, "含致谢语" if thanks else "请向收件人致谢。", True)
            )
        return items

    def evaluate(self, body, name=None, evidence=None):
        items = []
        if name:
            fmt = verify_file(name, body)
            items.append(
                check(
                    "format",
                    "文件格式",
                    fmt["ok"],
                    fmt.get("error") or fmt.get("check") or "请检查文件格式。",
                )
            )
            ext = name.rsplit(".", 1)[-1].lower()
            if self.fields and fmt["ok"] and ext in ("json", "jsonl", "csv", "tsv"):
                problem = ""
                if ext in ("json", "jsonl"):
                    chunks = [body] if ext == "json" else body.splitlines()
                    rows = []
                    for chunk in chunks:
                        data = strict_json(chunk)
                        rows.extend(data if isinstance(data, list) else [data])
                    if not rows:
                        problem = "至少需要一条包含必填字段的记录。"
                    for i, row in enumerate(rows, 1):
                        missing = [
                            k
                            for k in self.fields
                            if not isinstance(row, dict)
                            or k not in row
                            or row[k] is None
                            or (isinstance(row[k], str) and not row[k].strip())
                        ]
                        if missing:
                            problem = f"记录 {i} 缺少必填值 " + "、".join(missing) + "。"
                            break
                else:
                    reader = csv.DictReader(
                        io.StringIO(body), delimiter="," if ext == "csv" else "\t"
                    )
                    fields = reader.fieldnames or []
                    if not all(k in fields for k in self.fields):
                        problem = (
                            "表头缺少 "
                            + "、".join(k for k in self.fields if k not in fields)
                            + "。"
                        )
                    elif [k for k in fields if k in self.fields] != list(self.fields):
                        problem = "请按要求的顺序排列列名。"
                    else:
                        for i, row in enumerate(reader, 2):
                            if any(not (row.get(k) or "").strip() for k in self.fields):
                                problem = f"第 {i} 行有必填值为空。"
                                break
                items.append(
                    check(
                        "fields",
                        "必填字段",
                        not problem,
                        problem or "已核对 " + "、".join(self.fields),
                    )
                )
        if self.limit is not None:
            n = len(body.strip())
            items.append(
                check(
                    "length",
                    "字数",
                    n <= self.limit,
                    f"{n} / {self.limit} 字" + ("，请缩短正文。" if n > self.limit else ""),
                    True,
                )
            )
        if self.message:
            items += self.message_checks(body)
        if self.avoid_time:
            time_claim = re.search(
                r"(?:保证|承诺|确保|一定|将于|最迟|必定|定于|约定|预计|按时).{0,12}(?:[\d一二两三四五六七八九十几]+[天周日月号]|试用|时间|期限|如期|按期|完成|交付)|(?:明天|下周|本周|周[一二三四五六日]|[0-9一二两三四五六七八九十]+[天周日月号]).{0,8}(?:完成|试用|发出|寄出|寄给|交付|验证)",
                body,
            )
            items.append(
                check(
                    "time",
                    "时间承诺",
                    not time_claim,
                    "未发现具体时间承诺"
                    if not time_claim
                    else "用户要求不承诺时间，请删除相关表述。",
                )
            )
        if evidence:
            items += evidence.validate(body, is_file=bool(name) or self.message)
        return verdict(items)
