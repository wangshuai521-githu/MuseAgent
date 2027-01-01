"""Local application data, revisions, and per-user credential protection."""

from __future__ import annotations

import base64
import ctypes
import hashlib
import io
import json
import os
import re
import sqlite3
import sys
import threading
import time
import unicodedata
import uuid
import xml.etree.ElementTree as ET
import zipfile
from contextlib import contextmanager
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "vendor"))
TEXT_FORMATS = "txt md markdown csv tsv json jsonl yaml yml xml html htm py js jsx css ts tsx sql toml log rst tex go rs java c h cpp vue svelte ini".split()
IMPORT_FORMATS = TEXT_FORMATS + ["pdf", "docx"]
MAX_SOURCE = 12 * 1024 * 1024
MAX_TEXT = 500_000


class Problem(Exception):
    """An error that is safe to present in the UI."""


def uid():
    return uuid.uuid4().hex[:20]


def now():
    return int(time.time() * 1000)


def stamp():
    return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z")


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def content_hash(body):
    return hashlib.sha256(body.encode("utf8")).hexdigest()


def source_stamp(doc):
    """Bind the normalized text actually read, never the original upload bytes."""
    return {**{k: doc[k] for k in ("id", "name", "version", "kind")},
            "sha256": content_hash(doc["body"])}


def text(value, limit=1000, required=True, strip=True):
    if not isinstance(value, str):
        raise Problem("需要文本内容。")
    if strip:
        value = value.strip()
    if required and not value.strip():
        raise Problem("内容不能为空。")
    if len(value) > limit or "\0" in value or any(0xD800 <= ord(c) <= 0xDFFF for c in value):
        raise Problem(f"内容包含无效字符或超出 {limit:,} 字。")
    return value


def file_name(value, importing=False):
    value = unicodedata.normalize("NFC", text(value, 140))
    ext = value.rpartition(".")[-1].lower()
    if (
        re.search(r'[\x00-\x1f<>:"/\\|?*\u202A-\u202E\u2066-\u2069]', value)
        or value.startswith(".")
        or value.endswith((" ", "."))
        or re.fullmatch(r"(?i:CON|NUL|PRN|AUX|COM[1-9]|LPT[1-9])", value.split(".")[0].rstrip())
        or "." not in value
        or ext not in (IMPORT_FORMATS if importing else TEXT_FORMATS)
    ):
        raise Problem("请使用带扩展名的普通文件名，如「方案.md」。不支持路径或此文件类型。")
    return value


def extract_document(name, raw):
    if not raw or len(raw) > MAX_SOURCE:
        raise Problem("请导入非空文件，每个文件最多 12 MB。")
    ext = name.rsplit(".", 1)[-1].lower()
    try:
        if ext == "docx":
            with zipfile.ZipFile(io.BytesIO(raw)) as docx:
                info = docx.getinfo("word/document.xml")
                if info.file_size > 25_000_000:
                    raise Problem("文档解压后过大，请拆分后导入。")
                xml = docx.read(info)
                if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:
                    raise Problem("此文档包含不支持的 XML 定义。")
                doc = ET.fromstring(xml)
            ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            body = "\n".join(
                "".join(t.text or "" for t in p.iter(ns + "t")) for p in doc.iter(ns + "p")
            )
        elif ext == "pdf":
            from pypdf import PdfReader

            doc = PdfReader(io.BytesIO(raw))
            if doc.is_encrypted or len(doc.pages) > 150:
                raise Problem("暂不支持加密 PDF 或超过 150 页的 PDF。")
            pages = []
            total = 0
            for i, page in enumerate(doc.pages, 1):
                chunk = (page.extract_text() or "").strip()
                if chunk:
                    pages.append(f"第 {i} 页\n{chunk}")
                total += len(chunk)
                if total > MAX_TEXT:
                    raise Problem("文件文字量过大，请拆分后导入。")
            body = "\n\n".join(pages)
        else:
            try:
                body = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                body = raw.decode("gb18030")
    except Problem:
        raise
    except Exception as exc:
        raise Problem("读取失败，请确认文件是有效的文本、DOCX 或带文字层的 PDF。") from exc
    if not body.strip():
        raise Problem("没有可提取的文字。扫描件请先进行文字识别。")
    return text(body.replace("\r\n", "\n"), MAX_TEXT, strip=False)


