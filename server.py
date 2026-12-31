"""Loopback HTTP API for Muse. All state-changing operations require a same-origin session token."""

from __future__ import annotations

import base64
import json
import os
import secrets
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from models import Transport, model_name
from prompts import MODES, ROLES, layers
from version import VERSION
from storage import (
    IMPORT_FORMATS,
    MAX_SOURCE,
    ROOT,
    Problem,
    compact,
    file_name,
    text,
    uid,
)


class WebServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32
    allow_reuse_address = False

    def __init__(self, manager, port=0):
        super().__init__(("127.0.0.1", port), Handler)
        self.manager = manager
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = "http://" + self.host
        self.session = secrets.token_urlsafe(32)
        self.web = (ROOT / "web").resolve()
        self.last = time.monotonic()
        self.closing = False

    def service_actions(self):
        if time.monotonic() - self.last > 7200 and not self.manager.jobs and not self.closing:
            self.closing = True
            threading.Thread(target=self.shutdown, daemon=True).start()
        self.manager.local.unload_idle()


class Handler(BaseHTTPRequestHandler):
    server_version = "MuseDesk"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        self.connection.settimeout(50)

    def log_message(self, *args):
        return

    def write(self, raw, status=200, mime="application/json; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "connect-src 'self'; img-src 'self' data:; media-src 'none'; object-src 'none'; "
            "base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(raw)

    def json(self, data, status=200):
        self.write(compact(data).encode("utf8"), status)

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def dispatch(self, method):
        try:
            if (
                self.headers.get("Host") != self.server.host
                or self.headers.get("Origin", self.server.origin) != self.server.origin
            ):
                self.close_connection = True
                return self.json({"error": "仅允许本机应用访问。"}, 403)
            u = urlsplit(self.path)
            path = u.path
            if method == "GET" and path == "/alive":
                return self.json({
                    "app": "MuseDesk", "version": VERSION, "pid": os.getpid(),
                    "local_model_installed": self.server.manager.local.ready(),
                    "local_model_running": self.server.manager.local.alive(),
                })
            if not path.startswith("/api/"):
                if method != "GET":
                    self.close_connection = True
                    return self.json({"error": "请求无效。"}, 405)
                return self.serve_asset(path)
            if not secrets.compare_digest(self.headers.get("X-Muse", ""), self.server.session):
                self.close_connection = True
                return self.json({"error": "连接已更新，请刷新页面。"}, 403)
            self.server.last = time.monotonic()
            if method == "GET":
                params = {k: v[0] for k, v in parse_qs(u.query).items()}
                result = self.read(path[5:], params)
            else:
                n = int(self.headers.get("Content-Length", "0"))
                max_size = MAX_SOURCE * 4 // 3 + 4096 if path == "/api/import" else 700000
                if (
                    not 1 <= n <= max_size
                    or self.headers.get_content_type() != "application/json"
                    or self.headers.get("Transfer-Encoding")
                ):
                    self.close_connection = True
                    return self.json({"error": "请求格式不正确或内容过大。"}, 400)
                data = json.loads(self.rfile.read(n))
                if not isinstance(data, dict):
                    raise Problem("请求格式无效。")
                result = self.change(path[5:], data)
            self.json(result)
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except Problem as exc:
            self.json({"error": str(exc)}, 400)
        except (ValueError, KeyError, TypeError, RecursionError):
            self.json({"error": "请检查输入内容。"}, 400)
        except Exception as exc:
            print(
                "Request error",
                type(exc).__name__,
                [(x.name, x.lineno) for x in traceback.extract_tb(exc.__traceback__)][-4:],
            )
            self.json({"error": "本地服务暂时无法处理此操作，请重试。"}, 500)

    def serve_asset(self, path):
        if path in ("/", "/index.html"):
            self.server.last = time.monotonic()
            raw = (self.server.web / "index.html").read_text(encoding="utf8")
            return self.write(
                raw.replace("__SESSION__", self.server.session).encode(),
                mime="text/html; charset=utf-8",
            )
        target = (self.server.web / path.strip("/")).resolve()
        if (
            not target.is_relative_to(self.server.web)
            or not target.is_file()
            or target.suffix not in (".js", ".css", ".svg", ".woff2", ".png", ".webp")
        ):
            return self.json({"error": "未找到内容。"}, 404)
        mime = {
            ".js": "text/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".svg": "image/svg+xml",
            ".woff2": "font/woff2",
            ".png": "image/png",
            ".webp": "image/webp",
        }[target.suffix]
        self.write(target.read_bytes(), mime=mime)

    def read(self, route, q):
        manager = self.server.manager
        store = manager.store
        if route == "bootstrap":
            return {
                "version": VERSION,
                "settings": manager.settings.public(),
                "threads": manager.overview(),
                "docs": store.documents(),
                "memory": store.items("memory"),
                "roles": ROLES,
                "modes": MODES,
                "formats": IMPORT_FORMATS,
            }
        if route == "threads":
            return manager.overview()
        if route == "history":
            return {"thread": manager.thread(q["id"]), "runs": manager.history(q["id"])}
        if route == "run":
            return manager.run(q["id"], int(q["after"]) if "after" in q else None)
        if route == "docs":
            return store.documents()
        if route == "doc":
            doc = store.doc(q["id"], int(q["version"]) if "version" in q else None)
            doc["latest"] = store.doc(q["id"])["version"]
            doc.pop("norm", None)
            return doc
        if route == "memory":
            return store.items("memory")
        if route == "presets":
            return store.items("preset")
        if route == "settings":
            return manager.settings.public()
        raise Problem("未知请求。")

    def change(self, route, data):
        manager = self.server.manager
        store = manager.store
        if route == "run":
            return manager.start(data)
        if route == "purchase-example":
            name = "示例采购.csv"
            body = (ROOT / "samples" / name).read_text(encoding="utf8")
            with store.lock:
                doc = store.find(name)
                if doc and (doc["kind"] != "sample" or doc["body"] != body):
                    raise Problem("同名资料已存在，请选择现有表格或将同名文件另存后再试。")
                if not doc:
                    doc = store.write(name, body, kind="sample", source="虚构采购示例")
            return {"id": doc["id"]}
        if route == "control":
            return manager.control(data["run"], data)
        if route == "thread":
            return manager.configure_thread(data)
        if route == "delete-thread":
            manager.delete_thread(data["id"])
            return {"ok": True}
        if route == "settings":
            return manager.settings.save(
                data.get("config", {}), data.get("key", ""), data.get("clear") is True
            )
        if route == "prompt":
            cfg = manager.settings.config(data.get("config", {}))
            cfg["only_attached"] = bool(data.get("only_attached"))
            role = data.get("role", cfg["role"])
            if role not in ROLES:
                raise Problem("请选择可用的角色。")
            t = {"role": role, "instructions": text(data.get("instructions", ""), 4000, False)}
            return layers(cfg, t, store.items("memory"))
        if route == "preset":
            name = text(data["name"], 42)
            body = text(data["body"], 4000)
            role = data.get("role", "general")
            if role not in ROLES:
                raise Problem("该角色不存在。")
            with store.lock:
                existing = store.items("preset")
                if len(existing) >= 40:
                    raise Problem("最多保存 40 个常用指令。")
                if any(p["name"].casefold() == name.casefold() for p in existing):
                    raise Problem("已有同名指令，请换一个名称。")
                row = {"id": uid(), "name": name, "body": body, "role": role}
                store.put("preset", row)
            return row
        if route == "delete-preset":
            store.remove("preset", data["id"])
            return {"ok": True}
        if route == "test":
            cfg = manager.settings.config(data.get("config", {}))
            key = manager.settings.key(cfg, data.get("key", ""))
            t = time.monotonic()
            ans, usage = Transport(manager.local).complete(
                cfg,
                key,
                [{"role": "user", "content": "请只回答 OK"}],
                [],
                lambda s: None,
                lambda s: None,
                lambda: False,
                testing=True,
            )
            return {"ok": True, "model": model_name(cfg), "ms": round(1000 * (time.monotonic() - t))}
        if route == "import":
            name = file_name(data["name"], importing=True)
            raw = base64.b64decode(data["data"], validate=True)
            doc = store.import_doc(name, raw)
            return {"id": doc["id"], "name": doc["name"]}
        if route == "note":
            name = file_name(data["name"])
            doc = store.write(name, data["body"], kind="file", source="手动添加")
            return {"id": doc["id"], "name": doc["name"]}
        if route == "manual-save":
            name = file_name(data["name"])
            expected = 0
            if data.get("id"):
                old = store.doc(data["id"])
                if old["kind"] != "artifact" or old["name"] != name:
                    raise Problem("仅允许编辑成果文件。")
                expected = int(data.get("version", -1))
            doc = store.write(name, data["body"], expected=expected, source="手动保存")
            return {"id": doc["id"], "name": doc["name"], "version": doc["version"]}
        if route == "remove-doc":
            doc = store.doc(data["id"])
            if doc["kind"] == "artifact":
                raise Problem("成果保留在版本库中。")
            store.remove_input(data["id"])
            return {"ok": True}
        if route == "restore":
            old = store.doc(data["id"], int(data["version"]))
            if old["kind"] != "artifact":
                raise Problem("只支持还原成果文件。")
            doc = store.write(old["name"], old["body"], expected=int(data["latest"]), source="手动还原")
            return {"id": doc["id"], "version": doc["version"]}
        if route == "reveal":
            doc = store.doc(data["id"])
            file = store.path(doc)
            if (
                doc["kind"] != "artifact"
                or not file.is_file()
                or not file.resolve().is_relative_to(store.home)
            ):
                raise Problem("找不到本地成果文件。")
            if os.name != "nt":
                raise Problem("此功能需要 Windows 资源管理器。")
            os.startfile(str(file.parent))
            return {"ok": True}
        if route == "memory":
            return store.remember(data["name"], data["value"])
        if route == "forget":
            store.remove("memory", data["id"])
            return {"ok": True}
        if route == "shutdown":
            if manager.jobs:
                raise Problem("仍有任务在运行，请先停止或完成任务。")
            self.server.closing = True
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return {"ok": True}
        raise Problem("未知操作。")
