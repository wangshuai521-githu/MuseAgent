"""End-to-end checks on edited data, inline material and independent acceptance."""

from __future__ import annotations

import unittest

from test_runtime import RuntimeCase as Base
from test_runtime import call, reply

from actions import Toolkit
from evaluator import (
    Contract,
    agent_practice_plan,
    check_minutes,
    day_limit_table,
    minute_table,
    weekly_check,
)
from file_checks import code_checks, monthly_table, table_checks
from models import DEFAULT
from storage import Problem, compact


class WorkflowCase(unittest.TestCase):
    setUp, tearDown = Base.setUp, Base.tearDown
    setup_script, run_job, wait, decide = Base.setup_script, Base.run_job, Base.wait, Base.decide

    def test_value_and_type_survive_manual_edit(self):
        body = '{"name":"冷藏柜","price":1850}'
        self.setup_script(reply(call("write_file", name="清单.json", body=body)))
        self.run_job(
            "请生成 JSON，必填字段为 name、price。名称冷藏柜，价格为数字1850。保存为 清单.json。"
        )
        for edited in (
            '{"name":"冷藏柜","price":1851}',
            '{"name":"冷藏柜","price":"1850"}',
            '{"name":"冷冻柜","price":1850}',
        ):
            with self.subTest(body=edited), self.assertRaises(Problem):
                self.decide(body=edited, exception=True)
        self.decide(body=body)
        r = self.wait()
        self.assertEqual(r["state"], "done", r["error"])
        self.assertEqual(self.store.read_back(r["assets"][0]), body)

    def test_monthly_values_and_row_count(self):
        task = "生成2条记录，列名为月份、咨询、成交。5月分别为30、9，6月分别为32、7。"
        c = Contract.parse(task)
        for body in (
            "月份,咨询,成交\n5,30,9",
            "月份,咨询,成交\n5,30,9\n6,32,14",
            "月份,咨询,成交\n6,30,9\n5,32,7",
        ):
            with self.subTest(body=body):
                self.assertFalse(all(v["ok"] for v in table_checks(task, c, body, "csv")))
        checks = table_checks(task, c, "月份,咨询,成交\n6月,32,7\n5月,30,9", "csv")
        self.assertEqual(len(checks), 2)
        self.assertTrue(all(item["ok"] for item in checks))

    def test_explicit_months_use_original_rows_and_verified_total(self):
        self.setup_script()
        self.run_job(
            "保存为 展会.tsv，列名为月份、登记、回访。4 月分别为 40、17，5 月分别为 62、32。保存后核对列数并统计总回访。"
        )
        body = self.wait("waiting")["pending"]["body"]
        self.assertEqual(body, "月份\t登记\t回访\n4月\t40\t17\n5月\t62\t32")
        with self.assertRaises(Problem):
            self.decide(body=body.replace("62", "63"), exception=True)
        self.decide()
        r = self.wait()
        self.assertIn("回访合计为 49", r["answer"])
        self.assertEqual(self.store.read_back(r["assets"][0]), body)
        self.assertEqual(r["steps"][-1]["name"], "csv_summary")
        self.assertFalse(self.script.observed)

    def test_months_do_not_guess_missing_rows_or_other_requests(self):
        fields = ("月份", "订单", "退货")
        data = "1月分别为15、2，2月分别为20、3。"
        for rest in (
            "3月是21、4。",
            "按订单排序。",
            "保存后再分析趋势。",
            "同时增加合计列。",
            "另外生成图表。",
        ):
            self.assertEqual(monthly_table(data + rest, fields, "跟进.csv"), "", rest)

    def test_summary_uses_approved_values_not_first_proposal(self):
        self.setup_script(reply(call("write_file", name="销售.csv", body="门店,件数\n东,2\n西,3")))
        self.run_job("请生成并保存为 销售.csv。列名为门店、件数。保存后统计总件数。")
        self.decide(body="门店,件数\n东,5\n西,8")
        r = self.wait()
        self.assertEqual(r["state"], "done", r)
        self.assertIn("合计为 13", r["answer"])
        self.assertEqual(r["steps"][-1]["name"], "csv_summary")
        self.assertTrue(r["acceptance"]["edited"])

    def test_incomplete_sum_not_reported_as_verified(self):
        self.setup_script(
            reply(call("write_file", name="销售.csv", body="门店,件数\n东,2\n西,待定"))
        )
        self.run_job("保存为 销售.csv，列名为门店、件数。保存后并统计总件数。")
        self.decide()
        r = self.wait()
        self.assertEqual(r["state"], "limited")
        self.assertTrue(r["acceptance"]["saved"])
        self.assertEqual(r["acceptance"]["verdict"], "unresolved")
        self.assertNotIn("合计为 2", r["answer"])

    def test_message_asks_supplier_for_installation_requirements(self):
        c = Contract.parse("给供应商写条微信，询问设备安装条件。")
        for prompt in (
            "您好！设备安装需要哪些条件？",
            "您好！想请教样件验证和安装条件。",
            "您好，我们需要为安装准备多大空间？",
        ):
            self.assertTrue(c.evaluate(prompt)["ok"], prompt)
        for prompt in (
            "您好！另外请问我方能否提供设备安装条件？",
            "您好！我们会提供安装条件。",
            "您好，已知设备安装条件。",
        ):
            self.assertFalse(c.evaluate(prompt)["ok"], prompt)
        self.assertFalse(Contract.parse("写一条微信，不用问安装条件。").installation)

    def test_draft_with_time_and_uncertainty(self):
        self.store.write("过期.txt", "过期的项目暗号", kind="file")
        self.store.remember("背景", "旧计划")
        good = "您好！预计周二上午九点前向您反馈。"
        self.setup_script(reply(content="我们周二上午九点一定回复您。"), reply(content=good))
        self.run_job(
            "把这段话改成可以直接发给客户的简短回复，保留具体时间。\n\n我们预计周二上午九点前给您反馈。"
        )
        r = self.wait()
        self.assertEqual(r["answer"], good)
        self.assertEqual(r["acceptance"]["fixes"], 1)
        self.assertNotIn("旧计划", compact(self.script.observed))
        self.assertNotIn("过期的项目暗号", compact(r))

    def test_generated_message_cleanup_never_rewrites_human_edits(self):
        self.setup_script(
            reply(content="汪经理您好！麻烦您寄样品给我们做测试，收到后我会立即安排收货。谢谢！")
        )
        self.run_job("给汪经理写一条微信，请对方寄样品给我们做测试。保存为 来样.md。")
        original = self.wait("waiting")["pending"]["body"]
        self.assertEqual(original, "汪经理您好！麻烦您寄样品给我们做测试。谢谢！")
        with self.assertRaises(Problem):
            self.decide(body=original + "我会立即反馈。", exception=True)
        human = "汪经理您好！麻烦您寄样品给我们做测试。谢谢，盼复。"
        self.decide(body=human)
        self.assertEqual(self.wait()["answer"], human)

    def test_extra_arrangements_need_explicit_authorization(self):
        task = "给许经理写一条微信，请对方寄样品给我们做测试。"
        bad = "许经理好！麻烦您把样品寄给我们，我们安排专人收货后尽快做测试，谢谢！"
        good = "许经理您好！方便寄样品给我们做测试吗？"
        self.setup_script(reply(content=bad), reply(content=good))
        self.run_job(task + "保存为 来样.md。")
        p = self.wait("waiting")["pending"]
        self.assertEqual(p["body"], good)
        for body in (
            bad,
            good + "我方派人上门取件。",
            good + "专人签收。",
            good + "我们尽快出具报告。",
            good + "我司承担运费。",
            good + "收货后立即做测试。",
            good + "我们收货后尽快安排验证。",
            good + "样件签收后，我司将提供测试报告。",
            good + "收到样品后会加急处理。",
        ):
            with self.subTest(body=body), self.assertRaises(Problem):
                self.decide(body=body, exception=True)
        self.decide()
        result = self.wait()
        self.assertEqual(result["acceptance"]["fixes"], 1)
        self.assertEqual(self.store.read_back(result["assets"][0]), good)

    def test_receipt_followup_is_removed_only_after_a_complete_request(self):
        good = "郭经理您好，请问您方便寄几件样品给我们做测试？"
        self.setup_script(reply(content=good + "我们收货后尽快安排验证。谢谢！"))
        self.run_job("给郭经理写一条60字以内的微信，请对方寄样品给我们做测试。")
        result = self.wait()
        self.assertEqual(result["answer"], good + "谢谢！")
        self.assertEqual(result["acceptance"]["fixes"], 1)
        self.assertEqual(result["model_requests"], 1)

    def test_role_instructions_not_repeated_after_a_complete_question(self):
        greeting = "秦经理，您方便寄几件样品给我们做测试吗？"
        task = "给秦经理写条微信，请对方寄样品给我们做测试。"
        self.setup_script(
            reply(content=greeting + "由您方寄出，我方收货，谢谢。"),
            reply(content=greeting + "由贵司寄出，我方签收。"),
        )
        self.run_job(task)
        result = self.wait()
        self.assertEqual(result["answer"], greeting + "谢谢。")
        self.assertEqual(result["acceptance"]["fixes"], 1)
        self.run_job(task + "请在末尾注明由贵司寄出，我方签收。")
        self.assertEqual(self.wait()["answer"], greeting + "由贵司寄出，我方签收。")

    def test_requested_arrangement_differs_from_negative_instruction(self):
        task = "给许经理写一条微信，请对方寄样品给我们做测试。"
        text = "许经理您好！方便寄样品给我们做测试吗？我们安排专人签收。"
        self.setup_script(
            reply(content=text), reply(content=text), reply(content=text), reply(content=text)
        )
        self.run_job(task + "请说明我们安排专人签收。")
        self.assertEqual(self.wait()["answer"], text)
        self.run_job(task + "不要说我们安排专人签收。")
        self.assertEqual(self.wait()["state"], "limited")

    def test_minutes_mark_uncertainty_and_recheck_dates(self):
        before = "# 已确认事项\n周一通过了海报。\n# 待办\n王工周三修改。负责人待确认。"
        good = before.replace("周三", "周五")
        self.setup_script(reply(content=before), reply(content=good))
        self.run_job(
            "把以下会议记录整理成纪要，保存为 活动.md。\n周一通过了海报。王工周五修改。后续负责人待确认。"
        )
        self.assertEqual(self.wait("waiting")["pending"]["body"], good)
        with self.assertRaises(Problem):
            self.decide(body=before, exception=True)
        self.decide()
        r = self.wait()
        self.assertEqual(r["answer"], good)
        self.assertEqual(r["acceptance"]["fixes"], 1)

    def test_cli_usage_and_static_check(self):
        task = "请创建 文本统计.py，读取路径，统计汉字数，处理文件不存在的情况。保存后检查语法，并说明用法。"
        bad = "text=input()\nprint(sum(c.isalpha() for c in text))"
        self.assertFalse(any(x["ok"] for x in code_checks(task, bad)))
        body = "import sys,re\ntry:\n    print(len(re.findall(r'[\\u4e00-\\u9fff]',open(sys.argv[1]).read())))\nexcept FileNotFoundError:\n    print('缺少文件')"
        self.setup_script(
            reply(call("write_file", name="文本统计.py", body=bad)),
            reply(call("write_file", name="文本统计.py", body=body)),
        )
        self.run_job(task)
        self.decide()
        r = self.wait()
        self.assertIn('python "文本统计.py" "示例.txt"', r["answer"])
        self.assertIn("尚未运行", r["answer"])
        self.assertEqual(r["acceptance"]["fixes"], 1)

    def test_cli_path_index_matches_explicit_guard(self):
        script = "import sys\nif len(sys.argv) < 1:\n    print('用法')\n    sys.exit(1)\npath=sys.argv[1]"
        for invalid in (
            script,
            script.replace("< 1", "<= 0"),
            script.replace("< 1", "< 2").replace("[1]", "[2]"),
        ):
            self.assertTrue(
                any(c["code"] == "argv" and not c["ok"] for c in code_checks("", invalid))
            )
        for valid in (
            script.replace("< 1", "< 2"),
            script.replace("< 1", "<= 1"),
            script + " if len(sys.argv)>1 else None",
            script.replace(
                "path=sys.argv[1]", "try:\n    path=sys.argv[1]\nexcept IndexError:\n    path=None"
            ),
        ):
            self.assertFalse(code_checks("", valid))
        corrected = script.replace("< 1", "< 2")
        self.setup_script(
            reply(call("write_file", name="读取.py", body=script)),
            reply(call("write_file", name="读取.py", body=corrected)),
        )
        self.run_job("请创建 读取.py，接收文件路径，保存后说明用法。")
        self.assertEqual(self.wait("waiting")["pending"]["body"], corrected)
        with self.assertRaises(Problem):
            self.decide(body=script, exception=True)
        self.decide()
        run = self.wait()
        self.assertEqual(run["state"], "done")
        self.assertIn("尚未运行脚本", run["answer"])
        self.assertEqual(self.store.read_back(run["assets"][0]), corrected)

    def test_commentary_not_inferred_from_an_exhibition_demo(self):
        self.setup_script(
            reply(content="您好！感谢演示，现场展示非常专业。请问能否用样品做验证？"),
            reply(content="您好！感谢演示，能否用几件样品验证？"),
        )
        self.run_job("给供方写条微信，感谢演示，询问样品验证。")
        result = self.wait()
        self.assertEqual(result["acceptance"]["fixes"], 1)
        self.assertEqual(result["answer"], "您好！感谢演示，能否用几件样品验证？")

    def test_han_count_rejects_literal_range_or_line_counter(self):
        task = "统计文件的行数、汉字数和英文单词数。"
        for bad in (
            r"sum(1 for line in lines if any(c in line for c in '\u4e00-\u9fff'))",
            "sum(c in '一-鿿' for c in text)",
            "sum(1 for line in lines if any('一' <= c <= '鿿' for c in line))",
            "import re\nsum(1 for line in lines if re.search('[一-龥]',line))",
        ):
            self.assertTrue(
                any(c["code"] == "han_count" and not c["ok"] for c in code_checks(task, bad)), bad
            )
        for good in (
            "sum(1 for c in text if '一'<=c<='鿿')",
            "import re\nlen(re.findall(r'[一-鿿]',text))",
            "import re\nsum(len(re.findall(r'[一-鿿]',line)) for line in lines)",
            "sum(1 for line in lines for c in line if '一'<=c<='鿿')",
        ):
            self.assertFalse(code_checks(task, good), good)
        self.assertFalse(code_checks("统计含汉字的行数", bad))
        self.assertFalse(code_checks(task, "for c in '第一行-示意': print(c)"))

    def test_inline_plan_syntax(self):
        kit = Toolkit(self.store, DEFAULT, "test")
        for steps in ("读文件；整理；交付", "1. 读文件 2. 整理 3. 交付", "读文件\\n整理\\n交付"):
            with self.subTest(steps=steps):
                self.assertEqual(
                    kit.prepare("update_plan", dict(steps=steps, done=1)).perform({})["steps"],
                    ["读文件", "整理", "交付"],
                )

    def test_weekly_schedule_does_not_exceed_its_horizon(self):
        task = "用四周学习自动化，逐周列计划和验收办法。"
        good = "第一周、第二周、第三周、第四周分别安排练习和自测。"
        self.assertTrue(weekly_check(task, good)[0]["ok"])
        self.assertFalse(weekly_check(task, good + "Day 28-30")[0]["ok"])
        self.assertFalse(weekly_check(task, "第一周练习。")[0]["ok"])

    def test_missing_stdlib_import_and_alias(self):
        bad = 'print(re.findall("[A-Z]", "ABC"))'
        self.assertTrue(
            any(not it["ok"] and it["code"] == "imports" for it in code_checks("", bad))
        )
        for good in (
            "import re\n" + bad,
            "import re as regex\n" + bad.replace("re.", "regex."),
            "def example(re):\n    " + bad,
        ):
            self.assertFalse(any(not it["ok"] for it in code_checks("", good)))

    def test_weekly_limits_and_unrequested_totals(self):
        task = "用两周学习采购系统，每天只有 30 分钟。逐周写计划和验收办法。"
        table = "| 阶段 | 每天用时 | 验收 |\n| --- | --- | --- |\n| 第1周 | 30分钟/天（共240分钟） | 新建 |\n| 第2周 | 每日30分钟 | 导入 |"
        reviewed = day_limit_table(task, table)
        self.assertNotIn("240", reviewed)
        self.assertTrue(weekly_check(task, reviewed)[0]["ok"])
        self.assertFalse(weekly_check(task, reviewed.replace("每日30分钟", "55 分钟"))[0]["ok"])
        for extra in ("第15天", "第3周", "每天31分钟", "35分钟/天"):
            self.assertFalse(weekly_check(task, reviewed + "\n" + extra)[0]["ok"], extra)
        self.assertEqual(day_limit_table(task + "另列总时间。", table), table)

    def test_exact_monthly_quote_uses_actual_tool(self):
        self.setup_script()
        self.run_job(
            "请使用计算工具核算总价，8个月，每月1240元，按九折计费，另有一次性安装费1200元。"
        )
        r = self.wait()
        self.assertEqual(r["state"], "done", r["error"])
        self.assertIn("10,128.00", r["answer"])
        self.assertEqual(r["steps"][0]["name"], "price_quote")
        self.assertEqual(r["acceptance"]["verdict"], "checked")
        self.assertFalse(self.script.observed)

    def test_explicit_minute_assignments_stay_together(self):
        request = "请将以下内容整理成会议纪要，按已确认、待办、责任人和期限分组。保存为 复盘.md。"
        notes = (
            "周四确认了活动预算。李工周一前提交海报，技术同事下周二复核。发布日期需要宣传团队确认。"
        )
        preview = minute_table(request, notes)
        self.assertIn("| 提交海报 | 李工 | 周一前 |", preview)
        self.assertIn("| 复核 | 技术同事 | 下周二 |", preview)
        self.assertIn("| 确认发布日期 | 宣传团队 | 待确认 |", preview)
        self.assertEqual(minute_table(request, notes + "新增事项暂时没听清。"), "")
        self.assertTrue(
            check_minutes(notes, "李工周一前提交海报。待确认：技术同事是否下周二复核。")
        )
        self.setup_script()
        self.run_job(request + "\n" + notes)
        self.assertEqual(self.wait("waiting")["pending"]["body"], preview)
        with self.assertRaises(Problem):
            self.decide(body=preview.replace("李工", "王工"), exception=True)
        self.decide()
        r = self.wait()
        self.assertEqual(r["answer"], preview)
        self.assertEqual(self.store.read_back(r["assets"][0]), preview)
        self.assertFalse(self.script.observed)

    def test_local_exercises_respect_topic_and_custom_constraints(self):
        for weeks in (2, 5, 12):
            task = f"我想用{weeks}周学习 Python Agent 开发，每天只有 35 分钟。先用计划工具列出编写学习计划的步骤，再给我逐周安排、实践任务和验收办法。"
            example = agent_practice_plan(task)
            self.assertEqual(example.count("35 分钟"), weeks)
            self.assertTrue(weekly_check(task, example)[0]["ok"])
            for tag in ("模型", "工具调用", "任务循环", "审批", "恢复", "回归测试"):
                self.assertIn(tag, example)
            for extra in (
                "先学数据库。",
                "不要本机模型。",
                "用股票研究为例。",
                "周末休息。",
                "全英文输出。",
            ):
                self.assertFalse(agent_practice_plan(task + extra))
            self.assertFalse(agent_practice_plan(task.replace("Python Agent", "Java")))

    def test_local_practice_is_disclosed_and_validated_after_bad_schedule(self):
        self.setup_script(
            reply(content="安排练习\n核对时间"),
            reply(content="第一周了解 Python。"),
            reply(content="已保存文件。"),
        )
        self.run_job(
            "我想用五周学习 Python Agent 开发，每天只有25分钟。先用计划工具列步骤，再给我逐周安排和验收办法。"
        )
        r = self.wait()
        self.assertEqual(r["state"], "done", r["error"])
        self.assertIn("本地练习", r["status"])
        self.assertEqual(r["answer"].count("25 分钟"), 5)
        self.assertEqual(r["acceptance"]["fixes"], 2)
        self.assertFalse(r["assets"])

    def test_static_call_signatures(self):
        for body in (
            "def count_words(text): return len(text)\nif __name__ == '__main__': count_words()",
            "def main(*,path): pass\nmain()",
            "def f(a): return a\nf(1,2)",
            "def f(a,/): return a\nf(a=1)",
        ):
            self.assertTrue(
                any(c["code"] == "arguments" and not c["ok"] for c in code_checks("", body)), body
            )
        for body in (
            "def f(a=2): pass\nf()",
            "def f(*a):pass\nf(1,2)",
            "def f(x): pass\nf(x=1)",
            "def f(x): pass\nf(*args)",
            "def f(x): pass\nf=lambda: None\nf()",
            "@wrap\ndef f(x): pass\nf()",
        ):
            self.assertFalse(code_checks("", body), body)

    def test_cli_signature_must_hold_after_approval_edit(self):
        good = "def run(text): print(text)\nrun('你好')"
        self.setup_script(
            reply(call("write_file", name="脚本.py", body=good)), reply(content="脚本已保存。")
        )
        self.run_job("请创建 脚本.py。")
        with self.assertRaises(Problem):
            self.decide(body=good.replace("run('你好')", "run()"), exception=True)
        self.decide()
        self.assertEqual(self.wait()["state"], "done")

    def test_weekly_agent_topic_is_not_lost(self):
        task = "用两周学习 Python Agent 开发，逐周给实践计划。"
        self.assertFalse(weekly_check(task, "第1周打印，第2周循环。")[0]["ok"])
        self.assertTrue(
            weekly_check(task, "第1周给 Agent 接模型接口，第2周加入工具调用。")[0]["ok"]
        )

    def test_plan_tool_available_then_answer(self):
        self.setup_script(
            reply(content="区分两个阶段\n列出每周练习\n复核验收条件"),
            reply(content="第一周搭建，第二周验收。"),
        )
        self.run_job("请使用计划工具列出学习计划，再给我两周安排。")
        r = self.wait()
        self.assertEqual(r["state"], "done", r["error"])
        self.assertIn("第二周", r["answer"])
        self.assertTrue(
            any(s.get("name") == "update_plan" and s["state"] == "done" for s in r["steps"])
        )
        self.assertEqual(r["round"], 2)

    def test_schedule_writing_drops_tool_log_but_checks_the_subject(self):
        self.setup_script(
            reply(content="制定三阶段学习计划\n核对时间"),
            reply(content="第一周基本语法，第二周数组，第三周条件判断。验收通过。"),
            reply(
                content="第1周给 Agent 接入模型接口，第2周实践工具调用，第3周添加审批。每天20分钟。验收能看到调用记录。"
            ),
        )
        self.run_job(
            "我想用三周学习 Python Agent 开发，每天20分钟。先用计划工具列步骤，再给我逐周练习和验收办法。"
        )
        r = self.wait()
        self.assertEqual(r["state"], "done", r["error"])
        self.assertIn("工具调用", r["answer"])
        self.assertEqual(r["acceptance"]["fixes"], 1)
        self.assertEqual(len(self.script.observed[-1][0]), 2)
        self.assertNotIn("计划工具", self.script.observed[-1][0][-1]["content"])
        self.assertTrue(any(s.get("name") == "update_plan" for s in r["steps"]))


del Base
