"""Bounded, inspectable delivery stages shared by tool-driven execution and focused drafting."""

from __future__ import annotations

import re
from pathlib import Path

from actions import verify_file
from evaluator import Contract, check, check_minutes, verdict, weekly_check
from evidence import Evidence, origin_files, policy
from file_checks import code_checks, simple_cli_usage, summary_column, table_checks
from prompts import clip
from storage import Problem, compact, content_hash

TEXT = ("md", "txt", "markdown")
PARTY = r"(?:我们|我方|我司|我这边|您方|您|你们|对方|贵方|贵司|贵公司)"
SHIPPING_NOTE = re.compile(
    r"(?<=[。！？?!\n])\s*(?:样品|样件)?(?:由)?"
    + PARTY
    + r"(?:负责)?(?:寄出|寄送|发出|发货|寄样|寄件|邮寄)(?:样品|样件)?[，,、]\s*(?:由)?"
    + PARTY
    + r"(?:负责)?(?:收货|收件|签收|接收|收样|收取)(?:样品|样件)?"
    + r"(?:[，,]\s*(?=谢谢|感谢|多谢|辛苦)|[。！!]|$)"
)
AFTER_RECEIPT = re.compile(
    r"(?:待|等)?(?:我们|我方|我司|我这边|我|这边|咱们)?(?:在|一旦|等到|待)?"
    r"(?:样品|样件|快递|包裹|货物)?(?:收(?:到|货|件|样)|签收|接收|到货|送达|寄到)"
    r"(?:了|您寄来[的]?|贵司[的]?)?(?:样品|样件|快递|包裹|货物)?(?:之|以)?后"
    r"[，, ]?(?:(?:我方|我们|我司|我这边|我|这边|咱们|收件方|专人)[^。！？?!\n]{0,34}"
    r"|(?:会|将|就|再|马上|立即|尽快|及时|第一时间|加急|安排|联系|给您|向您|反馈|回复|开始|做|进行|测试|验证|检测|出具)[^。！？?!\n]{0,31})"
)

MEETING = re.compile(
    r"当面(?:沟通|交流|讨论|洽谈|聊|谈)|面谈|面聊|见个?面|拜访|登门|到访|约谈|碰面|线下(?:聊|沟通|见)"
    r"|(?:约|安排|组织|开|参加)(?:个|一[场次个])?(?:线上|电话|视频)?会议"
)


def feedback(result):
    return " ".join(result["issues"])[:800]


