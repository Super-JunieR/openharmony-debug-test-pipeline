#!/usr/bin/env python3
"""设备截图：拍屏 → 落到 Windows 可见目录 → 给出 GUI 可直接渲染的图片 URL。

演示里三个时刻要看图（失败复现 / 冒烟通过 / 回归通过），都要当场拍、当场贴，
不能拿历史截图顶替。截图由设备侧 `snapshot_display` 生成，`hdc file recv` 拉回
Windows 路径——因为 hdc.exe 是 Windows 二进制，落盘目标必须是 Windows 路径。

用法:
  device_shot.py --serial <SN> --out-dir 'D:\\ohos\\demo-shots' --tag repro
输出（stdout 与 --json-out 同一份）:
  {"tag": "...", "windows_path": "D:\\...\\repro-<ts>.jpeg",
   "local_path": "/mnt/d/.../repro-<ts>.jpeg",
   "url": "/api/file?path=D%3A%5Cohos%5Cdemo-shots%5Crepro-....jpeg",
   "size": 81325}
退出码: 0 成功；2 拍摄/回传/校验失败。
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

REMOTE_SHOT = "/data/local/tmp/demo_shot.jpeg"


def run(cmd: list[str], timeout: int = 120) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, timeout=timeout, capture_output=True, text=True,
                              errors="replace")
    except (OSError, subprocess.SubprocessError) as error:
        return subprocess.CompletedProcess(cmd, 127, "", str(error))


def to_windows(path_text: str) -> str:
    """把落盘目录规整成 Windows 路径（hdc.exe 只认 Windows 路径）。"""
    if len(path_text) > 1 and path_text[1] == ":":
        return path_text
    if shutil.which("wslpath"):
        result = run(["wslpath", "-w", path_text], timeout=30)
        converted = result.stdout.strip()
        if result.returncode == 0 and converted:
            return converted
    raise SystemExit(f"[FAIL] 无法把路径转成 Windows 路径: {path_text}")


def to_wsl_local(path_text: str) -> str:
    """Windows 路径 → WSL 本地路径（Python 在 Linux 侧要按 /mnt/<drive>/... 校验文件）。"""
    text = str(path_text).strip()
    if text.startswith("/"):
        return text
    if len(text) > 1 and text[1] == ":":
        drive = text[0].lower()
        rest = text[2:].replace("\\", "/").replace("\\", "/")
        return f"/mnt/{drive}{rest}"
    raise SystemExit(f"[FAIL] 无法识别路径: {path_text}")


def to_image_url(windows_path: str) -> str:
    return "/api/file?path=" + quote(windows_path.replace("\\", "/"), safe="")


def main() -> int:
    parser = argparse.ArgumentParser(description="设备截图并生成 GUI 图片 URL")
    parser.add_argument("--serial", required=True)
    parser.add_argument("--out-dir", default=r"D:\ohos\demo-shots")
    parser.add_argument("--tag", default="shot")
    parser.add_argument("--json-out", default=None)
    args = parser.parse_args()

    local_dir = to_wsl_local(args.out_dir)
    win_dir = to_windows(local_dir)
    stem = f"{args.tag}-{datetime.now().strftime('%H%M%S')}"
    win_path = f"{win_dir.rstrip(chr(92))}\\{stem}.jpeg"
    local = Path(local_dir) / f"{stem}.jpeg"
    local.parent.mkdir(parents=True, exist_ok=True)

    shot = run(["hdc", "-t", args.serial, "shell", f"snapshot_display -f {REMOTE_SHOT}"], timeout=90)
    if "success" not in (shot.stdout + shot.stderr).lower():
        print(f"[FAIL] 设备截图失败: {(shot.stdout + shot.stderr).strip()[:200]}", file=sys.stderr)
        return 2

    recv = run(["hdc", "-t", args.serial, "file", "recv", REMOTE_SHOT, win_path], timeout=120)
    run(["hdc", "-t", args.serial, "shell", f"rm -f {REMOTE_SHOT}"], timeout=60)
    if recv.returncode != 0:
        print(f"[FAIL] 回传失败: {(recv.stdout + recv.stderr).strip()[:200]}", file=sys.stderr)
        return 2

    for _ in range(10):
        if local.is_file() and local.stat().st_size > 1024:
            break
        time.sleep(0.3)
    if not (local.is_file() and local.stat().st_size > 1024):
        print(f"[FAIL] 本地截图缺失或过小: {local}", file=sys.stderr)
        return 2

    info = {
        "tag": args.tag,
        "windows_path": win_path,
        "local_path": str(local),
        "url": to_image_url(win_path),
        "size": local.stat().st_size,
    }
    print(json.dumps(info, ensure_ascii=False))
    if args.json_out:
        out = Path(args.json_out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
