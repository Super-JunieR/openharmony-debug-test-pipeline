#!/usr/bin/env python3
"""演示用快速回归：在指定设备上真跑**一个模块或一条用例**，并按报告判定 PASS/FAIL。

复用受信任的 phase-3 回归实现（`phase3_runner.run_xts_rerun`），不复制命令拼装、
不绕过 `test_harness.verdict` 的「全通过才算 PASS」规则。差异只有三处，全部显式：

1. 只跑一个模块（或加 `--case` 只跑一条用例，见 `case_module.py`）——演示要秒级/分钟级；
2. runner_dir / session_root 由演示层覆盖（真实 profile 的 `acts-LTS-f` 已被
   改名为 `testcase/acts`，见 docs/演示模式.md 的说明）；
3. 不注册 ci-orchestrator 的 run，不写它的状态目录——演示不污染真实链路。

用法:
  regression_fast.py --module ActsAACommandPrintSyncTest \
                     [--case 'Class#testCase'] [--serial SN] \
                     [--runner-dir /mnt/d/ohos/XTS6.1/testcase/acts] \
                     [--session-root DIR] [--timeout 900] [--json-out FILE]
                     [--dry-command]

退出码: 0 PASS；2 FAIL/INCONCLUSIVE；3 环境不满足（模块缺失等）。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CI_SCRIPTS = REPO / "skills/openharmony-ci-orchestrator/scripts"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import case_module  # noqa: E402  （同目录：单用例派生描述符）
DEFAULT_PROFILE = REPO / "skills/openharmony-ci-orchestrator/profiles/xts-rerun-lts-f.json"
#: 运行器目录的真实位置（2026-12-08 实测：`testcase/acts`；旧名 `office/acts` 已不存在）。
DEFAULT_RUNNER_DIR = "/mnt/d/ohos/XTS6.1/testcase/acts"


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_runner():
    """按文件路径加载 phase3_runner，并让它能 import 同目录的兄弟模块。"""
    if not CI_SCRIPTS.is_dir():
        raise SystemExit(f"ci-orchestrator scripts 缺失: {CI_SCRIPTS}")
    sys.path.insert(0, str(CI_SCRIPTS))
    spec = importlib.util.spec_from_file_location("phase3_runner",
                                                  CI_SCRIPTS / "phase3_runner.py")
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def build_profile(args: argparse.Namespace) -> dict:
    profile_path = Path(args.profile).expanduser()
    if not profile_path.is_file():
        raise SystemExit(f"回归 profile 不存在: {profile_path}")
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    profile = dict(profile)
    profile["kind"] = "xts-rerun"
    profile["runner_dir"] = str(Path(args.runner_dir).expanduser())
    profile["session_root"] = str(Path(args.session_root).expanduser())
    profile["modules"] = [item for item in args.module.split(",") if item]
    if args.timeout:
        profile["timeout_seconds"] = args.timeout
    return profile


def relocate_session_root(profile: dict) -> str | None:
    """Windows 侧执行时，把不可见的 session_root 改到运行器目录下。

    实测（2026-10-29）：`--session-root` 指向 `/tmp` 或 `/home`（含 `~/.dsh/demo/runs/...`）
    时，`wslpath -w` 会转成 `\\\\wsl.localhost\\...` UNC 路径，xdevice 从 UNC 读配置后
    枚举到 0 台设备：`[Environment-0101021] Test source required 1 devices, actually 0 devices were found`。
    演示证据仍可留在 `~/.dsh/demo/`（由 `--json-out` 写），报告本体落到运行器目录下，
    两端口径都能看到。
    """
    if str(profile.get("runner_host") or "").lower() != "windows":
        return None
    session_root = str(profile.get("session_root") or "")
    if session_root.startswith("/mnt/"):
        return None
    fallback = Path(str(profile["runner_dir"])).expanduser() / "reports" / "demo"
    profile["session_root"] = str(fallback)
    return (f"session_root 由 {session_root} 改到 {fallback}"
            "（Windows 侧 xdevice 读不了 UNC 路径，会枚举到 0 台设备）")


def config_for_serial(config: Path, serial: str, workdir: Path) -> tuple[Path, str | None]:
    """让 xdevice 的 `<sn>` 与本次设备一致。

    共享的 `config/user_config.xml` 里 `<sn>` 是别的板子（实测：1.4.0 的 ea010e…），
    xdevice 会按它过滤设备，于是 `-sn <别的 serial>` 直接得到「0 devices」。
    这里把配置复制一份、只替换 `<sn>`，共享配置保持原样（真实链路不受演示影响）。
    """
    text = config.read_text(encoding="utf-8", errors="replace")
    match = re.search(r"<sn>([^<]*)</sn>", text)
    if not match:
        return config, "config 无 <sn> 字段，按原配置执行"
    current = match.group(1).strip()
    if current == serial:
        return config, None
    workdir.mkdir(parents=True, exist_ok=True)
    patched = workdir / f"user_config.{serial}.xml"
    patched.write_text(re.sub(r"<sn>[^<]*</sn>", f"<sn>{serial}</sn>", text, count=1),
                       encoding="utf-8")
    return patched, f"config <sn> 由 {current or '(空)'} 覆盖为 {serial}"


def main() -> int:
    parser = argparse.ArgumentParser(description="演示用快速回归（单模块真跑 / 单用例真跑）")
    parser.add_argument("--module", required=True, help="单模块名，多个用逗号分隔")
    parser.add_argument("--case", default=None,
                        help="只跑指定用例（Class#testCase）：派生 __demoCase 模块描述符，"
                             "判定不放宽；冒烟与回归都用它省时间")
    parser.add_argument("--serial", default=None, help="设备 serial；缺省取 profile 的 primary")
    parser.add_argument("--profile", default=str(DEFAULT_PROFILE))
    parser.add_argument("--runner-dir", default=DEFAULT_RUNNER_DIR)
    parser.add_argument("--session-root", default=None,
                        help="报告输出目录；缺省放到 demo 运行目录外的 reports/demo")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--json-out", default=None)
    parser.add_argument("--shot-dir", default=None,
                        help="跑完给设备拍一张屏（演示要看截图时用）；值为 Windows 可见目录，"
                             "如 'D:\\ohos\\demo-shots'")
    parser.add_argument("--shot-tag", default=None, help="截图文件名标签，默认用 --case 的用例名")
    parser.add_argument("--shot-burst", type=int, default=0,
                        help="跑用例期间连拍几张（0=只在跑完补一张）。用例跑完应用就退出，"
                             "想拍到测试界面就得在跑的过程中拍")
    parser.add_argument("--shot-every", type=float, default=3.5, help="连拍间隔秒（默认 3.5）")
    parser.add_argument("--keep-case-module", action="store_true",
                        help="跑完保留派生描述符（默认删除，避免污染共享运行器）")
    parser.add_argument("--dry-command", action="store_true", help="只打印将要执行的命令")
    args = parser.parse_args()

    runner = load_runner()
    if args.session_root is None:
        args.session_root = str(Path(args.runner_dir).expanduser() / "reports" / "demo")
    profile = build_profile(args)
    relocated = relocate_session_root(profile)

    serial = args.serial
    if not serial:
        devices = profile.get("devices") or []
        if not devices:
            raise SystemExit("profile 未声明设备且没有 --serial")
        serial = devices[0]["serial"]

    runner_dir = Path(profile["runner_dir"])
    config = runner_dir / str(profile.get("config") or "config/user_config.xml")
    if not runner_dir.is_dir():
        print(f"[FAIL] runner_dir 不存在: {runner_dir}", file=sys.stderr)
        return 3
    if not config.is_file():
        print(f"[FAIL] xdevice config 不存在: {config}", file=sys.stderr)
        return 3

    config, override_note = config_for_serial(config, serial, Path(profile["session_root"]))
    # 关键：run_xts_rerun 从 profile["config"] 取配置。只改本地变量等于没改——
    # 实测漏这一步时 xdevice 仍用共享配置（<sn> 是别的板子）+ `-sn <本机>`，
    # 结果还是 `0 devices were found`。绝对路径经 posix 拼接后仍是它自己。
    profile["config"] = str(config)

    # 单用例模式：派生 `<Module>__demoCase.json`（driver 加 `-s class Class#case`），
    # 只缩范围不放宽判定——报告里就 1 条用例，全通过才 PASS。
    case_info = None
    if args.case:
        try:
            case_info = case_module.prepare(runner_dir, args.module.split(",")[0], args.case)
        except (case_module.CaseModuleError, FileNotFoundError) as error:
            print(f"[FAIL] {error}", file=sys.stderr)
            return 3 if isinstance(error, FileNotFoundError) else 2
        args.module = case_info["module"]
        profile = build_profile(args)
        profile["config"] = str(config)
        if relocated:
            relocate_session_root(profile)
        print(f"单用例模式: 只跑 {case_info['case']}（{case_info['action']} "
              f"{Path(case_info['derived_json']).name}）")

    if args.dry_command:
        modules = profile["modules"]
        command = runner.build_xts_command(
            profile, runner_dir, config,
            Path(profile["session_root"]) / "DRYRUN", modules, serial)
        print(" ".join(command))
        return 0

    print(f"回归开始 {utc_now()} · {profile['modules']} · 设备 {serial} · {runner_dir.name}")
    if override_note:
        print(f"注意: {override_note}")
    if relocated:
        print(f"注意: {relocated}")
    frames: list[dict] = []
    stop_shot = threading.Event()
    shot_thread = None
    shot_tag = args.shot_tag or (case_info["case"].split("#")[-1] if case_info else "shot")
    if args.shot_dir and args.shot_burst > 0:
        def _burst() -> None:
            index = 0
            while not stop_shot.is_set():
                index += 1
                proc = subprocess.run(
                    [sys.executable, str(Path(__file__).resolve().parent / "device_shot.py"),
                     "--serial", serial, "--out-dir", args.shot_dir,
                     "--tag", f"{shot_tag}-{index:02d}"],
                    capture_output=True, text=True, errors="replace", timeout=180)
                try:
                    frames.append(json.loads(proc.stdout.strip().splitlines()[-1]))
                except (ValueError, IndexError):
                    pass
                stop_shot.wait(args.shot_every)
        shot_thread = threading.Thread(target=_burst, daemon=True)
        shot_thread.start()

    started = time.monotonic()
    entry = runner.run_xts_rerun(profile, serial, None)
    entry["demo"] = {"elapsed_seconds": round(time.monotonic() - started, 1),
                     "session_root": profile["session_root"],
                     "runner_dir": profile["runner_dir"],
                     "config": str(config),
                     "config_override": override_note}
    if case_info:
        entry["demo"]["case"] = case_info["case"]
        entry["demo"]["case_module"] = case_info["derived_json"]
        entry["demo"]["scope"] = "single-case"
        if not args.keep_case_module:
            removed = case_module.cleanup(runner_dir, case_info["source_module"])
            entry["demo"]["case_module_cleaned"] = removed

    status = entry.get("status")
    verdict = entry.get("verdict") or {}
    print("-" * 66)
    print(f"结果: {status} · {verdict.get('passed', '?')}/{verdict.get('total', '?')} 通过"
          f" · {entry['demo']['elapsed_seconds']}s")
    if verdict.get("failed_cases"):
        print("失败用例: " + ", ".join(map(str, verdict["failed_cases"][:8])))
    if entry.get("report_dir"):
        print(f"报告: {entry['report_dir']}")
    error = (entry.get("evidence") or {}).get("error")
    if error:
        print(f"原因: {error}")
    tail = (entry.get("runner_tail") or "").strip()
    if tail:
        print("-" * 66)
        print(tail[-600:])

    if shot_thread is not None:
        stop_shot.set()
        shot_thread.join(timeout=10)
        if frames:
            ordered = sorted(frames, key=lambda item: item.get("windows_path") or item.get("local_path") or "")
            entry["demo"]["screenshots"] = ordered
            entry["demo"]["screenshot"] = ordered[len(ordered) // 2]
            print(f"连拍 {len(ordered)} 张；展示中间帧: {entry['demo']['screenshot']['url']}")

    if args.shot_dir and not frames:
        shot = subprocess.run(
            [sys.executable, str(Path(__file__).resolve().parent / "device_shot.py"),
             "--serial", serial, "--out-dir", args.shot_dir, "--tag", shot_tag],
            capture_output=True, text=True, errors="replace", timeout=180)
        try:
            entry["demo"]["screenshot"] = json.loads(shot.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            entry["demo"]["screenshot"] = {"error": (shot.stdout + shot.stderr).strip()[:300]}
        else:
            print(f"截图: {entry['demo']['screenshot']['url']}")

    if args.json_out:
        out = Path(args.json_out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(entry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"证据: {out}")

    if case_info and not args.keep_case_module:
        print("已清理派生描述符：共享运行器 testcases/ 目录不残留 "
              f"{Path(case_info['derived_json']).name}")

    return 0 if status == "PASS" else 2


if __name__ == "__main__":
    sys.exit(main())
