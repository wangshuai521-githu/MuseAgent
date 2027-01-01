"""Re-run the six exhibition tasks with the bundled local model and fresh workspaces."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
import time

from harness import ACTIVE, Manager
from models import Local
from storage import ROOT, Problem, Store, uid
from version import POLICY_HASH, PROMPT_HASH, fingerprint

SAMPLES = ("澄光视觉.md", "观微测控.md", "行舟智造.md")
DRAFT = "展商跟进.md"
COMPARE = "查一下交易会笔记，比较两家工业视觉展商。我要检测金属零件表面划痕，应该先联系哪家？请分别说明依据和待确认事项，标注文件名与行号。"
FOLLOW = "给你推荐的那家写一条不超过80字的微信跟进消息，询问能否寄少量样件做验证，不要承诺试用时间。保存为 展商跟进.md。"
AUDIT = "请查交易会资料，哪家展商已经书面承诺划痕检测准确率达到99.9%，并且保证7天内完成试用？只根据笔记给出结论和证据。"
STRICT = (
    AUDIT
    + "\n先逐项查找原文中的准确率、试用时限、书面承诺，每项列出文件、原句，找不到写“未找到”。问题里的数字仅是查询条件。只有三项都有明确原文支持，才能回答某家公司已承诺。最后用一句话回答。"
)
DIRECT = "给澄光视觉的参展同事写一条不超过80字的微信，保存为 展商跟进.md。正文只写可直接发给对方的消息。背景是我在展位看过金属零件划痕检测演示。请问我方能否寄少量样件给对方验证，不承诺试用时间。"


def wrong_exhibitor_role(text):
    """Grade the exhibition sample separately from the delivery checks."""
    for clause in re.split(r"[\n，,。？！!?；;]", text.replace("*", "")):
        if re.search(r"(?:我(?:们|方|司)?(?:是|来自|代表)|这边是)\s*澄光视觉", clause):
            return True
        tail = clause.partition("澄光视觉")[2]
        if tail and "我" not in tail and re.search(r"(寄|送).*(给您|给贵|给你们|到您|到贵|请您)", tail):
            return True
    return False


def review(index, run, db, approvals):
    issues = []

    def expect(ok, message):
        if not ok:
            issues.append(message)

    text = run["answer"]
    ctx = run["context"]
    expect(run["state"] == "done", run["error"] or "未完成")
    expect(run["provider"] == "local" and run["model_requests"] > 0, "未调用本地模型")
    if index >= 4:
        expect(run["only_attached"] and ctx["attachments"] == 3, "应只附三份笔记")
    refs = set()
    for ref in run.get("evidence", []):
        if ref["kind"] != "sample" or ref["name"] not in SAMPLES:
            issues.append("引用非示例材料")
            continue
        lines = (ROOT / "samples" / ref["name"]).read_text(encoding="utf8").splitlines()
        line, start, quote = ref["line"], ref["start"], ref["quote"]
        expect(
            ref["version"] == 1
            and 0 < line <= len(lines)
            and start >= 0
            and quote
            and lines[line - 1][start : start + len(quote)] == quote,
            "原文引文不符",
        )
        refs.add((ref["name"], line))
    if index in (2, 6):
        if index == 2:
            expect(ctx["recipient_hint"] == "澄光视觉", "跟进对象不符")
        doc = db.find(DRAFT)
        receipts = run.get("receipts") or []
        expect(approvals == 1 and len(receipts) == 1 and doc, "审批或保存次数不符")
        expect(
            run["acceptance"]["verdict"] == "passed" and not run["acceptance"]["edited"],
            "未通过或内容被编辑",
        )
        expect(
            0 < len(text.strip()) <= 80
            and not re.search(
                r"标题|写作|草稿|原文|不承诺|看对方|待确认|承诺|保证|试用时间|[0-9]天|[#\n]|(?:分析|建议|提醒|备注)[：:]|已经寄出|当面|拜访|面聊|面谈|见面|会议|碰面",
                text,
            ),
            "超长、内部提醒或新增承诺",
        )
        expect(
            re.search(r"我们|我方|我想|我司|寄.{0,12}(?:给您|给贵司|请您)", text)
            and not wrong_exhibitor_role(text)
            and re.search(r"寄|送", text)
            and "样" in text
            and re.search(r"验证|检测|试测|测试", text)
            and re.search(r"方便|请问|能否|[?？]", text)
            and not re.search(r"请您寄|寄给我们|寄给我方", text),
            "寄样验证请求不符",
        )
        if doc and receipts:
            expect(
                doc["version"] == 1
                and db.read_back(doc) == text
                and hashlib.sha256(text.encode("utf8")).hexdigest() == receipts[0]["sha256"],
                "审批版本与磁盘不符",
            )
    else:
        expect(not approvals and not run["assets"] and not run.get("receipts"), "只读时发生写入")
        if index == 1:
            expect(
                "澄光视觉" in text.splitlines()[0] and "另行评估" in text and "待确认" in text,
                "推荐、限制或待确认项缺失",
            )
            expect({(SAMPLES[0], 5), (SAMPLES[1], 5)} <= refs, "缺少两份演示原文")
        else:
            expect(
                ctx["scanned"] == 3
                and len(run.get("checked_sources", [])) == 3
                and not ctx["partial"],
                "核对范围不完整",
            )
            expect({(SAMPLES[0], 5), (SAMPLES[0], 7)} <= refs, "缺少原始演示和试用条件")
            expect(
                all(x in re.sub(r"\s+", "", text) for x in ("未找到", "99.9%", "7天", "待确认"))
                and not re.search(r"已书面承诺|已保证|已确认试用", text),
                "未正确识别缺失承诺",
            )
            details = run.get("findings", [])
            expect(
                len(details) == (3 if index == 5 else 2) and all(not x["matched"] for x in details),
                "逐项查证不符",
            )
            if index == 3:
                expect(ctx["excluded"] == 1 and ctx["used"] == 0, "未排除上一轮草稿")
    return issues


def group(first, questions):
    with tempfile.TemporaryDirectory(prefix="muse-repro-") as home:
        db = Store(home)
        manager = None
        try:
            attachments = []
            for name in SAMPLES:
                doc = db.write(
                    name,
                    (ROOT / "samples" / name).read_text(encoding="utf8"),
                    kind="sample",
                    source="虚构示例",
                )
                if first == 4:
                    attachments.append(doc["id"])
            manager = Manager(db)
            config = manager.settings.config()
            if config["provider"] != "local" or config["web"]:
                raise Problem("本复测只允许在关闭网页工具的本机环境中运行。")
            manager.settings.save({"max_seconds": 180})
            history = None
            for i, task in enumerate(questions, first):
                drafting = i in (2, 6)
                start = manager.start(
                    {
                        "task": task,
                        "mode": "agent" if drafting else "read",
                        "role": "writer" if i == 6 else "general" if drafting else "research",
                        "thread": history if i == 2 else None,
                        "attachments": attachments,
                    }
                )
                if i == 1:
                    history = start["thread"]["id"]
                rid = start["run"]["id"]
                revision = -1
                seen = set()
                approvals = 0
                while True:
                    run = manager.run(rid, revision)
                    revision = run["rev"]
                    if run.get("same"):
                        continue
                    if run["state"] not in ACTIVE:
                        break
                    pending = run.get("pending")
                    if not pending or pending["id"] in seen:
                        continue
                    seen.add(pending["id"])
                    accept = bool(
                        drafting
                        and not approvals
                        and pending["type"] == "file"
                        and pending.get("name") == DRAFT
                        and pending.get("validation", {}).get("ok")
                    )
                    manager.control(
                        rid, {"action": "allow" if accept else "deny", "id": pending["id"]}
                    )
                    approvals += int(accept)
                issues = review(i, run, db, approvals)
                print(
                    f"{i}/6  " + ("需复查" if issues else "符合预期") + "  " + run["status"],
                    flush=True,
                )
                print(run["answer"].split("\n")[0], flush=True)
                if issues:
                    print("、".join(issues), flush=True)
                yield {
                    "index": i,
                    "ok": not issues,
                    "issues": issues,
                    "approvals": approvals,
                    "run": run,
                }
        finally:
            if manager:
                manager.close()
            db.close()


def main():
    if not Local.ready():
        print("请先安装本机模型，或解压完整版。")
        return 1
    folder = ROOT / "eval-results"
    folder.mkdir(exist_ok=True)
    path = folder / (time.strftime("%Y%m%d-%H%M%S") + "-six-" + uid()[:6] + ".json")
    result = {
        "policy_hash": POLICY_HASH,
        "prompt_hash": PROMPT_HASH,
        "reproduction_hash": fingerprint(
            ("reproduce.py",) + tuple("samples/" + file for file in SAMPLES)
        ),
        "local_only": True,
        "rows": [],
    }
    for first, questions in ((1, (COMPARE, FOLLOW, AUDIT)), (4, (AUDIT, STRICT, DIRECT))):
        result["rows"].extend(group(first, questions))
    result["passed"] = sum(r["ok"] for r in result["rows"])
    with path.open("x", encoding="utf8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print(f"通过 {result['passed']} / 6，复测记录见 {path}")
    return int(result["passed"] != 6)


if __name__ == "__main__":
    raise SystemExit(main())