class Delivery:
    def __init__(self, store, task, cfg, attached, prior, targets, old):
        self.store = store
        self.task = task
        self.contract = Contract.parse(task)
        self.targets = targets
        self.proposals = {}
        self.receipts = []
        self.exception = False
        self.failed_check = ""
        self.auto_fixes = 0
        self.proposal_checks = []
        self.pasted = ""
        self.text_kind = ""
        self.output_format = ""
        fmt = re.search(
            r"(?:只|请|直接)?(?:生成|输出|返回|给出|写成|转成|转为|转换为|格式为|以|用)\s*(?:一份|一个|合法|有效|纯|标准|严格|可解析的|\s){0,6}(jsonl?|csv|tsv)(?![a-z0-9_])",
            task,
            re.I,
        )
        if fmt and not re.search(
            "为什么|如何|怎么|示例代码|讲解|脚本|函数|代码示例|不要输出", task
        ):
            self.output_format = fmt[1].lower()
        self.prior = prior
        restricted = cfg["only_attached"] or cfg["mode"] == "chat"
        docs = attached if restricted or cfg.get("pasted_text") else store.documents()
        mentioned = [d for d in docs if d["kind"] == "artifact" and d["name"] in task]
        scoped, audit = policy(task, cfg, attached + mentioned, self.contract)
        if old:
            scoped = scoped or old.get("context", {}).get("originals_only", False)
        allowed = origin_files(docs, attached, task)
        if old and old.get("source_ids") is not None and scoped:
            allowed = [d for d in allowed if d["id"] in old["source_ids"]]
        self.evidence = Evidence(store, allowed, task, scoped=scoped, audit=audit)
        self.report_file = bool(
            audit
            and len(targets) == 1
            and targets[0].casefold().rsplit(".", 1)[-1] in (*TEXT, "csv", "tsv", "json", "jsonl")
            and not re.search(
                "润色|修改|替换|更新|修复|编辑|然后|另写|再写|并写|并起草|并生成.{1,6}(?:计划|合同)|保存后|统计|计算|分别写|记住|汇率|草拟|写一封",
                task,
            )
        )
        self.scoped = scoped
        ids = {d["id"] for d in allowed}
        self.attachments = [d for d in attached if not scoped or d["id"] in ids]
        self.scope = (
            list(ids)
            if scoped
            else [d["id"] for d in attached]
            if restricted or cfg.get("pasted_text")
            else None
        )
        self.excluded = len(docs) - len(allowed) if scoped else 0
        cfg["grounding"] = scoped
        cfg["isolate_history"] = bool(cfg["only_attached"] or cfg.get("pasted_text"))
        self.identified = self._identify()
        self.evidence.audience = self.identified
        if (
            self.contract.message
            and not self.identified
            and not attached
            and scoped
            and not re.search("附件|笔记|资料|根据原件|交易会|展会|展商|查阅|原始记录|读文件", task)
        ):
            self.scope = []
            self.excluded = len(docs)
            self.evidence = Evidence(store, [], task, scoped=True)
        if old:
            self.evidence.confirmed = list(old.get("confirmations", []))
        else:
            for m in re.finditer(
                r"(?:^|[。！？；\n])\s*(?:我已确认|我确认|我方确认|本人确认|已同我方核实|用户确认)\s*[:：]?([^。！？；\n]{1,240})(?=[。；\n]|$)",
                task,
            ):
                self.evidence.confirmed.append(
                    {"question": "本次任务中明确确认", "answer": m[1].strip(), "source": "task"}
                )
        self.focused = (
            self.contract.message
            and len(targets) <= 1
            and (not targets or targets[0].rsplit(".", 1)[-1].casefold() in TEXT)
            and not re.search(
                r"修改|替换|对比.{0,14}(?:再|然后)|分别写|多条|[两二三四五\d]条|改写|总结|整理|代码|程序|保存到已有",
                task,
            )
            and not (
                not targets
                and cfg["mode"] in ("agent", "plan")
                and re.search("另存|保存|写入|创建", task)
            )
        )

    def _identify(self):
        """Keep only a recipient label from prior recommendations, never their factual prose."""
        docs = self.evidence.docs
        names = [Path(d["name"]).stem for d in docs if len(Path(d["name"]).stem) > 1]
        direct = [n for n in names if n in self.task]
        if len(direct) == 1:
            return direct[0]
        if not re.search(
            r"推荐|上面|那家|该公司|上轮|这家|合适的|刚才|上次|上一个|对方", self.task
        ):
            return ""
        for r in reversed(self.prior):
            if r["state"] != "done" or not self.contract.message:
                continue
            answer = r["answer"].replace("*", "").replace("\x60", "")
            candidates = [
                n
                for n in names
                if re.search(
                    r"(?<!不)(?:推荐|优先|首选|先联系|更适合|建议联系|首推).{0,12}?"
                    + re.escape(n)
                    + r"|"
                    + re.escape(n)
                    + r".{0,10}?(?:推荐优先|更适合|优先联系|为首选)",
                    answer,
                )
            ]
            if len(candidates) == 1:
                return candidates[0]
            found = [n for n in names if n in answer]
            if len(found) == 1:
                return found[0]
        return ""

    def requirements(self):
        return (
            (["保存 " + name for name in self.targets])
            + self.contract.summary()
            + (["输出 " + self.output_format.upper()] if self.output_format else [])
            + (["以本轮允许的原件核对"] if self.scoped else [])
        )

    def context(self):
        return {
            "originals_only": self.scoped,
            "excluded": self.excluded,
            "originals": len(self.evidence.docs),
            "recipient_hint": self.identified,
        }

    def _draft_sources(self):
        rows = self.evidence.sources(12)
        if self.identified:
            selected = [
                r for r in rows if self.identified in r["name"] and not r["quote"].startswith("#")
            ]
            rows = selected
        return [r for r in rows if not re.match(r"^(?:主题|电话|联系人)[：:]", r["quote"].strip())][
            :4
        ]

    def write_prompt(self, job, issues=""):
        rows = self._draft_sources()
        if self.identified and not rows:
            doc = next(
                (d for d in self.evidence.docs if Path(d["name"]).stem == self.identified), None
            )
            if doc:
                from evidence import _chunk

                rows = [
                    _chunk(doc, i, v)
                    for i, v in enumerate(self.evidence._lines(doc), 1)
                    if v.strip()
                ][:4]
                self.evidence.cited = rows
        if rows and not self.evidence.live(rows):
            raise Problem("原件已移除，请重新选择本轮要核对的资料。")
        name = self.contract.recipient
        requirement = "。".join(self.contract.summary())
        user = re.sub(
            r"(?:请|并)?(?:另存为|保存为|保存到|写入|新建|创建)\s*[^，。\n]*?\.(?:md|txt|markdown)[。 ]?",
            "",
            self.task,
            flags=re.I,
        )
        parts = [
            "用户请求\n" + clip(user, 2200),
            "写作要求\n" + requirement,
        ]
        if self.identified:
            parts.append(f"这条消息发给{self.identified}，不能把收件方写成自己的身份。")
        if name:
            parts.append("直接用这个称呼问候\n" + name)
        if (
            rows
            and not issues
            and (
                not self.contract.verify_sample
                or re.search(
                    r"背景|提[及到]|演示|具体产品|说明.{0,6}用途|产品名称|结合|感谢|根据|点明|回顾|说明.{0,3}需求",
                    self.task,
                )
            )
        ):
            excerpts = []
            for row in rows:
                line = row["quote"].strip()
                if re.search(
                    r"^#|^(?:会后|备注|待办|建议|提醒|注意|跟进|下次|后续|可问|内部|联系人|主题|下一步)|待(?:确认|定|核实)|另行评估|不确定|预计|未承诺|不保证",
                    line,
                ):
                    continue
                demo = re.match(r"^(?:展位演示|演示内容|现场演示)[：:]\s*(.+)", line)
                if self.contract.verify_sample:
                    if not demo:
                        continue
                    subject = re.search(
                        r"(?:检查|检测|测量|识别|测试)([^。，；：！？]{2,20})", demo[1]
                    )
                    if subject:
                        topic = subject[1].replace("的", "")
                        excerpts.append(
                            "对方的演示项目为“"
                            + topic
                            + "检测”。需要时只放在问候里，不要把背景塞进问句。"
                        )
                    continue
                excerpts.append(
                    re.sub(r"^(?:展位演示|演示内容|已确认|现场演示)[：:]\s*", "", line)[:130]
                )
            if excerpts:
                parts.append("可提及的背景，只需选一个相关细节\n" + "\n".join(excerpts[:2]))
        if job.instructions:
            parts.append("写作偏好\n" + clip(job.instructions, 900))
        if self.evidence.confirmed:
            parts.append("本轮用户补充\n" + compact(self.evidence.confirmed)[-900:])
        if issues:
            parts.append("上一稿的问题（仅作修改依据，不写进微信）\n" + clip(issues, 400))
            parts.append("本次只用一句简短问候和必要问句，完全省略额外背景。禁止复述要求或写回顾。")
        if self.contract.direction == "out" and self.contract.verify_sample:
            if not MEETING.search(self.task):
                parts.append("只询问用户指定的事项，不要另外邀约或建议见面。")
            parts.append(
                "寄件人是我们。可以写“我们想寄几件样品给您验证，方便吗？”加上用户点名要问的事项。"
            )
        elif self.contract.direction == "out":
            parts.append("由我方寄样品，对方收样品。")
        if self.contract.direction == "in":
            parts.append(
                "问候之后直接礼貌询问“您方便寄几件样品给我们做测试吗？”"
                "仅在用户点名要求时补充其他事项，问句之后不再解释流程。"
                if self.contract.verify_sample
                else "请收信人把样品寄给我们，直接用礼貌问句表达。"
            )
        if self.contract.installation:
            parts.append("请设备供应商说明要求。单独问一句“设备安装需要哪些条件？”即可。")
        if not self.contract.recipient:
            parts.append("直接用“您好！”开头，不要再把公司名当称呼。")
        parts.append("不添加个人评价、时间、合作承诺或催促。不用引号包裹正文。")
        return "\n\n".join(parts)

    def _remove_shipping_note(self, body):
        """Do not treat a requested clarification of responsibilities as editorial copy."""
        if (
            self.pasted
            or not self.contract.direction
            or re.search(
                r"(?:说明|注明|强调|写清|写明|明确).{0,12}(?:收发|谁寄|寄件|收件|收货|签收|寄出|方向|双方)|寄出.{0,7}收货",
                self.task,
            )
        ):
            return body

        def exclude(m):
            return m[0] if m[0].strip(" ，,。！!") in self.task else ""

        short = SHIPPING_NOTE.sub(exclude, body).strip()
        if short != body.strip() and self.contract.evaluate(short)["ok"]:
            return short
        return body

    def polish_draft(self, draft):
        """Trim redundant courtesy phrases in generated proposals only. Never alter a human edit."""
        if not self.contract.verify_sample or not self.contract.direction or self.pasted:
            return draft
        draft = self._remove_shipping_note(draft)
        if self.contract.direction == "in":
            if not re.search(
                r"收(?:到|货|件|样)|签收|到货|答复|回复|回信|反馈|进度|承诺|安排|测试后|验证后",
                self.task,
            ):
                # Only drop a stand-alone follow-up if the request itself is still complete.
                trimmed = re.sub(
                    r"(?:[，,、；;]|(?<=[。？！?!]))\s*" + AFTER_RECEIPT.pattern + r"(?:[。！!]|$)",
                    lambda m: "。" if m[0][0] in "，,、；;" else "",
                    draft,
                )
                if trimmed != draft and self.contract.evaluate(trimmed)["ok"]:
                    draft = trimmed
            return draft
        draft = re.sub(r"(?<=[？?])\s*(?:您看)?(?:可以|方便|行)吗[？?]\s*$", "", draft)
        draft = re.sub(r"(?<=好！)想请教(?:一)?下?您[，,](?=我们想|我方想|请问)", "", draft)
        draft = re.sub(
            r"(?<=[！!。])(?:想请问|想请教|请问)(?:我方|我们)?能否寄", "我们能否寄", draft
        )
        draft = (
            re.sub(r"(?<=[！!。？?])(?:期待(?:您的?)?(?:回复|反馈|合作)|盼复)[！!。]?$", "", draft)
            if "期待" not in self.task
            else draft
        )
        draft = (
            re.sub(r"(?<=好！)刚(?:刚)?在展位", "在展位", draft) if "刚" not in self.task else draft
        )
        return draft

    def evaluate(self, body, name=None):
        virtual = name
        if self.output_format and (not name or name.rsplit(".", 1)[-1].lower() in TEXT):
            virtual = "内容." + self.output_format
            if not name and not re.search(
                r"只(?:能)?(?:输出|返回)|纯\s*(?:json|csv|tsv)|不(?:要|带|含).{0,5}(?:解释|代码块|markdown)",
                self.task,
                re.I,
            ):
                block = re.fullmatch(
                    r"\s*\x60{3}(?:jsonl?|csv|tsv)?\s*\n([\s\S]+?)\n\x60{3}\s*", body, re.I
                )
                if block:
                    body = block[1]
        result = self.contract.evaluate(body, virtual, self.evidence)
        items = result["items"]
        if not self.pasted and not self.contract.message and not virtual:
            items += weekly_check(self.task, body)
        if virtual and result["ok"]:
            ext = virtual.rsplit(".", 1)[-1].lower()
            if ext in ("csv", "tsv", "json", "jsonl"):
                items.extend(table_checks(self.task, self.contract, body, ext))
            if ext == "py":
                items.extend(code_checks(self.task, body))
        if self.pasted:
            pattern = r"(?:本|下|上|这)?(?:周|星期|礼拜)[一二三四五六日天]|(?:今天|明天|后天)|(?:[0-9]{2,4}年)?\d{1,2}月\d{1,2}[日号]|(?:早上|上午|中午|下午|晚上)?[一二三四五六七八九十两0-9]{1,3}点半?|\d{1,2}[:：]\d\d"
            dates = set(re.findall(pattern, self.pasted))
            actual = set(re.findall(pattern, body))
            errors = []
            if dates - actual:
                errors.append("请保留记录中的 " + "、".join(sorted(dates - actual)))
            if actual - dates:
                errors.append("原记录没有这些日期或时间 " + "、".join(sorted(actual - dates)))
            if re.search("待确认|还需|有待|尚未|未确定", self.pasted) and not re.search(
                "待确认|还需|有待|尚未|未确定|需.{0,10}确认", body
            ):
                errors.append("请保留原记录中待确认的事项")
            if "预计" in self.pasted and not re.search(
                "预计|计划|争取|力争|预期|估计|可能|有望", body
            ):
                errors.append("请保留“预计”等限定语，不能改为确定承诺")
            if re.search("请提供会议|无法生成|缺少会议|请补充会议", body):
                errors.append("请根据随任务提供的记录直接生成会议纪要")
            if self.text_kind == "minutes":
                errors.extend(check_minutes(self.pasted, body))
            items.append(
                check(
                    "pasted",
                    "时间与待定事项",
                    not errors,
                    "。".join(errors) if errors else "已核对明确的时间与待确认标记",
                )
            )
        if name and self.targets:
            ok = name.casefold() in {s.casefold() for s in self.targets}
            items.insert(
                0,
                check(
                    "name",
                    "交付文件名",
                    ok,
                    name if ok else "请使用指定文件名 " + "、".join(self.targets) + "。",
                ),
            )
        if (
            (name or self.contract.message)
            and re.search(
                r"【(?:交付检查|本轮必须满足|执行进度快照|本机按关键词定位的原文|本机独立核算结果|工具与执行规则|当前权限|最新要求)】|请立即调用 write_file|需要实际调用文件工具提交|body 只填用户要求|原回答未通过核对|只输出连续原文|请缩短后重新调用写入工具|请删除未经证实|请重新写一条|请缩短正文|用户要求不承诺|直接对收件人说话|缺少同一原件|保持我方是寄件人",
                body,
            )
            and body.strip() not in self.task
        ):
            items.append(
                check(
                    "leak",
                    "正文内容",
                    False,
                    "正文中含有运行提示或内部检查指令。请只保留用户要求的内容。",
                )
            )
        if self.scoped and self.evidence.ready:
            rows = self._draft_sources() if self.contract.message else self.evidence.sources()
            if not self.evidence.live(rows):
                items.append(check("source", "证据版本", False, "引用的原件已变化，请重新核对。"))
        if self.contract.message:
            recipients = [self.identified, self.contract.recipient]
            recipients += re.findall(
                r"(?:发给|给|致|收件人是)\s*([\u4e00-\u9fffA-Za-z0-9]{2,18}?"
                r"(?:公司|科技|视觉|精工|仪器|集团|机械|光学|电子|测控|制造|自动化))",
                self.task,
            )
            plain = body.replace("*", "")
            for recipient in filter(None, recipients):
                # The recipient can also be the grammatical sender without an explicit “我是”.
                if self.contract.direction == "out" and re.search(
                    re.escape(recipient)
                    + r"\s*(?:这边|这方|一方|方|这儿|方面|的同事|的团队|的工作人员)?"
                    r"(?:有|准备|计划|想|拟|打算|将|希望|要|手头|负责)"
                    r"[^，。！？,!?；;\n我]{0,20}(?:寄|送)[^，。！？,!?；;\n我]{0,12}"
                    r"(?:给您|给贵|给你们|到您|到贵|请您)",
                    plain,
                ):
                    items.append(check(
                        "sender", "发件人身份", False,
                        f"{recipient}是收件方。请明确由我们寄样给对方。", True
                    ))
                    break
                if re.search(
                    r"(?:我(?:们|方|司)?(?:是|来自|代表)|这边是|本人(?:是|来自)|作为)\s*"
                    + re.escape(recipient), plain
                ):
                    items.append(check(
                        "sender", "发件人身份", False,
                        f"{recipient}是收件方，请删除冒用收件方身份的自我介绍。", True
                    ))
                    break
        if self.contract.message and self.identified:
            others = [
                Path(d["name"]).stem
                for d in self.evidence.docs
                if self.identified not in d["name"]
                and len(Path(d["name"]).stem) > 2
                and Path(d["name"]).stem in body
            ]
            ok = not others
            items.append(
                check(
                    "audience",
                    "收件对象",
                    ok,
                    "拟发给 " + self.identified if ok else "出现其他资料中的对象，请核对收件人。",
                    True,
                )
            )
            if re.match(
                r"^\s*(?:您|你)好[，,！!。\s]*" + re.escape(self.identified) + r"[，,！!。]", body
            ):
                items.append(
                    check("address", "收件人称呼", False, "问候后无需再单独称呼公司名称。", True)
                )
        if self.contract.message:
            if self.contract.direction and MEETING.search(body) and (
                not MEETING.search(self.task)
                or re.search(r"(?:不要|不用|无需|避免|禁止|别|不必).{0,10}(?:" + MEETING.pattern + ")", self.task)
            ):
                items.append(check(
                    "meeting", "额外邀约", False,
                    "用户只要求沟通寄样事项。请删除未要求的会面或会议安排。", True
                ))
            if self._remove_shipping_note(body) != body:
                items.append(
                    check(
                        "shipping_note",
                        "重复的寄样说明",
                        False,
                        "寄样请求已完整，建议删掉后面重复的收发分工说明。",
                        True,
                    )
                )
            background = (
                self.task
                + "\n"
                + "\n".join(row["quote"] for row in self._draft_sources())
                + "\n"
                + compact(self.evidence.confirmed)
            )
            impression = re.search(
                r"(?:效果|技术|产品|设备|方案|演示|展示|项目|服务|表现|性能|精度|准确率|质量)(?:非常|特别|十分|很|相当|令人|让人|确实)?(?:好|棒|专业|优秀|出色|满意|惊艳|印象深刻|可靠|稳定|不错|震撼|高超|一流|完美|理想|超出预期)",
                body,
            )
            if impression and impression[0] not in background:
                items.append(
                    check(
                        "impression",
                        "评价依据",
                        False,
                        "删去用户没有给出的产品评价，直接问候和询问即可。",
                        True,
                    )
                )
            if self.contract.direction and re.search("少量|几件|几个|几份|几块|几片", self.task):
                small = re.search(
                    r"少量|几(?:件|个|份|块|片|种|套|只|个|组|款)|几小件|一些|一点|少许|小批量|[一两二三1-3][件个份块片套]",
                    body,
                )
                items.append(
                    check(
                        "amount",
                        "寄样数量",
                        small,
                        "提及少量样件" if small else "请明确是少量样件，不要写成整批寄送。",
                        True,
                    )
                )
            if self.contract.direction == "in" and not self.pasted:
                for timing in AFTER_RECEIPT.finditer(body):
                    if timing[0] not in self.task:
                        items.append(
                            check(
                                "followup",
                                "收样后安排",
                                False,
                                "没有确认收样后的处理安排。请只询问能否将样品寄给我们做测试。",
                            )
                        )
                        break
            for promise in re.finditer(
                r"(?:(?:我们|我方|我司|我这边|我|咱们)(?:一定会|会|将会|将|要|可为您|可以为您|负责)(?:为您|给您|向您|帮您|尽快|立刻|及时|马上|立即|第一时间|尽早){0,2}"
                r"(?:安排|完成|负责|跟进|回复|反馈|派|演示|提供|上门|支付|发出|寄出|寄给|验证|测试|检测|报价|给出|送达|确认|发货|承担|解决|交付)"
                r"|(?:我们|我方|我司|我这边|我|咱们)(?:这边|负责|来|已|已经)?(?:安排|委派|指派|派出|派人|垫付|支付|承担|上门|包邮)"
                r"|(?:^|[，。！？,!?；;\s])(?:收到(?:样品|样件)?后|收货后|到货后)?(?:我方|我们|我司|我)?"
                r"(?:(?:尽快|立刻|及时|马上|立即|第一时间|尽早|加急)(?:安排|签收|收货|取件|完成|验证|测试|检测|反馈|回复|给出|出具|寄出|发货|处理|跟进|做测试)"
                r"|(?:安排|委派|派出)?专人(?:对接|跟进|收货|接收|取件|上门|签收|测试|检测)))"
                r"[^，。！？,!?；;\n]{0,18}",
                body,
            ):
                action = promise[0].lstrip("，。！？,!?；; \r\n")
                if action not in self.task or re.search(
                    r"(?:无需|不必|不要|别|避免|禁止|不得|不允许|不承诺)[^，。！？,!?；;\n]{0,8}"
                    + re.escape(action),
                    self.task,
                ):
                    items.append(
                        check(
                            "additional",
                            "额外承诺",
                            False,
                            "“" + action + "”超出了要求，请删去未经确认的安排。",
                        )
                    )
                    break
            for history in re.finditer(
                r"(?:上次|已(?:经)?|之前|此前|刚才|当时|我们|我方|现场|对方)(?:已经|曾经|曾|还|也|就)?"
                r"(?:发现|出现|收到|寄出|寄给|谈妥|商定|约好|签订|沟通好|答应|同意|下单|支付|付款|成交|拿到|试用过|验证过|见过面|确认过|有过).{0,24}?(?=[，。！？,!?]|$)",
                body,
            ):
                if history[0] not in background:
                    items.append(
                        check(
                            "background",
                            "往来事实",
                            False,
                            "未找到“" + history[0] + "”的依据。请删除未经证实的经历或约定。",
                        )
                    )
                    break
        return verdict(items)

    def preflight(self, permission):
        name, body = permission["name"], permission["body"]
        result = self.evaluate(body, name)
        permission.update(limit=self.contract.limit, validation=result)
        key = name.casefold()
        if not result["ok"]:
            retries = self.proposals.get(key, 0)
            self.proposals[key] = retries + 1
            if retries < 2:
                self.auto_fixes += 1
                raise Problem("尚未写入。" + feedback(result) + " 请修正后重新提交完整成稿。")
        return result

    def reconcile(self, job):
        """Idempotent across a resume chain. The operation record is more durable than the run snapshot."""
        self.receipts = []
        root = job.data["root"]
        for op in reversed(self.store.receipts(root)):
            if op["status"] == "aborted":
                continue
            if op["status"] != "committed":
                raise Problem(
                    "上次写入与磁盘内容冲突，已保留原文件。请先核对「" + op["name"] + "」。"
                )
            doc = self.store.doc(op["doc"])
            if doc["version"] != op["version"] or doc["name"] != op["name"]:
                raise Problem(
                    "已批准的版本后来被修改，本次未重复写入。请查看「"
                    + op["name"]
                    + "」的版本记录。"
                )
            body = self.store.read_back(doc)
            if (content_hash(body) != op["sha256"]
                    or op.get("approved_sha256", op["sha256"]) != op["sha256"]):
                raise Problem("磁盘内容与当时批准的版本不一致。")
            key = "file:" + doc["name"].casefold()
            job.completed.add(key)
            if job.kit.scope is not None:
                job.kit.scope.add(doc["id"])
            checked = self.evaluate(body, doc["name"])
            exempt = bool(op.get("exception") and checked["can_except"])
            self.exception |= exempt
            if not checked["ok"] and not exempt:
                self.failed_check = feedback(checked)
            artifact = {k: doc[k] for k in ("id", "name", "kind", "version", "updated")}
            self.receipts.append(
                {
                    "id": op["id"],
                    "name": op["name"],
                    "version": op["version"],
                    "approved": op.get("approved"),
                    "adjusted": op.get("adjusted", False),
                    "exception": exempt,
                    "recovered": op.get("recovered", False),
                    "sha256": op["sha256"],
                    "approved_sha256": op.get("approved_sha256"),
                    "inputs": op.get("inputs", []),
                    "size": len(body.strip()),
                    "validation": checked,
                    "doc": doc["id"],
                }
            )
            if not any(d["id"] == doc["id"] for d in job.data["assets"]):
                job.data["assets"].append(artifact)
        job.data.update(completed=sorted(job.completed), receipts=self.receipts)
        # A legacy run without a receipt must be tied to a real, unchanged saved version.
        for asset in job.data["assets"]:
            if not any(r["doc"] == asset["id"] for r in self.receipts):
                body = self.store.read_back(asset)
                result = self.evaluate(body, asset["name"])
                if not result["ok"]:
                    self.failed_check = feedback(result)

    def sync(self, job):
        e = self.evidence
        if e.ready or e.cited:
            rows = self._draft_sources() if self.contract.message else e.sources(8)
            if not e.live(rows):
                raise Problem("核对时发现原件变化，已停止交付。请重新选择原件。")
            old_cited = {r["id"] for r in job.data.get("evidence", [])}
            job.data["references"] = [d for d in job.data["references"] if d["id"] not in old_cited]
            job.data["evidence"] = rows
            job.data["findings"] = e.findings
            job.data["assessment"] = e.assessment
            job.data["input_stamps"] = job.input_stamps()
            job.data["checked_sources"] = [
                {k: d[k] for k in ("id", "version", "name", "kind")}
                for d in e.docs
                if d["id"] in e._sources
            ]
            job.data["context"].update(scanned=e.scanned, partial=e.partial)
            for row in rows:
                if not any(d["id"] == row["id"] for d in job.data["references"]):
                    job.data["references"].append(
                        {k: row[k] for k in ("id", "name", "version", "kind")}
                    )
        job.data["confirmations"] = e.confirmed

    def summary(self, job, state):
        items = list(self.proposal_checks)
        for r in self.receipts:
            items += r["validation"]["items"]
            items.append(
                check("disk", "保存后回读", True, f"{r['name']} · v{r['version']} 与批准内容一致")
            )
        if self.scoped and self.evidence.ready:
            size = len(job.data.get("evidence", []))
            items.append(
                check(
                    "origin",
                    "原件范围",
                    True,
                    (
                        f"核对 {self.evidence.scanned} 份，列出 {size} 段原文"
                        + ("（部分范围）" if self.evidence.partial else "")
                    )
                    if self.evidence.scanned
                    else "本轮没有可核对的原件",
                )
            )
        if state == "exception":
            status = "exception"
        elif state != "done":
            status = (
                "pending" if state in ("waiting", "starting", "running", "queued") else "unresolved"
            )
        elif job.denied.intersection({"write_file", "edit_file"}):
            status = "declined"
        elif self.receipts:
            status = "passed"
        elif self.evidence.audit:
            status = "checked"
        else:
            status = "checked" if items else "answered"
        return {
            "verdict": status,
            "items": items,
            "requirements": self.requirements(),
            "fixes": self.auto_fixes,
            "edited": any(r["adjusted"] for r in self.receipts),
            "saved": bool(self.receipts),
        }

    def conclude_files(self, job, answer):
        if not job.data["assets"] and not any(k.startswith("file:") for k in job.completed):
            return False
        self.reconcile(job)
        self.sync(job)
        if self.failed_check:
            job.publish(answer="文件已保存，未通过最终验收。")
            job.finish("limited", "验收未通过", self.failed_check)
            return True
        if self.exception:
            issues = " ".join(feedback(r["validation"]) for r in self.receipts if r["exception"])
            missing = "、".join(job.missing_files())
            job.publish(
                answer="已按你的选择保留例外版本，未计为验收通过。"
                + (" 仍缺少 " + missing + "。" if missing else "")
            )
            job.finish("exception", "已保留例外", issues)
            return True
        if job.missing_files():
            return False
        if (self.focused or self.pasted or self.report_file) and self.receipts:
            r = self.receipts[-1]
            body = self.store.doc(r["doc"], r["version"])["body"]
            job.publish(answer=body)
            job.finish("done", "验收通过 · 草稿未发送" if self.contract.message else "验收通过")
            return True
        if len(self.receipts) == 1 and len(self.targets) == 1:
            receipt = self.receipts[0]
            doc = self.store.doc(receipt["doc"], receipt["version"])
            ext = doc["name"].rsplit(".", 1)[-1].lower()
            prefix = f"已保存「{doc['name']}」第 {doc['version']} 版"
            if ext in ("csv", "tsv") and (
                column := summary_column(self.task, self.contract.fields)
            ):
                totals = job.controlled_action("csv_summary", name=doc["name"], column=column)
                if totals.get("error") or totals.get("skipped"):
                    job.publish(answer=prefix + "，未能对全部数据求和。")
                    job.finish(
                        "limited", "汇总待核实", totals.get("error") or "指定列有空值或非数字。"
                    )
                    return True
                self.store.read_back(doc)
                job.publish(
                    answer=prefix
                    + f"，共 {totals['rows']} 条数据，不含表头，列数一致。\n\n**{column}合计为 {totals['sum']}。**"
                )
                self.proposal_checks.append(
                    check(
                        "sum",
                        "按保存版本汇总",
                        True,
                        f"{column} · {totals['count']} 条合计 {totals['sum']}",
                    )
                )
                job.finish("done", "验收通过")
                return True
            if ext == "py" and (usage := simple_cli_usage(self.task, doc["name"], doc["body"])):
                job.publish(answer=prefix + "。Python 编译检查通过，尚未运行脚本。\n\n" + usage)
                job.finish("done", "已保存 · 静态检查通过")
                return True
        # File-only requests get a receipt derived from the persisted content, not guessed row counts.
        if (
            self.receipts
            and self.targets
            and not re.search(
                r"保存后|然后|接着|再统计|再计算|再说明|并说明|并附|同时|下一步|并分析|另需|并回答|再回答|另外|给出|对比|比较|总结|分析|核算|计算|说明用法|附上|解释|展示|汇总|并写|并记住|再记住",
                self.task,
            )
            and not any(r["name"].lower().endswith(".py") for r in self.receipts)
        ):
            parts = []
            for r in self.receipts:
                doc = self.store.doc(r["doc"], r["version"])
                facts = verify_file(doc["name"], doc["body"])
                info = f"{r['size']} 字"
                if "rows" in facts:
                    info = f"{facts['rows']} 条数据，不含表头，列数一致"
                elif doc["name"].lower().endswith((".json", ".jsonl")):
                    info = "JSON 语法检查通过"
                parts.append(f"已保存「{r['name']}」第 {r['version']} 版，{info}。")
            job.publish(answer="\n\n".join(parts))
            job.finish("done", "验收通过")
            return True
        return False
