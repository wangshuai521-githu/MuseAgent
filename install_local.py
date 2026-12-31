"""可选本地引擎。仅下载已固定摘要的公开工件，在应用目录内安装。"""

from __future__ import annotations

import concurrent.futures
import hashlib
import os
import shutil
import sys
import time
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / "runtime"
MODEL = RUNTIME / "Qwen3.5-2B-Q4_K_M.gguf"
ENGINE = RUNTIME / "engine" / "llama-server.exe"
M_HASH = "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223"
M_SIZE = 1280835840
L_HASH = "0634dfecdbce421aea94c35b7e4bc0be5f0f60600f2314ae67aaab139de26b6d"
L_SIZE = 27771247
MODEL_URLS = [
    "https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/main/" + MODEL.name,
    "https://modelscope.cn/models/unsloth/Qwen3.5-2B-GGUF/resolve/master/" + MODEL.name,
]
ENGINE_URLS = [
    "https://github.com/ggml-org/llama.cpp/releases/download/b13691/llama-b13691-bin-win-cpu-x64.zip",
]


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for piece in iter(lambda: f.read(1024 * 1024), b""):
            h.update(piece)
    return h.hexdigest()


def download(target, urls, size, expected, report=print):
    if target.is_file() and target.stat().st_size == size and digest(target) == expected:
        return
    cache = target.parent / (target.name + ".chunks")
    cache.mkdir(exist_ok=True, parents=True)
    part_size = 16 * 1024 * 1024
    starts = list(range(0, size, part_size))

    def part(start):
        dest = cache / str(start)
        end = min(size, start + part_size) - 1
        n = end - start + 1
        if dest.is_file() and dest.stat().st_size == n:
            return dest
        for attempt in range(6):
            try:
                url = urls[attempt % len(urls)]
                req = urllib.request.Request(
                    url,
                    headers={"User-Agent": "MuseDesk-Installer/1.0", "Range": f"bytes={start}-{end}"},
                )
                with urllib.request.urlopen(req, timeout=65) as resp:
                    if (
                        resp.status != 206
                        or resp.headers.get("Content-Range") != f"bytes {start}-{end}/{size}"
                    ):
                        if resp.status == 200 and size <= 40_000_000:
                            full = resp.read(size + 1)
                            if len(full) != size:
                                raise OSError("文件不完整")
                            data = full[start : end + 1]
                        else:
                            raise OSError("下载源尚未返回请求的文件块")
                    else:
                        data = resp.read(n + 1)
                if len(data) != n:
                    raise OSError("文件不完整")
                dest.write_bytes(data)
                return dest
            except (OSError, TimeoutError) as exc:
                if attempt >= 5:
                    raise OSError(f"下载失败，重新运行即可续传。{str(exc)[:120]}") from None
                time.sleep(min(8, 1 + attempt * 2))

    report(f"正在下载 {target.name}（约 {round(size / 1_000_000)} MB）")
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(part, s) for s in starts]
        for i, f in enumerate(concurrent.futures.as_completed(futures), 1):
            f.result()
            if i % 4 == 0 or i == len(starts):
                report(f"{target.name}  {round(i * 100 / len(starts))}%")
    tmp = target.with_suffix(".part")
    with tmp.open("wb") as f:
        for start in starts:
            with (cache / str(start)).open("rb") as part_file:
                shutil.copyfileobj(part_file, f)
    if tmp.stat().st_size != size or digest(tmp) != expected:
        tmp.unlink()
        for start in starts:
            (cache / str(start)).unlink(missing_ok=True)
        raise ValueError("文件校验失败，已停止安装。请重新运行。")
    os.replace(tmp, target)
    for start in starts:
        (cache / str(start)).unlink(missing_ok=True)
    cache.rmdir()


def install(report=print):
    if os.name != "nt":
        raise OSError("自动安装包仅适用于 Windows x64。")
    RUNTIME.mkdir(parents=True, exist_ok=True)
    if not MODEL.exists() and shutil.disk_usage(RUNTIME).free < 3_000_000_000:
        raise OSError("请先留出 3 GB 磁盘空间。")
    archive = RUNTIME / "llama-cpu.zip"
    download(archive, ENGINE_URLS, L_SIZE, L_HASH, report)
    ENGINE.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        for member in z.infolist():
            p = PurePosixPath(member.filename)
            if (
                p.suffix.lower() == ".dll"
                or p.name == ENGINE.name
                or p.name.lower().startswith(("license", "notice"))
            ):
                if "\\" in p.name or ":" in p.name:
                    continue
                dest = ENGINE.parent / p.name
                if not dest.exists() or digest(dest) != hashlib.sha256(z.read(member)).hexdigest():
                    dest.write_bytes(z.read(member))
    if not ENGINE.is_file():
        raise OSError("安装包缺少本地推理引擎。")
    download(MODEL, MODEL_URLS, M_SIZE, M_HASH, report)
    report("本地模型已就绪。")


if __name__ == "__main__":
    try:
        install(lambda msg: print(msg, flush=True))
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
