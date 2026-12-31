"""Checks for explicit row/field values, table totals and simple Python CLI deliverables."""

from __future__ import annotations

import ast
import csv
import io
import re
import sys
from decimal import Decimal, InvalidOperation

from actions import strict_json
from evaluator import check, number

FIELD_LABELS = {
    "price": "价格|单价",
    "name": "名称|名字|品名",
    "qty": "数量",
    "quantity": "数量",
    "count": "数量|计数",
    "code": "编号|编码",
    "amount": "金额",
    "id": "编号",
}
NUMERIC = re.compile(r"[-+]?\d+(?:\.\d+)?")


def assigned_values(task, fields):
    """Only compare clear literals. Do not infer a value from a field description."""
    if re.search(
        r"多个|分别|(?:第[二三四五六七八九]|[两二三四五六七八九2-9]条)|示例|举例|可选|随机", task
    ):
        return {}
    given = {}
    clean = re.sub(
        r"(?:列名|表头|字段名|字段)(?:为|是|含|包括|包含|有|[:：])[^。\n;；]*?(?=[。；;\n]|[，,](?:第|数据|内容|其中)|$)",
        "",
        task,
    )
    for key in fields:
        labels = re.escape(key)
        if key.lower() in FIELD_LABELS:
            labels += "|" + FIELD_LABELS[key.lower()]
        expression = (
            r"(?:^|[，,。、\n；;：:\s]|数据的|记录的|条的)(?:" + labels + r")"
            r"\s*(?:(?:设为|等于|为|是|[:=：])\s*(?:(数字|数值|整数|字符串)\s*)?|(?<=名称|名字|品名)(?=[\w-]{1,12}[，。]))"
            r"[“‘'\"]?([\w.%+-]{1,38})[”’'\"]?(?=[，,。、\n；;\s]|$)"
        )
        matches = re.findall(expression, clean, flags=re.I)
        if len(matches) != 1:
            continue
        data_type, value = matches[0]
        if re.search(
            r"^(?:空|非空|必填|布尔|数字|数值|整数|字符串|文本|小数|任意|示例|未知|自动|从|按|每|计算|自定义|当前|唯一|不|随机|自增)|列$|字段$|[。\.](?:md|csv|json)$",
            value,
        ):
            continue
        given[key] = (value, data_type)
    return given


def monthly_rows(task, fields):
    if len(fields) < 2 or fields[0] not in ("月", "月份", "月度") or "分别" not in task:
        return {}
    rows = {}
    for month, values in re.findall(
        r"(?<!\d)(1[0-2]|0?[1-9])\s*月(?:份)?\s*分别(?:为|是|[：:])\s*([+\-\d.、 \t]+)", task
    ):
        numbers = [s.strip() for s in values.split("、")]
        if (
            len(numbers) != len(fields) - 1
            or not all(NUMERIC.fullmatch(s) for s in numbers)
            or int(month) in rows
        ):
            return {}
        rows[int(month)] = [Decimal(v) for v in numbers]
    return rows if len(rows) >= 2 else {}


def monthly_table(task, fields, filename):
    """Transcribe complete, explicitly assigned rows. Leave ambiguous tables to the normal loop."""
    if not filename.lower().endswith((".csv", ".tsv")) or len(set(fields)) != len(fields):
        return ""
    if re.search(
        r"已有|另存|原件|资料|导入|打开|读取|提取|合并|替换|编辑|记住|再写|同时|总结|对比|比较|解释|分析|汇报|请问|再问|先问|另外|合计行|总计行|合计列|按.+排序|排序|增加|插入|转化|同比|环比|均值|平均|补充|漏掉|[?？]|\d年",
        task,
    ):
        return ""
    month_map = monthly_rows(task, fields)
    if not month_map or len(month_map) != len(re.findall(r"\d\s*月", task)):
        return ""
    if re.search(
        "统计|合计|总数|求和|总和|总计|计算|保存后|并给|然后|汇总", task
    ) and not summary_column(task, fields):
        return ""
    output = io.StringIO(newline="")
    writer = csv.writer(
        output, delimiter="\t" if filename.lower().endswith(".tsv") else ",", lineterminator="\n"
    )
    writer.writerow(fields)
    for month, row in month_map.items():
        writer.writerow([f"{month}月", *[format(v, "f") for v in row]])
    return output.getvalue().rstrip("\n")


