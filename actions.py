"""Explicit, narrowly scoped tools. User consent is checked outside the model."""

from __future__ import annotations

import ast
import csv
import difflib
import http.client
import io
import ipaddress
import json
import operator
import re
import socket
import ssl
from dataclasses import dataclass
from decimal import Decimal, DecimalException, localcontext
from html.parser import HTMLParser
from urllib.parse import quote, urlsplit

from checks import quote as quote_price
from storage import Problem, file_name, source_stamp, text
from version import VERSION


@dataclass
class Action:
    title: str
    perform: object
    approval: dict | None = None


def num(value, lo, hi):
    if isinstance(value, str) and value.isdigit() and len(value) < 10:
        value = int(value)
    if type(value) is not int or not lo <= value <= hi:
        raise Problem(f"需要 {lo} 至 {hi} 之间的整数。")
    return value


def calculate(expr):
    expr = text(expr, 250).replace("×", "*").replace("÷", "/").replace("−", "-").replace("，", ",")
    if not re.fullmatch(r"[0-9.()\s*/+%-]+", expr):
        raise Problem("只接受数字、括号和 + - * / % **，百分数请除以 100。")
    ops = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.Mod: operator.mod,
        ast.Pow: operator.pow,
    }

    def calc(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return Decimal(ast.get_source_segment(expr, node))
        if isinstance(node, ast.UnaryOp) and type(node.op) in (ast.UAdd, ast.USub):
            n = calc(node.operand)
            return -n if isinstance(node.op, ast.USub) else n
        if isinstance(node, ast.BinOp) and type(node.op) in ops:
            a, b = calc(node.left), calc(node.right)
            if isinstance(node.op, ast.Pow) and (abs(b) > 30 or int(b) != b):
                raise Problem("只支持绝对值不超过 30 的整数指数。")
            return ops[type(node.op)](a, b)
        raise Problem("不支持这个运算。")

    try:
        tree = ast.parse(expr, mode="eval")
        if sum(1 for _ in ast.walk(tree)) > 120:
            raise Problem("请拆分算式。")
        with localcontext() as ctx:
            ctx.prec = 32
            ctx.Emax = 200
            ctx.Emin = -200
            value = calc(tree.body)
            if not value.is_finite() or value.adjusted() > 200:
                raise Problem("计算结果超过范围。")
            return {"expression": expr, "result": format(value.normalize(), "f")}
    except (SyntaxError, DecimalException, ArithmeticError, ValueError, RecursionError):
        raise Problem("算式无法计算。请检查除数、括号和运算符。") from None


def strict_json(chunk):
    def bad_number(value):
        raise ValueError("JSON 不接受非常规数值 " + value)

    def unique(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("JSON 键名重复：" + key[:60])
            result[key] = value
        return result

    return json.loads(chunk, parse_constant=bad_number, object_pairs_hook=unique)


def verify_file(name, body):
    ext = name.rsplit(".", 1)[-1].lower()
    status = {"name": name, "chars": len(body), "lines": len(body.splitlines()), "ok": True}
    try:
        if not body.strip():
            raise ValueError("正文不能为空。")
        if ext == "py":
            compile(body, name, "exec", dont_inherit=True)
            status.update(check="Python 编译检查通过，未运行程序")
        elif ext in ("json", "jsonl"):
            for line, chunk in enumerate([body] if ext == "json" else body.splitlines(), 1):
                try:
                    strict_json(chunk)
                except json.JSONDecodeError as error:
                    raise ValueError(
                        f"JSON 第 {line + error.lineno - 1} 行第 {error.colno} 列格式不正确。"
                    ) from None
            status.update(check="JSON 语法通过")
        elif ext in ("csv", "tsv"):
            rows = csv.reader(
                io.StringIO(body), delimiter="\t" if ext == "tsv" else ",", strict=True
            )
            header = next(rows, [])
            if not header or any(not cell.strip() for cell in header):
                raise ValueError("列名不能为空。")
            if len({c.strip() for c in header}) != len(header):
                raise ValueError("表头含重复列名。")
            mismatched = []
            n = 0
            for n, row in enumerate(rows, 1):
                if len(row) != len(header) and len(mismatched) < 10:
                    mismatched.append(n + 1)
            status.update(
                check="列数一致性",
                ok=not mismatched,
                columns=header[:20],
                rows=n,
                irregular=mismatched,
            )
            if mismatched:
                status["error"] = "第 " + "、".join(map(str, mismatched)) + " 行列数与表头不一致。"
        else:
            status.update(check="已核对非空与字符数", ok=bool(body.strip()))
    except (ValueError, SyntaxError, csv.Error, RecursionError) as e:
        status.update(ok=False, error=str(e)[:380])
    return status


def csv_stats(doc, column):
    ext = doc["name"].rsplit(".", 1)[-1].lower()
    if ext not in ("csv", "tsv"):
        raise Problem("需要一份 CSV 或 TSV。")
    try:
        rows = csv.DictReader(io.StringIO(doc["body"]), delimiter="\t" if ext == "tsv" else ",")
        if column not in (rows.fieldnames or []):
            raise Problem("请输入正确的列名。可用列为 " + str(rows.fieldnames)[:320])
        n = 0
        count = 0
        total = Decimal(0)
        lo = hi = None
        for n, row in enumerate(rows, 1):
            raw = (row.get(column) or "").strip().replace(",", "")
            if len(raw) > 45 or not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", raw):
                continue
            value = Decimal(raw)
            total += value
            count += 1
            lo = min(value, lo) if lo is not None else value
            hi = max(value, hi) if hi is not None else value
        if not count:
            raise Problem("此列没有可统计的数字。")
        return {
            "name": doc["name"],
            "column": column,
            "rows": n,
            "count": count,
            "skipped": n - count,
            "sum": str(total),
            "min": str(lo),
            "max": str(hi),
            "mean": str(total / count),
        }
    except (csv.Error, DecimalException):
        raise Problem("无法完整解析表格，请检查列名、分隔符和数值。") from None


class PageText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = 0
        self.out = []
        self.ignored = {"script", "style", "noscript", "svg", "nav", "footer", "iframe", "template"}

    def handle_starttag(self, tag, attrs):
        if tag in self.ignored:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in self.ignored:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if self.hidden == 0 and data.strip():
            self.out.append(" ".join(data.split()))


def page_url(url):
    url = text(url, 1600)
    try:
        u = urlsplit(url)
        if (
            u.scheme != "https"
            or u.port not in (None, 443)
            or not u.hostname
            or u.username is not None
            or u.password is not None
            or re.search(r"[\s\\\x00-\x1f]", url)
        ):
            raise ValueError
        host = u.hostname.encode("idna").decode("ascii")
        if not re.fullmatch("[a-z0-9.-]+", host) or "." not in host:
            raise ValueError
        return u, host
    except (ValueError, UnicodeError):
        raise Problem("只支持公开 HTTPS 网页，使用标准端口且不包含登录信息。") from None


def fetch_url(url):
    u, host = page_url(url)
    # Connect to the exact public address that was validated. Do not follow redirects.
    try:
        ips = [a[4][0] for a in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]
        if not ips or not all(
            ipaddress.ip_address(ip).is_global and not ipaddress.ip_address(ip).is_multicast
            for ip in ips
        ):
            raise Problem("不可读取本机、保留地址或内部网络。")
        target = quote(u.path or "/", safe="/:@!$&'()*+,;=-._~%")
        if u.query:
            target += "?" + quote(u.query, safe="/?:@!$&'()*+,;=-._~%")
        connection = http.client.HTTPSConnection(host, 443, timeout=12)
        try:
            raw = socket.create_connection((ips[0], 443), timeout=12)
            connection.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
            connection.request(
                "GET",
                target,
                headers={"User-Agent": f"MuseDesk/{VERSION}", "Accept": "text/html,text/plain"},
            )
            res = connection.getresponse()
            if res.status != 200:
                raise Problem(f"站点返回 HTTP {res.status}，未跟随跳转。请提供网页的最终链接。")
            mime = res.headers.get_content_type()
            if mime not in (
                "text/html",
                "text/plain",
                "application/xhtml+xml",
                "text/markdown",
                "application/json",
            ):
                raise Problem("这不是可直接读取的文字网页。")
            data = res.read(1_600_000)
            charset = res.headers.get_content_charset() or "utf-8"
            body = data.decode(charset, errors="replace")
        finally:
            connection.close()
        if mime in ("text/html", "application/xhtml+xml"):
            parser = PageText()
            parser.feed(body)
            body = "\n".join(parser.out)
        return {
            "url": url,
            "excerpt": body[:6400],
            "truncated": len(body) > 6400 or len(data) == 1_600_000,
        }
    except (OSError, http.client.HTTPException, LookupError, ValueError):
        raise Problem("无法读取网页。请检查地址、公开访问权限或网络。") from None


def schema(tool_name, desc, **params):
    props = {}
    required = []
    for key, label in params.items():
        if not label.startswith("?"):
            required.append(key)
        props[key] = {
            "type": "integer" if key in ("start", "done", "offset") else "string",
            "description": label.lstrip("?"),
        }
    return {
        "type": "function",
        "function": {
            "name": tool_name,
            "description": desc,
            "parameters": {
                "type": "object",
                "properties": props,
                "required": required,
                "additionalProperties": False,
            },
        },
    }


SPECS = [
    schema("list_files", "一次列出全部文件名与主题摘要，无需参数。随后用 read_file 阅读相关文件。"),
    schema(
        "search_files", "在文件名和正文中搜索一个短关键词，返回文件名和行号。", query="一个关键词"
    ),
    schema(
        "read_file",
        "按文件名读取原文，返回行号。",
        name="带后缀的原文件名",
        start="?起始行，默认 1",
        offset="?超长单行续读时使用上一条 next_offset，默认 0",
    ),
    schema("calculate", "精确计算四则运算与乘方，折扣换成小数。", expression="例如 129*0.8*12"),
    schema(
        "price_quote",
        "核算按月计费或批量采购的折前费用、折后费用、节省与总价。",
        unit_price="单价，不含单位",
        periods="期数或数量",
        pay_percent="实付百分比，八折填 80，无折扣填 100",
        one_time="额外一次性费用，没有则填 0",
    ),
    schema(
        "csv_summary",
        "统计 CSV/TSV 某列的总和、平均值、范围和可用行数。",
        name="文件名",
        column="表头中的列名",
    ),
    schema(
        "check_file",
        "核对文件或已写成果。支持 Python 编译、JSON 语法、表格列数，其他文件核对长度。",
        name="文件名",
    ),
    schema(
        "update_plan",
        "复杂多步任务可维护短计划。只写可见行动，不展开思考。",
        steps="2 至 6 项，每行一项",
        done="已完成的前几项，初始为 0",
    ),
    schema(
        "write_file",
        "用户要求保存或创建文件时，提议写入一个新的成果。等待用户确认。",
        name="文件名，如 报告.md",
        body="文件完整内容",
    ),
    schema(
        "edit_file",
        "只修改已生成的成果，需先读文件。将唯一一处 old 替换为 new。",
        name="文件名",
        old="原文片段",
        new="替换文本",
    ),
    schema("remember", "只在用户要求记住时，提议保存长期偏好。", name="偏好名称", value="简短偏好"),
    schema(
        "read_url",
        "经用户逐次确认后读取指定的公开 HTTPS 链接，不能搜索互联网。",
        url="用户提供的网页链接",
    ),
    schema(
        "ask_user", "缺少会实质改变结果的信息时，向用户提一个简短明确的问题。", question="具体问题"
    ),
]


def specs_for(cfg):
    if cfg["mode"] == "chat":
        return []
    blocked = set()
    if cfg["mode"] == "read":
        blocked.update(("write_file", "edit_file", "remember"))
    if not cfg["web"]:
        blocked.add("read_url")
    if not cfg["memory"]:
        blocked.add("remember")
    return [s for s in SPECS if s["function"]["name"] not in blocked]


def snippet(doc, start=1, offset=0):
    lines = doc["body"].splitlines()
    if start > len(lines):
        raise Problem("起始行超出文档范围。")
    if offset > len(lines[start - 1]):
        raise Problem("起始位置超出该行范围。")
    out = []
    used = 0
    truncated_line = False
    for n, line in enumerate(lines[start - 1 : start + 119], start):
        if n == start:
            line = line[offset:]
        if used + len(line) > 5000 and out:
            break
        if len(line) > 5000:
            truncated_line = True
        out.append(f"{n} | {line[:5000]}")
        used += len(line) + 7
    end = start + len(out) - 1
    return {
        "name": doc["name"],
        "version": doc["version"],
        "kind": doc.get("kind", "file"),
        "content": "\n".join(out),
        "line_count": len(lines),
        "next_line": start if truncated_line else end + 1 if end < len(lines) else None,
        "next_offset": offset + 5000 if truncated_line else 0,
        "long_line_truncated": truncated_line,
    }


class Toolkit:
    def __init__(self, store, cfg, run_id, scope=None):
        self.store = store
        self.cfg = cfg
        self.run_id = run_id
        self.inputs = {}
        self.scope = set(scope) if scope is not None else None
        self.specs = specs_for(cfg)
        self.available = {s["function"]["name"]: s["function"]["parameters"] for s in self.specs}

    def observe(self, doc):
        if doc["kind"] in ("file", "sample") and doc["id"] not in self.inputs:
            self.inputs[doc["id"]] = source_stamp(doc)
        return doc

    def find(self, name):
        name = text(name, 160)
        doc = self.store.find(name)
        version = re.fullmatch(r"(.+\.\w{1,12})\s+(?:v|版本)\s*(\d{1,8})", name, re.I)
        if not doc and version:
            doc = self.store.find(version[1])
            if doc and doc["version"] != int(version[2]):
                doc = None
        if not doc or (self.scope is not None and doc["id"] not in self.scope):
            raise Problem("没有这个文件。可先 list_files，使用其中的完整文件名。")
        return self.observe(doc)

    def documents(self):
        rows = self.store.documents()
        return rows if self.scope is None else [d for d in rows if d["id"] in self.scope]

    def prepare(self, name, a):
        spec = self.available.get(name)
        if not spec:
            raise Problem("此模式没有开放该工具。")
        if name == "list_files" and isinstance(a, dict) and set(a) == {"keyword"}:
            a = {}
        if (
            not isinstance(a, dict)
            or set(a) - spec["properties"].keys()
            or set(spec["required"]) - set(a)
        ):
            raise Problem("参数与工具声明不匹配，请按要求提供 " + ", ".join(spec["required"]))
        for k, v in a.items():
            if spec["properties"][k]["type"] == "integer":
                if type(v) is not int:
                    raise Problem(k + " 需要整数。")
                num(v, 1 if k == "start" else 0, 6 if k == "done" else 500000)
            else:
                text(v, 50000, required=k != "new", strip=False)
        if name == "list_files":

            def listing(_):
                all_docs = self.documents()
                docs = []
                for d in all_docs[:32]:
                    excerpt = " ".join(self.observe(self.store.doc(d["id"]))["body"][:125].split())[:92]
                    docs.append(
                        {
                            "name": d["name"],
                            "kind": d["kind"],
                            "version": d["version"],
                            "start": excerpt,
                        }
                    )
                return {
                    "count": len(all_docs),
                    "files": docs,
                    "next": "按原文件名调用 read_file 获取全文；若文件较多请用 search_files 搜索正文。",
                }

            return Action("浏览资料库", listing)
        if name == "search_files":
            query = text(a["query"], 100)

            def search(_):
                hits = []
                for d in self.documents():
                    doc = self.store.doc(d["id"])
                    matches = 0
                    for i, line in enumerate(doc["body"].splitlines(), 1):
                        pos = line.casefold().find(query.casefold())
                        if pos < 0 and not (i == 1 and query.casefold() in doc["name"].casefold()):
                            continue
                        self.observe(doc)
                        hits.append(
                            {
                                "name": doc["name"],
                                "kind": doc["kind"],
                                "version": doc["version"],
                                "line": i,
                                "excerpt": line[max(0, pos - 80) : pos + 160],
                            }
                        )
                        matches += 1
                        if matches >= 3 or len(hits) >= 15:
                            break
                    if len(hits) >= 15:
                        break
                out = {"keyword": query, "matches": hits, "limit": 15}
                if not hits:
                    out["available_files"] = [d["name"] for d in self.documents()[:24]]
                    out["next"] = "请选择相关文件直接 read_file 或换用更短的正文关键词。"
                return out

            return Action("查找「" + query + "」", search)
        if name == "read_file":
            d = self.find(a["name"])
            return Action(
                "阅读 " + d["name"],
                lambda _: snippet(
                    d, num(a.get("start", 1), 1, 500000), num(a.get("offset", 0), 0, 500000)
                ),
            )
        if name == "check_file":
            d = self.find(a["name"])
            return Action("检查 " + d["name"], lambda _: verify_file(d["name"], d["body"]))
        if name == "csv_summary":
            d = self.find(a["name"])
            col = text(a["column"], 140)
            return Action("统计「" + col + "」", lambda _: csv_stats(d, col))
        if name == "calculate":
            expr = text(a["expression"], 250)
            return Action("计算 " + expr[:65], lambda _: calculate(expr))
        if name == "price_quote":
            return Action("核算单价、期数与额外费用", lambda _: quote_price(**a))
        if name == "update_plan":
            raw = text(a["steps"], 950).replace("\\n", "\n")
            chunks = raw.splitlines()
            if len(chunks) < 2:
                chunks = re.split(r"[\u003b；]|(?<!\d)(?=\d+[.、）)]\s*[^\d])", raw)
            parts = [
                re.sub(r"^\d+[.、）)]\s*", "", p.strip(" -•\t"))[:120]
                for p in chunks
                if p.strip(" -•\t")
            ]
            if not 2 <= len(parts) <= 6:
                raise Problem("计划应有 2 至 6 项，每行一项。")
            done = num(a["done"], 0, len(parts))
            return Action("更新任务计划", lambda _: {"steps": parts, "done": done})
        if name in ("write_file", "edit_file"):
            filename = file_name(a["name"])
            prev = self.find(filename) if name == "edit_file" else self.store.find(filename)
            if prev and name == "edit_file":
                filename = prev["name"]
            version = 0
            before = ""
            if name == "edit_file":
                if not prev or prev["kind"] != "artifact":
                    raise Problem("只能修改成果。资料库原件只读，请用另一个文件名创建成果。")
                version = prev["version"]
                before = prev["body"]
                old = text(a["old"], 50000, strip=False)
                if before.count(old) != 1:
                    raise Problem("原文片段必须恰好匹配一次，请重新阅读后提供准确片段。")
                body = before.replace(old, text(a["new"], 50000, False, False), 1)
                if body == before:
                    raise Problem("内容没有变化。")
            else:
                if prev:
                    raise Problem("已有同名文件。如需修改成果请用 edit_file，或选择新文件名。")
                body = a["body"]
            body = text(body, 100000, strip=False)
            diff = ""
            if version:
                diff = "\n".join(
                    difflib.unified_diff(
                        before.splitlines(),
                        body.splitlines(),
                        fromfile=f"v{version}",
                        tofile=f"v{version + 1}",
                        lineterm="",
                        n=3,
                    )
                )[:24000]

            def write(response):
                approved_body = text(response.get("body", body), 100000, strip=False)
                check = verify_file(filename, approved_body)
                if not check["ok"]:
                    raise Problem("未写入。" + check.get("error", "文件检查失败。"))
                doc = self.store.write(
                    filename,
                    approved_body,
                    expected=version,
                    source=self.run_id,
                    operation=response.get("operation"),
                )
                if self.scope is not None:
                    self.scope.add(doc["id"])
                disk = self.store.read_back(doc)
                checked = verify_file(filename, disk)
                return {
                    "saved": True,
                    "file_id": doc["id"],
                    "name": filename,
                    "version": doc["version"],
                    "adjusted_by_user": approved_body != body,
                    "verification": checked,
                }

            return Action(
                ("修改 " if version else "创建 ") + filename,
                write,
                {"type": "file", "name": filename, "body": body, "diff": diff, "version": version},
            )
        if name == "remember":
            k, v = text(a["name"], 50), text(a["value"], 450)

            def save(reply):
                m = self.store.remember(k, reply.get("body", v))
                return {"saved": True, "name": m["name"], "value": m["value"]}

            return Action("记住偏好「" + k + "」", save, {"type": "memory", "name": k, "body": v})
        if name == "read_url":
            u, host = page_url(a["url"])
            return Action(
                "读取 " + host, lambda _: fetch_url(u.geturl()), {"type": "url", "body": u.geturl()}
            )
        if name == "ask_user":
            question = text(a["question"], 420)
            return Action(
                "补充信息",
                lambda response: {"answer": text(response.get("body", ""), 3000)},
                {"type": "question", "body": question},
            )
        raise Problem("未登记的工具。")
