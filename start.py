"""Windows launcher and single-instance loopback server."""

from __future__ import annotations

import argparse
import http.client
import json
import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

from harness import Manager
from server import WebServer
from storage import ROOT, Store, compact


def alive(record):
    try:
        info = json.loads(record.read_text(encoding="utf8"))
        port = int(info["port"])
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=1.5)
        try:
            c.request("GET", "/alive")
            data = json.loads(c.getresponse().read(1024))
            if data.get("app") == "MuseDesk" and data["pid"] == info["pid"]:
                return f"http://127.0.0.1:{port}/"
        finally:
            c.close()
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
        pass
    return None


def launch(home):
    record = home / "running.json"
    url = alive(record)
    if not url:
        py = Path(sys.executable)
        if os.name == "nt" and py.with_name("pythonw.exe").exists():
            py = py.with_name("pythonw.exe")
        args = [
            str(py),
            "-X",
            "utf8",
            "-B",
            str(Path(__file__).resolve()),
            "--serve",
            "--home",
            str(home),
        ]
        opts = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        with (home / "startup.log").open("wb") as log:
            proc = subprocess.Popen(
                args, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log, **opts
            )
        for _ in range(150):
            url = alive(record)
            if url or proc.poll() is not None:
                break
            time.sleep(0.1)
    if not url:
        print("无法启动 Muse。请查看 data 文件夹的 startup.log。")
        return 1
    print("Muse", url)
    if os.name == "nt":
        os.startfile(url)
    elif not webbrowser.open(url):
        print("请打开上面的本地地址。")
    return 0


def serve(home, port=0):
    record = home / "running.json"
    existing = alive(record)
    if existing:
        print(existing, flush=True)
        return 0
    # Hold the single-instance lock for the lifetime of the process.
    lock_file = (home / "service.lock").open("a+b")
    try:
        if os.name == "nt":
            import msvcrt

            lock_file.seek(0)
            try:
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                return 0
        store = Store(home, ROOT / "samples")
        manager = Manager(store)
        server = WebServer(manager, port)
        try:
            tmp = record.with_suffix(".tmp")
            tmp.write_text(compact({"port": server.server_port, "pid": os.getpid()}), encoding="utf8")
            tmp.replace(record)
            print(server.origin, flush=True)
            server.serve_forever(poll_interval=0.6)
        except KeyboardInterrupt:
            pass
        finally:
            manager.close()
            server.server_close()
            if not manager.jobs:
                store.close()
            record.unlink(missing_ok=True)
        return 0
    finally:
        lock_file.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Muse 个人智能工作助手")
    parser.add_argument("--home", type=Path, default=ROOT / "data")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--serve", action="store_true")
    opts = parser.parse_args()
    home = opts.home.resolve()
    home.mkdir(parents=True, exist_ok=True)
    raise SystemExit(serve(home, opts.port) if opts.serve else launch(home))
