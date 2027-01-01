"""Local CPU inference, DeepSeek and compatible Chat Completions services."""

from __future__ import annotations

import http.client
import json
import os
import re
import secrets
import socket
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from install_local import ENGINE, M_SIZE, MODEL
from storage import Problem, compact, protect, text, uid, unprotect
from version import VERSION

DEFAULT = {
    "id": "settings",
    "provider": "local",
    "deepseek_model": "deepseek-flash",
    "deepseek_effort": "high",
    "custom_url": "http://127.0.0.1:11434/v1",
    "custom_model": "",
    "local_think": False,
    "max_steps": 12,
    "sources_only": False,
    "max_seconds": 0,
    "max_tokens": 0,
    "input_price": 0,
    "output_price": 0,
    "max_cost_fen": 0,
    "memory": True,
    "web": False,
    "system": "",
    "role": "general",
    "mode": "agent",
}
PROVIDERS = {"local": "本地 Qwen", "deepseek": "DeepSeek", "custom": "兼容接口"}


class Stopped(Exception):
    pass


class Temporary(Problem):
    pass


class ThinkingLimit(Problem):
    pass


def check_url(value):
    try:
        u = urlsplit(value)
        _ = u.port
        if (
            u.scheme != "https"
            and not (u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1", "::1"))
        ) or (
            not u.hostname
            or u.username is not None
            or u.password is not None
            or u.query
            or u.fragment
            or re.search(r"[\s\\\x00-\x1f]", value)
        ):
            raise ValueError
        u.hostname.encode("idna")
        u.path.encode("ascii")
    except (ValueError, UnicodeError) as exc:
        raise Problem("请输入 HTTPS 服务地址，或本机的 HTTP 服务地址，末尾可含 /v1。") from exc
    return value.rstrip("/").removesuffix("/chat/completions")


def check_key(value):
    value = text(value, 2048, required=False)
    if value and not re.fullmatch(r"[\x21-\x7e]+", value):
        raise Problem("密钥应是无空格的英文字符，请重新粘贴。")
    return value


def model_name(cfg):
    if cfg["provider"] == "local":
        return "Qwen3.5-2B"
    return cfg[cfg["provider"] + "_model"]


class Settings:
    def __init__(self, store):
        self.store = store

    def config(self, changes=None):
        cfg = {**DEFAULT, **(self.store.get("config", "settings") or {})}
        if changes is None:
            return cfg
        if not isinstance(changes, dict):
            raise Problem("设置格式无效。")
        for k, v in changes.items():
            if k not in DEFAULT or k == "id":
                continue
            if type(v) != type(DEFAULT[k]):
                raise Problem("请检查设置类型。")
            if isinstance(v, str):
                v = text(v, 7000 if k == "system" else 400, required=False)
            cfg[k] = v
        if (
            cfg["provider"] not in PROVIDERS
            or cfg["deepseek_effort"] not in ("off", "low", "high", "max")
            or cfg["deepseek_model"] not in ("deepseek-flash", "deepseek-v4-pro")
            or cfg["role"] not in ("general", "research", "writer", "code")
            or cfg["mode"] not in ("agent", "plan", "read", "chat")
            or not 3 <= cfg["max_steps"] <= 30
            or not 0 <= cfg["max_seconds"] <= 86400
            or not 0 <= cfg["max_tokens"] <= 10_000_000
            or not all(
                0 <= cfg[key] <= 100_000_000
                for key in ("input_price", "output_price", "max_cost_fen")
            )
            or (
                cfg["provider"] != "local"
                and cfg["max_cost_fen"]
                and not (cfg["input_price"] and cfg["output_price"])
            )
        ):
            raise Problem("请检查模型、角色、轮数和预算。使用费用上限时需填写输入和输出单价。")
        cfg["custom_url"] = check_url(cfg["custom_url"])
        if cfg["provider"] == "custom" and not cfg["custom_model"]:
            raise Problem("请填写模型名。")
        return cfg

    def key_source(self, cfg, name):
        host = cfg["custom_url"] if name == "custom" else "https://api.deepseek.com"
        entry = self.store.get("secret", name)
        if entry and entry["host"] == host:
            return ("saved", entry["protected"])
        if name == "deepseek" and os.environ.get("DEEPSEEK_API_KEY", "").strip():
            return ("environment", os.environ["DEEPSEEK_API_KEY"].strip())
        if name == "custom" and os.environ.get("MUSE_BASE_URL", "").rstrip("/") == host:
            return ("environment", os.getenv("MUSE_API_KEY", "").strip())
        return ("", "")

    def key(self, cfg, override=""):
        provider = cfg["provider"]
        if provider == "local":
            return ""
        if override:
            return check_key(override)
        kind, val = self.key_source(cfg, provider)
        result = unprotect(val) if kind == "saved" else val
        if provider == "deepseek" and not result:
            raise Problem("请在模型设置中填写 DeepSeek API 密钥，再测试连接。")
        return check_key(result)

    def public(self):
        cfg = self.config()
        return {
            **cfg,
            "keys": {k: self.key_source(cfg, k)[0] for k in ("deepseek", "custom")},
            "local_ready": Local.ready(),
            "model": model_name(cfg),
        }

    def save(self, changes, key="", clear=False):
        cfg = self.config(changes)
        name = cfg["provider"]
        with self.store.transaction():
            if name in ("deepseek", "custom"):
                if clear:
                    self.store.remove("secret", name)
                elif key:
                    host = cfg["custom_url"] if name == "custom" else "https://api.deepseek.com"
                    self.store.put(
                        "secret", {"id": name, "host": host, "protected": protect(check_key(key))}
                    )
            self.store.put("config", cfg)
        return self.public()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Local:
    """A private llama.cpp server, loaded lazily and stopped with its parent."""

    def __init__(self, home):
        self.home = Path(home)
        self.port = None
        self.proc = None
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.RLock()
        self.slot = threading.Semaphore(1)
        self.last = time.monotonic()

    @staticmethod
    def ready():
        return ENGINE.is_file() and MODEL.is_file() and MODEL.stat().st_size == M_SIZE

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def stop(self):
        with self.lock:
            if self.alive():
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
            self.proc = None

    def unload_idle(self):
        if self.alive() and time.monotonic() - self.last > 600 and self.slot.acquire(False):
            try:
                if time.monotonic() - self.last > 600:
                    self.stop()
            finally:
                self.slot.release()

    def ensure(self, cancelled):
        with self.lock:
            if not self.ready():
                raise Problem(
                    "缺少本地模型。请双击「安装本地模型.cmd」，或在设置中选择已配置的模型。"
                )
            if not self.alive():
                self.port = free_port()
                cmd = [
                    str(ENGINE),
                    "-m",
                    str(MODEL),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(self.port),
                    "--offline",
                    "--no-ui",
                    "--alias",
                    "Qwen3.5-2B",
                    "--jinja",
                    "-np",
                    "1",
                    "-c",
                    "24576",
                    "--threads",
                    str(max(2, min(6, (os.cpu_count() or 8) // 2))),
                    "--cache-ram",
                    "192",
                    "--api-key",
                    self.token,
                    "--reasoning-format",
                    "deepseek",
                    "--reasoning-budget",
                    "640",
                    "--log-disable",
                ]
                opts = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
                env = {
                    k: v
                    for k, v in os.environ.items()
                    if not any(
                        s in k.upper() for s in ("KEY", "TOKEN", "SECRET", "PASSWORD", "LLAMA_")
                    )
                }
                self.proc = subprocess.Popen(
                    cmd,
                    cwd=str(ENGINE.parent),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    **opts,
                )
            start = time.monotonic()
            while self.alive() and time.monotonic() - start < 90:
                if cancelled():
                    raise Stopped()
                connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=1)
                try:
                    connection.request(
                        "GET", "/health", headers={"Authorization": "Bearer " + self.token}
                    )
                    res = connection.getresponse()
                    if res.status == 200:
                        self.last = time.monotonic()
                        return "http://127.0.0.1:" + str(self.port) + "/v1", self.token
                except (OSError, http.client.HTTPException):
                    pass
                finally:
                    connection.close()
                time.sleep(0.2)
            self.stop()
            raise Problem("本地引擎未能启动。请核对安装文件、可用内存和 CPU 兼容性。")


class Transport:
    """A cancellable connection. Never forward credentials across redirects."""

    def __init__(self, local):
        self.local = local
        self.current = None

    def interrupt(self):
        conn = self.current
        if conn is not None:
            try:
                if conn.sock:
                    conn.sock.shutdown(socket.SHUT_RDWR)
            except (OSError, AttributeError):
                pass
            try:
                conn.close()
            except (OSError, AttributeError):
                pass

    def complete(self, cfg, key, messages, tools, on_text, on_phase, cancelled, testing=False):
        local = cfg["provider"] == "local"
        if local:
            if not self.local.slot.acquire(blocking=False):
                on_phase("等待本地模型")
                while not self.local.slot.acquire(timeout=0.4):
                    if cancelled():
                        raise Stopped()
            try:
                if not self.local.alive():
                    on_phase("加载本地模型")
                url, key = self.local.ensure(cancelled)
                try:
                    return self.call(
                        url, cfg, key, messages, tools, on_text, on_phase, cancelled, testing
                    )
                except ThinkingLimit:
                    if not cfg["local_think"]:
                        raise
                    on_phase("本地推理达到预算，切换为直接生成")
                    return self.call(
                        url,
                        {**cfg, "local_think": False},
                        key,
                        messages,
                        tools,
                        on_text,
                        on_phase,
                        cancelled,
                        testing,
                    )
            finally:
                self.local.last = time.monotonic()
                self.local.slot.release()
        url = "https://api.deepseek.com" if cfg["provider"] == "deepseek" else cfg["custom_url"]
        return self.call(url, cfg, key, messages, tools, on_text, on_phase, cancelled, testing)

    def call(self, url, cfg, key, messages, tools, on_text, on_phase, cancelled, testing):
        if cancelled():
            raise Stopped()
        u = urlsplit(url)
        cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
        conn = cls(u.hostname, u.port, timeout=20 if testing else 80)
        payload = {
            "model": model_name(cfg),
            "messages": messages,
            "stream": True,
            "max_tokens": 48 if testing else (3072 if cfg["provider"] == "local" else 8192),
        }
        if tools:
            payload["tools"] = tools
        if cfg.get("_output_cap"):
            payload["max_tokens"] = min(payload["max_tokens"], cfg["_output_cap"])
        if cfg["provider"] == "local":
            payload.update(
                temperature=0.18,
                top_p=0.85,
                repeat_penalty=1.06,
                chat_template_kwargs={"enable_thinking": cfg["local_think"] and not testing},
                reasoning_budget=640 if cfg["local_think"] and not testing else 0,
                stream_options={"include_usage": True},
            )
        elif cfg["provider"] == "deepseek":
            thinking = cfg["deepseek_effort"] != "off" and not testing
            payload["thinking"] = {"type": "enabled" if thinking else "disabled"}
            payload["stream_options"] = {"include_usage": True}
            if thinking:
                payload["reasoning_effort"] = cfg["deepseek_effort"]
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "User-Agent": f"MuseDesk/{VERSION}",
        }
        if key:
            headers["Authorization"] = "Bearer " + key
        self.current = conn
        on_phase("等待模型响应")
        try:
            conn.request(
                "POST",
                u.path.rstrip("/") + "/chat/completions",
                body=compact(payload).encode(),
                headers=headers,
            )
            if conn.sock:
                conn.sock.settimeout(
                    80 if testing else (240 if cfg["provider"] == "local" else 150)
                )
            res = conn.getresponse()
            if res.status != 200:
                res.read(2048)
                msg = {
                    400: "模型拒绝了请求，请检查工具调用兼容性、上下文长度和模型名。",
                    401: "密钥未通过验证。请在模型设置中更新密钥，或切换至本地模型。",
                    402: "账户余额不足，请检查模型服务余额。",
                    403: "服务拒绝访问，请检查权限。",
                    404: "接口或模型不存在，请检查服务地址和模型名。",
                    413: "上下文过长，请缩小资料范围或新建任务。",
                    422: "模型不接受这些参数，请检查工具调用和流式输出支持。",
                    429: "模型服务繁忙或请求过多，请稍后再试。",
                }
                code = res.status
                exc = Temporary if code in (408, 429, 500, 502, 503, 504) else Problem
                raise exc(f"HTTP {code} · {msg.get(code, '模型服务暂时不可用。')}")
            return parse_response(
                res, on_text, on_phase, cancelled, local=cfg["provider"] == "local"
            )
        except (OSError, http.client.HTTPException, TimeoutError) as exc:
            if cancelled():
                raise Stopped() from None
            raise Temporary("模型连接中断或超时，请检查网络、地址或服务状态。") from exc
        except (ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
            if cancelled():
                raise Stopped() from None
            raise Problem("服务返回了无法解析的响应，请确认它兼容 Chat Completions。") from exc
        finally:
            self.current = None
            conn.close()


def visible_content(value):
    value = re.sub(r"(?is)<think>.*?(</think>|$)", "", value)
    return re.split(r"(?i)<(?:tool_call|function=)", value, maxsplit=1)[0].strip()


def parse_response(res, on_text, on_phase, cancelled, local=False):
    is_stream = "text/event-stream" in res.getheader("Content-Type", "").lower()

    def chunks():
        if not is_stream:
            yield json.loads(res.read(4_000_000))
            return
        total = 0
        while True:
            raw = res.readline(1_000_000)
            if not raw:
                break
            total += len(raw)
            if total > 12_000_000:
                raise Problem("模型响应超出长度限制。")
            if cancelled():
                raise Stopped()
            if not raw.startswith(b"data:"):
                continue
            value = raw[5:].strip()
            if value == b"[DONE]":
                break
            if value:
                yield json.loads(value)

    content = ""
    reasoning = ""
    calls = {}
    usage = {}
    finish = None
    phase = ""
    last = 0
    first_reasoning = None
    parts = 0
    for block in chunks():
        if block.get("error"):
            raise Problem("模型服务在生成过程中报告错误。")
        if block.get("usage"):
            fields = block["usage"]
            if not isinstance(fields, dict):
                raise Problem("模型服务用量字段无效。")
            for name in ("prompt_tokens", "completion_tokens"):
                value = fields.get(name)
                if value is not None:
                    if type(value) is not int or value < 0:
                        raise Problem("模型服务返回了无效的 token 数量。")
                    usage[name] = value
        if not block.get("choices"):
            continue
        choice = block["choices"][0]
        finish = choice.get("finish_reason") or finish
        delta = choice.get("delta") or choice.get("message") or {}
        newphase = None
        if delta.get("reasoning_content") or delta.get("reasoning"):
            if first_reasoning is None:
                first_reasoning = time.monotonic()
            parts += 1
            if local and (time.monotonic() - first_reasoning > 60 or parts > 780):
                raise ThinkingLimit("本机模型的推理时间达到上限，请关闭深度思考重试。")
            reasoning += delta.get("reasoning_content") or delta["reasoning"]
            newphase = "正在推理"
        if delta.get("content"):
            content += delta["content"]
            newphase = "整理回答"
            if time.monotonic() - last >= 0.09:
                on_text(visible_content(content))
                last = time.monotonic()
        if delta.get("tool_calls"):
            newphase = "准备调用工具"
            for pos, part in enumerate(delta["tool_calls"]):
                i = part.get("index", pos)
                if i is None:
                    i = pos
                func = part.get("function") or {}
                call = calls.setdefault(
                    i, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}}
                )
                if part.get("id"):
                    call["id"] = part["id"]
                if func.get("name"):
                    call["function"]["name"] += func["name"]
                args = func.get("arguments")
                if args:
                    call["function"]["arguments"] += (
                        args if isinstance(args, str) else compact(args)
                    )
        if newphase and newphase != phase:
            phase = newphase
            on_phase(phase)
    if cancelled():
        raise Stopped()
    if finish in ("length", "max_tokens"):
        raise Problem("模型输出达到长度上限，已保留可见内容。可以继续任务或拆分要求。")
    if finish in ("content_filter", "error"):
        raise Problem("模型服务没有完成这次生成。")
    if is_stream and finish is None:
        raise Temporary("流式响应提前结束，模型尚未完成输出。")
    result = {"role": "assistant", "content": visible_content(content)}
    if calls:
        result["tool_calls"] = list(calls.values())
        if len(calls) > 16:
            raise Problem("模型一次请求的工具数过多，请缩小任务范围。")
        seen = set()
        for call in result["tool_calls"]:
            if not call["id"] or call["id"] in seen:
                call["id"] = "call_" + uid()
            seen.add(call["id"])
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", call["function"]["name"]):
                raise Problem("模型给出了无效的工具名。")
            call["function"]["arguments"] = call["function"]["arguments"] or "{}"
    elif not result["content"]:
        raise Temporary("模型没有返回可用的答案。")
    if reasoning:
        # Needed for provider-side tool continuations. Never sent to the UI or written to disk.
        result["reasoning_content"] = reasoning
    if result["content"]:
        on_text(result["content"])
    return result, usage
