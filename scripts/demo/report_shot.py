#!/usr/bin/env python3
"""把 xdevice 的 HTML 报告截成图，供演示围栏直接渲染。

为什么不用设备拍屏：ACTS 的 JS 单元测试是无界面执行的（测试 HAP 不起可见窗口），
`snapshot_display` 拍到的永远是桌面。真正能证明「这条用例通过/失败」的画面是
xdevice 生成的 `summary_report.html`（Modules / Total Tests / Passed / Failed / Passing Rate）。

做法：本机 headless Chrome（或 Edge）打开 `file:///…/summary_report.html` 截图，
落到 Windows 可见目录，返回 `/api/file?path=…` 给前端渲染。

用法:
  report_shot.py --report-dir <报告目录> --out-dir 'D:\\ohos\\demo-shots' --tag smoke-PASS
  report_shot.py --html <summary_report.html> --out-dir ... --tag repro-FAIL
退出码: 0 成功；2 报告或浏览器不可用；3 参数不合法。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

#: WSL 侧要按 /mnt/c/... 调用 Windows 可执行文件（直接写 C:\... 在这里看不见）。
CHROME_CANDIDATES = (
    "/mnt/c/Program Files/Google/Chrome/Application/chrome.exe",
    "/mnt/c/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    "/mnt/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "/mnt/c/Program Files/Microsoft/Edge/Application/msedge.exe",
)


def find_browser() -> str:
    for candidate in CHROME_CANDIDATES:
        if os.path.isfile(candidate):
            return candidate
    for name in ("chrome.exe", "msedge.exe"):
        found = shutil.which(name)
        if found:
            return found
    raise SystemExit("[FAIL] 找不到 Chrome/Edge，无法给报告截图")


def to_wsl(path_text: str) -> Path:
    text = str(path_text).strip()
    if text.startswith("/"):
        return Path(text)
    if len(text) > 1 and text[1] == ":":
        return Path(f"/mnt/{text[0].lower()}{text[2:].replace(chr(92), '/')}")
    return Path(text)


def to_windows(path: Path) -> str:
    text = str(path)
    if text.startswith("/mnt/") and len(text) > 6:
        drive = text[5].upper()
        return f"{drive}:{text[6:].replace('/', chr(92))}"
    result = subprocess.run(["wslpath", "-w", text], capture_output=True, text=True)
    if result.returncode == 0 and result.stdout.strip():
        return result.stdout.strip()
    raise SystemExit(f"[FAIL] 无法转成 Windows 路径: {path}")


def main() -> int:
    parser = argparse.ArgumentParser(description="给 xdevice HTML 报告截图")
    parser.add_argument("--report-dir", default=None)
    parser.add_argument("--html", default=None)
    parser.add_argument("--out-dir", default=r"D:\ohos\demo-shots")
    parser.add_argument("--tag", default="report")
    parser.add_argument("--size", default="1280,900")
    parser.add_argument("--json-out", default=None)
    args = parser.parse_args()

    if args.html:
        html = to_wsl(args.html)
    elif args.report_dir:
        base = to_wsl(args.report_dir)
        html = base / "summary_report.html"
        if not html.is_file():
            # 有些报告目录把 html 放在子目录里
            hits = sorted(base.rglob("summary_report.html"))
            if hits:
                html = hits[0]
    else:
        print("[FAIL] 需要 --report-dir 或 --html", file=sys.stderr)
        return 3
    if not html.is_file():
        print(f"[FAIL] 报告 HTML 不存在: {html}", file=sys.stderr)
        return 2

    out_dir_local = to_wsl(args.out_dir)
    out_dir_local.mkdir(parents=True, exist_ok=True)
    stem = f"{args.tag}-{datetime.now().strftime('%H%M%S')}"
    out_local = out_dir_local / f"{stem}.png"
    out_win = str(to_windows(out_local))

    url = "file:///" + str(html).replace("/mnt/", "").replace("/", "/").lstrip("/")
    # /mnt/d/... → file:///D:/...
    if str(html).startswith("/mnt/"):
        url = "file:///" + str(html)[5].upper() + ":" + str(html)[6:]

    browser = find_browser()
    proc = subprocess.run(
        [browser, "--headless=new", "--disable-gpu", "--hide-scrollbars",
         f"--window-size={args.size}", f"--screenshot={out_win}", url],
        capture_output=True, text=True, errors="replace", timeout=120)
    if not out_local.is_file() or out_local.stat().st_size < 2048:
        print(f"[FAIL] 截图失败: {(proc.stdout + proc.stderr).strip()[:200]}", file=sys.stderr)
        return 2

    info = {
        "tag": args.tag,
        "html": str(html),
        "windows_path": out_win,
        "local_path": str(out_local),
        "url": "/api/file?path=" + quote(out_win.replace("\\", "/"), safe=""),
        "size": out_local.stat().st_size,
    }
    print(json.dumps(info, ensure_ascii=False))
    if args.json_out:
        out = Path(args.json_out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