def table_checks(task, contract, body, fmt):
    """Called only after parsing succeeds. All checks use the approved body, including manual edits."""
    fields = contract.fields
    requested = re.search(
        r"(?<!第)(?:共|含|写|有|为|输出|生成|创建|仅|需要|包含|^|[\s，,。])\s*([0-9]{1,6}|[一二两三四五六七八九十百千]{1,8})\s*(?:条(?:记录|数据)|行数据)",
        task,
    )
    expected = assigned_values(task, fields)
    months = monthly_rows(task, fields)
    if not requested and not expected and not months:
        return []
    if fmt in ("json", "jsonl"):
        rows = []
        for line in [body] if fmt == "json" else body.splitlines():
            data = strict_json(line)
            rows.extend(data if isinstance(data, list) else [data])
    else:
        rows = list(csv.DictReader(io.StringIO(body), delimiter="\t" if fmt == "tsv" else ","))
    items = []
    if requested:
        n = number(requested[1])
        items.append(
            check("row_count", "记录数", n == len(rows), f"要求 {n} 条，实际 {len(rows)} 条")
        )
    if expected:
        first = rows[0] if rows and isinstance(rows[0], dict) else {}
        wrong = []
        for key, (value, type_) in expected.items():
            v = first.get(key)
            same = str(v).strip() == value
            if (
                NUMERIC.fullmatch(value)
                and NUMERIC.fullmatch(str(v))
                and not re.fullmatch(r"0\d+", value)
            ):
                same = Decimal(value) == Decimal(str(v))
            if type_ and fmt.startswith("json"):
                if type_ == "字符串":
                    same = same and isinstance(v, str)
                else:
                    same = same and type(v) in (int, float) and (type_ != "整数" or type(v) is int)
            if not same:
                wrong.append(f"{key} 应为{type_}{value}")
        items.append(
            check(
                "values",
                "明确指定的值",
                not wrong,
                "，".join(wrong) if wrong else "已对照任务中的 " + "、".join(expected),
            )
        )
    if months:
        seen = {}
        try:
            for row in rows:
                month = int(str(row[fields[0]]).strip().removesuffix("月"))
                if month in seen:
                    raise ValueError
                seen[month] = [Decimal(str(row[k])) for k in fields[1:]]
        except (KeyError, ValueError, TypeError, InvalidOperation):
            seen = {}
        ok = bool(seen) and seen == months
        items.append(
            check(
                "monthly",
                "按月核对",
                ok,
                f"已核对 {len(months)} 个月的各列数据"
                if ok
                else "请逐月核对原始数据、月份与各列顺序，不要另加合计行。",
            )
        )
    return items


def summary_column(task, fields):
    if not fields or re.search(
        r"平均|排序|最高|最低|另外|画图|图表|解释|分析|对比|比较|原因|趋势|建议|分别统计|另存|另写|再次|在文件|附在|加一行|合计行",
        task,
    ):
        return ""
    asked = []
    for key in fields:
        field = re.escape(key)
        if re.search(
            r"(?:统计|计算|核算|告诉我|求|给出)(?:一下)?(?:总|合计|总计|所有|各月)?\s*"
            + field
            + r"(?:合计|总和|总计|之和|的总数|的合计|的总和|总数)?(?=[。，,？\s]|$)|"
            + field
            + r"(?:的)?(?:求和|之和|合计|总和|总计|的总数)",
            task,
        ):
            asked.append(key)
    return asked[0] if len(asked) == 1 else ""


def literal_calls(tree, nodes):
    """Check explicit calls to a single, undecorated module-level definition, without executing it."""
    definitions = {}
    ambiguous = set()
    for n in nodes:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if (
                n.name in definitions
                or n not in tree.body
                or isinstance(n, ast.ClassDef)
                or n.decorator_list
            ):
                ambiguous.add(n.name)
            else:
                definitions[n.name] = n
        elif isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            ambiguous.add(n.id)
        elif isinstance(n, ast.arg):
            ambiguous.add(n.arg)
        elif isinstance(n, ast.alias):
            ambiguous.add(n.asname or n.name.split(".")[0])
    if "*" in ambiguous:
        return []
    issues = []
    for call in nodes:
        if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name):
            continue
        name = call.func.id
        if (
            name not in definitions
            or name in ambiguous
            or any(isinstance(a, ast.Starred) for a in call.args)
            or any(k.arg is None for k in call.keywords)
        ):
            continue
        fn = definitions[name]
        if fn.lineno >= call.lineno:
            continue
        args = fn.args
        positional = args.posonlyargs + args.args
        supplied = {k.arg for k in call.keywords}
        needed = [
            arg.arg
            for i, arg in enumerate(positional[: len(positional) - len(args.defaults)])
            if i >= len(call.args) and (i < len(args.posonlyargs) or arg.arg not in supplied)
        ]
        needed.extend(
            arg.arg
            for arg, default in zip(args.kwonlyargs, args.kw_defaults)
            if default is None and arg.arg not in supplied
        )
        if needed:
            issues.append(f"第 {call.lineno} 行调用 {name} 缺少参数 " + "、".join(needed[:5]))
        elif args.vararg is None and len(call.args) > len(positional):
            issues.append(f"第 {call.lineno} 行调用 {name} 的位置参数过多")
        if len(issues) >= 3:
            break
    return issues