def dpapi(data, decrypt=False):
    """Windows DPAPI, current user scope, UI forbidden."""
    if os.name != "nt":
        raise Problem("此平台请通过环境变量提供密钥。")

    class Blob(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]

    buf = ctypes.create_string_buffer(data)
    src = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    dst = Blob()
    fn = (
        ctypes.windll.crypt32.CryptUnprotectData
        if decrypt
        else ctypes.windll.crypt32.CryptProtectData
    )
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):
        raise Problem("Windows 无法读取或保存此密钥，请在当前账户中重新输入。")
    try:
        return ctypes.string_at(dst.data, dst.length)
    finally:
        ctypes.windll.kernel32.LocalFree(dst.data)


def protect(key):
    return base64.b64encode(dpapi(key.encode())).decode()


def unprotect(encoded):
    return dpapi(base64.b64decode(encoded), decrypt=True).decode()


class Store:
    def __init__(self, home, sample_dir=None):
        self.home = Path(home).resolve()
        self.home.mkdir(exist_ok=True, parents=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(
            self.home / "muse.sqlite3", check_same_thread=False, timeout=12, isolation_level=None
        )
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
           PRAGMA journal_mode=WAL;
           PRAGMA busy_timeout=10000;
           CREATE TABLE IF NOT EXISTS objects(
             kind TEXT, id TEXT, parent TEXT, updated INTEGER, value TEXT,
             PRIMARY KEY(kind,id));
           CREATE INDEX IF NOT EXISTS group_view ON objects(kind,parent,updated);
           CREATE TABLE IF NOT EXISTS docs(
             id TEXT PRIMARY KEY, name TEXT, norm TEXT UNIQUE, kind TEXT, version INTEGER,
             updated INTEGER, body TEXT, source TEXT);
           CREATE TABLE IF NOT EXISTS revisions(
             doc TEXT, version INTEGER, updated INTEGER, body TEXT,
             PRIMARY KEY(doc,version));
        """)
        # Only reconcile files already installed on disk. Never execute a pending request on startup.
        for record in self.items("operation"):
            if record["status"] == "prepared":
                self._reconcile(record)
        if sample_dir and not self.get("meta", "samples"):
            for path in sorted(Path(sample_dir).glob("*.md")):
                if not self.find(path.name):
                    self.write(
                        path.name, path.read_text(encoding="utf8"), kind="sample", source="虚构示例"
                    )
            self.put("meta", {"id": "samples", "ready": True})

    @contextmanager
    def transaction(self):
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield
                self.db.execute("COMMIT")
            except BaseException:
                self.db.execute("ROLLBACK")
                raise

    def close(self):
        with self.lock:
            self.db.close()

    def get(self, kind, key):
        with self.lock:
            row = self.db.execute(
                "SELECT value FROM objects WHERE kind=? AND id=?", (kind, key)
            ).fetchone()
            return json.loads(row[0]) if row else None

    def put(self, kind, data, parent=""):
        with self.lock:
            self.db.execute(
                "INSERT OR REPLACE INTO objects VALUES(?,?,?,?,?)",
                (kind, data["id"], parent, now(), compact(data)),
            )

    def items(self, kind, parent=None):
        query = "SELECT value FROM objects WHERE kind=?"
        params = [kind]
        if parent is not None:
            query += " AND parent=?"
            params.append(parent)
        with self.lock:
            return [
                json.loads(row[0])
                for row in self.db.execute(query + " ORDER BY updated DESC, rowid DESC", params)
            ]

    def remove(self, kind, key):
        with self.lock:
            self.db.execute("DELETE FROM objects WHERE kind=? AND id=?", (kind, key))

    def remove_thread(self, key):
        with self.transaction():
            for run in self.items("run", key):
                self.db.execute(
                    "DELETE FROM objects WHERE kind='operation' AND parent=?",
                    (run.get("root", run["id"]),),
                )
            self.db.execute(
                "DELETE FROM objects WHERE (kind='thread' AND id=?) OR (kind='run' AND parent=?)",
                (key, key),
            )

    def documents(self):
        with self.lock:
            return [
                dict(row)
                for row in self.db.execute(
                    "SELECT id,name,kind,version,updated,length(body) AS size,source FROM docs ORDER BY updated DESC,name"
                )
            ]

    def find(self, name):
        with self.lock:
            row = self.db.execute(
                "SELECT * FROM docs WHERE norm=?", (name.strip().casefold(),)
            ).fetchone()
            return dict(row) if row else None

    def doc(self, key, version=None):
        with self.lock:
            row = self.db.execute("SELECT * FROM docs WHERE id=?", (key,)).fetchone()
            if not row:
                raise Problem("找不到这份资料，可能已被移除。")
            doc = dict(row)
            if version is not None and version != doc["version"]:
                old = self.db.execute(
                    "SELECT body,updated FROM revisions WHERE doc=? AND version=?", (key, version)
                ).fetchone()
                if not old:
                    raise Problem("该版本不存在。")
                doc.update(body=old["body"], version=version, updated=old["updated"])
            return doc

    def path(self, doc):
        return self.home / "artifacts" / doc["id"] / doc["name"]

    def read_back(self, doc):
        """Require the same version, content and physical file, not just a successful write."""
        with self.lock:
            current = self.doc(doc["id"])
            path = self.path(current)
            if (
                current["kind"] != "artifact"
                or current["version"] != doc["version"]
                or current["name"] != doc["name"]
                or path.is_symlink()
                or not path.resolve().is_relative_to(self.home)
                or not path.is_file()
                or path.stat().st_size != len(current["body"].encode("utf8"))
                or path.read_bytes() != current["body"].encode("utf8")
            ):
                raise Problem(
                    "文件版本或磁盘内容已变化，无法确认交付，请核对「" + doc["name"] + "」。"
                )
            return current["body"]

    def _reconcile(self, op):
        """After a crash between os.replace and COMMIT, adopt matching bytes without writing them again."""
        with self.transaction():
            path = self.path({"id": op["doc"], "name": op["name"]})
            try:
                old = self.find(op["name"])
                if path.is_symlink() or not path.resolve().is_relative_to(self.home):
                    raise Problem("成果路径已变化。")
                if old and (old["id"] != op["doc"] or old["kind"] != "artifact"):
                    raise Problem("同名文件已更新。")
                raw = (
                    path.read_bytes()
                    if path.is_file() and path.stat().st_size <= MAX_TEXT * 4
                    else None
                )
                if (
                    old and old["version"] == op["expected"] and raw == old["body"].encode("utf8")
                ) or (not old and not op["expected"] and not path.exists()):
                    op["status"] = (
                        "aborted"  # Did not reach the filesystem. Requires a new approval.
                    )
                elif raw is None or hashlib.sha256(raw).hexdigest() != op["sha256"]:
                    raise Problem("文件与批准版本的内容不同。")
                else:
                    if (
                        old
                        and old["version"] == op["version"]
                        and raw == old["body"].encode("utf8")
                    ):
                        pass
                    elif (old["version"] if old else 0) == op["expected"]:
                        self._record_doc(
                            op["doc"], op["name"], raw.decode("utf8"), "artifact", old, op["run"]
                        )
                    else:
                        raise Problem("成果版本冲突。")
                    op.update(status="committed", recovered=True)
            except (Problem, OSError, UnicodeError, sqlite3.IntegrityError):
                op["status"] = "conflict"
            # Remove only an application-owned staging file with the exact operation id.
            if re.fullmatch(r"[a-f0-9]{20}", op["id"]):
                staging = path.with_name("." + op["id"] + ".part")
                if staging.resolve().is_relative_to(self.home) and not staging.is_symlink():
                    try:
                        staging.unlink(missing_ok=True)
                    except OSError:
                        pass
            self.put("operation", op, op["root"])
        return op

    def receipts(self, root):
        with self.lock:
            return [
                self._reconcile(op) if op["status"] == "prepared" else op
                for op in self.items("operation", root)
            ]

    def _record_doc(self, key, name, body, kind, old, source):
        expected = old["version"] if old else 0
        if old:
            self.db.execute(
                "INSERT INTO revisions VALUES(?,?,?,?)",
                (key, expected, old["updated"], old["body"]),
            )
        self.db.execute(
            "INSERT OR REPLACE INTO docs VALUES(?,?,?,?,?,?,?,?)",
            (key, name, name.casefold(), kind, expected + 1, now(), body, source),
        )
        return self.doc(key)

    def check_inputs(self, stamps):
        """Check approval dependencies under the same lock used by import and removal."""
        with self.lock:
            for stamp in stamps:
                try:
                    doc = self.doc(stamp["id"])
                except Problem:
                    raise Problem("审批依据已被移除，请重新选择原件并发起任务。") from None
                if doc["kind"] not in ("file", "sample") or source_stamp(doc) != stamp:
                    raise Problem("审批依据已变化，请重新选择原件并发起任务。")

    def write(self, name, body, kind="artifact", expected=0, source="", operation=None):
        name = file_name(name, importing=kind != "artifact")
        body = text(body, MAX_TEXT, strip=False)
        with self.lock:
            old = self.find(name)
            if operation:
                self.check_inputs(operation.get("inputs", []))
                if "approved_sha256" in operation and operation["approved_sha256"] != content_hash(body):
                    raise Problem("写入正文与审批稿不一致，已停止保存。")
                for rec in self.receipts(operation["root"]):
                    if rec["name"].casefold() == name.casefold() and rec["status"] != "aborted":
                        raise Problem("本任务已处理过此文件，请核对原版本，未重复写入。")
            if old and (old["kind"] != "artifact" or kind != "artifact"):
                raise Problem("已有同名资料。原资料只读，请另取文件名。")
            if expected != (old["version"] if old else 0):
                raise Problem("已有同名文件或文件版本已更新，请重新读取后再修改。")
            key = old["id"] if old else uid()
            if kind == "artifact":
                path = self.path({"id": key, "name": name})
                path.parent.mkdir(parents=True, exist_ok=True)
                if not path.resolve().is_relative_to(self.home.resolve()) or path.is_symlink():
                    raise Problem("成果位置不可用。")
                if path.exists() and (not old or path.read_bytes() != old["body"].encode("utf8")):
                    raise Problem("检测到应用外修改，已保留原文件。请另存新文件。")
            if operation:
                # Persist the approval and target hash before the external effect, with no secret or draft body.
                op = dict(
                    operation,
                    name=name,
                    doc=key,
                    version=expected + 1,
                    expected=expected,
                    run=source,
                    status="prepared",
                    sha256=content_hash(body),
                )
                self.put("operation", op, op["root"])
            with self.transaction():
                # Check again under SQLite's write lock before changing the filesystem.
                if operation:
                    self.check_inputs(operation.get("inputs", []))
                doc = self._record_doc(key, name, body, kind, old, source)
                if kind != "artifact":
                    return doc
                tmp = path.with_name(f".{op['id'] if operation else uid()}.part")
                try:
                    with tmp.open("xb") as stream:
                        stream.write(body.encode("utf8"))
                        stream.flush()
                        os.fsync(stream.fileno())
                    os.replace(tmp, path)
                finally:
                    tmp.unlink(missing_ok=True)
                if operation:
                    op.update(status="committed")
                    self.put("operation", op, op["root"])
                return doc

    def import_doc(self, name, raw):
        name = file_name(name, importing=True)
        body = extract_document(name, raw)
        with self.lock:
            stem, dot, ext = name.rpartition(".")
            n = 1
            while self.find(name):
                if self.find(name)["body"] == body:
                    return self.find(name)
                n += 1
                name = f"{stem[:126]} ({n}){dot}{ext}"
            return self.write(name, body, kind="file", source="本地导入")

    def remove_input(self, key):
        with self.lock:
            self.db.execute("DELETE FROM docs WHERE id=? AND kind<>'artifact'", (key,))

    def remember(self, name, value):
        name = text(name, 50)
        value = text(value, 450)
        with self.lock:
            rows = self.items("memory")
            prior = next((m for m in rows if m["name"].casefold() == name.casefold()), None)
            if not prior and len(rows) >= 30:
                raise Problem("已保存 30 条记忆。请先清理不再需要的条目。")
            entry = {
                "id": prior["id"] if prior else uid(),
                "name": name,
                "value": value,
                "updated": now(),
            }
            self.put("memory", entry)
            return entry