def argv_guard_issues(tree):
    """Check a simple, explicit exit guard immediately before an indexed path read.

    Do not assume anything about argparse, wrappers, alternate branches or try/except.
    """

    def argv(node):
        return (
            isinstance(node, ast.Attribute)
            and node.attr == "argv"
            and isinstance(node.value, ast.Name)
            and node.value.id == "sys"
        )

    def fixed(node):
        return isinstance(node, ast.Constant) and type(node.value) is int

    def exits(node):
        return isinstance(node, (ast.Return, ast.Raise)) or (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Call)
            and ast.unparse(node.value.func) in {"exit", "quit", "sys.exit"}
        )

    for owner in ast.walk(tree):
        if not isinstance(owner, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.If)):
            continue
        for guard, later in zip(owner.body, owner.body[1:]):
            if (
                not isinstance(guard, ast.If)
                or guard.orelse
                or not guard.body
                or not exits(guard.body[-1])
            ):
                continue
            cmp = guard.test
            if (
                not isinstance(cmp, ast.Compare)
                or len(cmp.ops) != 1
                or not fixed(cmp.comparators[0])
            ):
                continue
            call = cmp.left
            if not (
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Name)
                and call.func.id == "len"
                and len(call.args) == 1
                and argv(call.args[0])
                and isinstance(cmp.ops[0], (ast.Lt, ast.LtE))
            ):
                continue
            if (
                not isinstance(later, (ast.Assign, ast.AnnAssign, ast.Expr, ast.Return))
                or later.value is None
            ):
                continue
            value = later.value
            if any(
                isinstance(n, (ast.IfExp, ast.BoolOp, ast.Lambda, ast.comprehension))
                for n in ast.walk(value)
            ):
                continue
            minimum = cmp.comparators[0].value + int(isinstance(cmp.ops[0], ast.LtE))
            for item in ast.walk(value):
                if (
                    isinstance(item, ast.Subscript)
                    and argv(item.value)
                    and fixed(item.slice)
                    and 0 < item.slice.value < 256
                    and minimum <= item.slice.value
                ):
                    index = item.slice.value
                    return f"第 {guard.lineno} 行的参数检查不足。sys.argv[0] 是脚本名，读取 sys.argv[{index}] 前请在 len(sys.argv) < {index + 1} 时提示用法并退出。"
    return ""


def han_count_issue(nodes):
    """Catch two common mistakes without evaluating model-written code or regular expressions."""

    def han_literal(value):
        if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
            return False
        s = (
            value.value.lower()
            .replace(r"\u4e00", "一")
            .replace(r"\u9fff", "鿿")
            .replace(r"\u9fa5", "龥")
        )
        return s in ("一", "鿿", "龥") or bool(re.search(r"一-[鿿龥]", s))

    for node in nodes:
        # A literal used for membership or iteration is not a regular expression.
        if isinstance(node, (ast.comprehension, ast.For)):
            candidates = [node.iter]
        elif isinstance(node, ast.Compare):
            candidates = [
                other
                for op, other in zip(node.ops, node.comparators)
                if isinstance(op, (ast.In, ast.NotIn))
            ]
        else:
            candidates = []
        for value in candidates:
            if han_literal(value) and "-" in value.value:
                return "普通字符串里的连字符不表示汉字范围，请逐个字符判断上下界，或用 len(re.findall(r'[一-鿿]', text)) 计算汉字数。"
        if (
            not isinstance(node, (ast.GeneratorExp, ast.ListComp, ast.SetComp))
            or len(node.generators) != 1
        ):
            continue
        iterator = node.generators[0]
        if not isinstance(iterator.target, ast.Name) or iterator.target.id not in (
            "line",
            "row",
            "sentence",
        ):
            continue
        if not any(han_literal(t) for t in ast.walk(node)):
            continue
        if (
            isinstance(node.elt, ast.Constant)
            and node.elt.value == 1
            and iterator.ifs
            or isinstance(node.elt, ast.Call)
            and isinstance(node.elt.func, ast.Name)
            and node.elt.func.id == "any"
        ):
            return "当前按含汉字的行计数。每个汉字都要单独计数，同一行出现三个汉字应计为 3。"
    return ""


def code_checks(task, body):
    """Small static checks only. Do not run code or claim it works for every input."""
    items = []
    tree = ast.parse(body)
    nodes = list(ast.walk(tree))
    if problem := argv_guard_issues(tree):
        items.append(check("argv", "命令行参数", False, problem))
    if issues := literal_calls(tree, nodes):
        items.append(
            check("arguments", "函数调用", False, "。".join(issues) + "。请核对函数签名与实参。")
        )
    # Check only unbound standard-library module attributes. Locals, aliases and dynamic imports
    # should never be treated as a missing package or trigger an installation.
    names = {n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    names.update(n.arg for n in nodes if isinstance(n, ast.arg))
    names.update(
        n.name
        for n in nodes
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    )
    names.update(n.asname or n.name.split(".")[0] for n in nodes if isinstance(n, ast.alias))
    used = {
        n.value.id for n in nodes if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
    }
    missing = sorted((used & sys.stdlib_module_names) - names)
    if missing and "*" not in names and not re.search(r"globals\(|exec\(|import_module\(", body):
        items.append(
            check(
                "imports",
                "标准库引用",
                False,
                "检测到未导入的模块 " + "、".join(missing[:6]) + "。请先检查 import 语句。",
            )
        )
    if "文件不存在" in task and re.search("处理|检查|判断|捕获|报错|提示", task):
        handled = any(
            (
                isinstance(n, ast.ExceptHandler)
                and n.type is not None
                and re.search("FileNotFoundError|OSError|IOError|Exception", ast.unparse(n.type))
            )
            or (
                isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute)
                and n.func.attr in ("is_file", "exists", "isfile", "access")
            )
            for n in ast.walk(tree)
        )
        items.append(
            check(
                "missing_file",
                "文件缺失处理",
                handled,
                "检测到文件检查或异常处理"
                if handled
                else "需要检查文件是否存在或处理 FileNotFoundError。",
            )
        )
    if re.search(r"(?:统计|计算|数出).{0,24}汉字", task):
        if not re.search("含有?汉字的行|包含汉字的行|有汉字的行|汉字行数|中文行数|每行只计", task):
            if problem := han_count_issue(nodes):
                items.append(check("han_count", "汉字计数方式", False, problem))
        han = bool(
            re.search(
                r"(?:\\u|0x)(?:4e00|3400)|\b19968\b|[一-龥][\s'\"<>≤\-=]+[一龥鿿]|['\"]一['\"]\s*<=|CJK UNIFIED|\\p\{(?:Han|Script=Han)\}",
                body,
                re.I,
            )
        )
        if not han and re.search(
            "isalpha|isprintable|isascii|isalnum|[>]\\s*(?:127|255)|len\\(.*encode", body
        ):
            items.append(
                check(
                    "characters",
                    "字符范围",
                    False,
                    "isalpha 等通用分类无法单独区分汉字。请用汉字 Unicode 范围计数。",
                )
            )
    return items


def simple_cli_usage(task, name, body):
    if not (
        re.search("说明用法|运行方法|如何运行|使用方法|怎么运行|运行示例", task)
        and re.search(r"文件|路径", task)
        and not re.search(
            "举例说明|示例输出|单元测试|运行测试|测试用例|编写测试|优缺点|对比|详细解释|结果示例|证明|并运行|尝试运行|执行脚本|帮我运行|还要|安装依赖|另外",
            task,
        )
    ):
        return ""
    tree = ast.parse(body)
    imports = {
        i.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for i in n.names
    }
    imports.update(
        n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module
    )
    if not imports.issubset(sys.stdlib_module_names):
        return ""
    cmd = f'python "{name}"'
    if any(
        isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "input"
        for n in ast.walk(tree)
    ):
        guide = "按提示输入要读取的文件路径。"
    elif re.search(r"sys\.argv\s*\[\s*1\s*\]", body) and not re.search(
        r"sys\.argv\s*\[\s*[2-9]|argparse|input\(", body
    ):
        cmd += ' "示例.txt"'
        guide = "把示例文件名换成实际路径。"
    else:
        return ""
    return (
        "在脚本目录打开终端，运行以下命令。"
        + guide
        + "\n\n"
        + chr(96) * 3
        + "powershell\n"
        + cmd
        + "\n"
        + chr(96) * 3
    )
