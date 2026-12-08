#!/usr/bin/env python3
"""派生「单用例模块描述符」：把整模块运行器压成只跑指定用例的一个模块。

为什么要派生而不是加命令行开关：
- `-tc/--testcase` 只接受**模块描述符路径**，不是 `Class#case`；
- `-ta test:Class#case` 只在 xdevice 的 retry 流程（`history_report_path`）里生效，
  普通 `run` 会被 `oh_jsunit_para_parse` 忽略；
- 模块 json 的 `driver.test-args` 会被驱动原样拼进
  `aa test -m <module> -b <bundle> -s unittest ... -s class <Class#case>`，
  这是 OpenHarmony 测试框架官方的用例过滤口。

所以本脚本复制原模块 json、只给 driver 增加一条 `-s class <Class#case>`，生成
`<Module>__demoCase.json`。派生模块名与报告里的 `<testsuites name>` 一致，判定仍然走
`test_harness.verdict`（全通过才 PASS）——**过滤范围，不放宽判定**。

用法:
  case_module.py prepare --runner-dir /mnt/d/ohos/XTS6.1/testcase/acts \
      --module ActsAceEngineNativeAPI20Test \
      --case NodeEventTypeTest#testNODE_TEXT_AREA_ON_WILL_CHANGE0100
  case_module.py cleanup --runner-dir /mnt/d/ohos/XTS6.1/testcase/acts \
      --module ActsAceEngineNativeAPI20Test
  case_module.py list --runner-dir /mnt/d/ohos/XTS6.1/testcase/acts

退出码: 0 成功；2 参数/数据不满足；3 环境不满足（模块 json 缺失）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

#: 派生文件后缀。只动这个后缀的文件，绝不改运行器原有模块 json。
SUFFIX = "__demoCase"


class CaseModuleError(RuntimeError):
    pass


def split_case(text: str) -> tuple[str | None, str]:
    """接受 `Class#case` 或 `Module#Class#case`，返回 (module|None, `Class#case`)。"""
    parts = [item.strip() for item in str(text or "").split("#")]
    if len(parts) == 2 and all(parts):
        return None, "#".join(parts)
    if len(parts) == 3 and all(parts):
        return parts[0], "#".join(parts[1:])
    raise CaseModuleError(
        f"用例写法不合法: {text!r}；应为 'Class#testCase' 或 'Module#Class#testCase'")


def derived_name(module: str) -> str:
    return f"{module}{SUFFIX}"


def _module_json(runner_dir: Path, module: str) -> Path:
    path = runner_dir / "testcases" / f"{module}.json"
    if not path.is_file():
        raise FileNotFoundError(f"模块描述符不存在: {path}")
    return path


def prepare(runner_dir: Path, module: str, case: str) -> dict:
    """生成派生模块 json；已存在且指纹相同时复用（幂等）。"""
    runner_dir = Path(runner_dir).expanduser()
    module_from_case, case_id = split_case(case)
    if module_from_case and module_from_case != module:
        raise CaseModuleError(
            f"用例里的模块名 {module_from_case} 与 --module {module} 不一致")
    source = _module_json(runner_dir, module)
    data = json.loads(source.read_text(encoding="utf-8"))
    driver = data.get("driver")
    if not isinstance(driver, dict):
        raise CaseModuleError(f"模块 json 缺少 driver 段: {source}")

    args = list(driver.get("test-args") or [])
    # 同一份描述符只留一条 class 过滤，重复执行不会叠加。
    args = [item for item in args
            if not (isinstance(item, str) and item.strip().startswith("-s class"))]
    args.append(f"-s class {case_id}")
    driver["test-args"] = args

    target = runner_dir / "testcases" / f"{derived_name(module)}.json"
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if target.exists() and target.read_text(encoding="utf-8") == payload:
        action = "reused"
    else:
        target.write_text(payload, encoding="utf-8")
        action = "created"
    return {
        "module": derived_name(module),
        "source_module": module,
        "case": case_id,
        "source_json": str(source),
        "derived_json": str(target),
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "test_args": args,
        "action": action,
    }


def cleanup(runner_dir: Path, module: str) -> list[str]:
    """删掉派生文件（只删 `<Module>__demoCase.json`，不碰运行器原有文件）。"""
    runner_dir = Path(runner_dir).expanduser()
    removed: list[str] = []
    for name in (module, f"{module}{SUFFIX}"):
        target = runner_dir / "testcases" / f"{derived_name(name)}.json"
        if target.is_file():
            target.unlink()
            removed.append(str(target))
    return removed


def listing(runner_dir: Path) -> list[str]:
    runner_dir = Path(runner_dir).expanduser()
    return sorted(path.name for path in (runner_dir / "testcases").glob(f"*{SUFFIX}.json"))


def main() -> int:
    parser = argparse.ArgumentParser(description="派生单用例模块描述符（只缩范围，不放宽判定）")
    parser.add_argument("action", choices=("prepare", "cleanup", "list"))
    parser.add_argument("--runner-dir", default="/mnt/d/ohos/XTS6.1/testcase/acts")
    parser.add_argument("--module", default=None)
    parser.add_argument("--case", default=None, help="Class#testCase 或 Module#Class#testCase")
    parser.add_argument("--json-out", default=None)
    args = parser.parse_args()

    runner_dir = Path(args.runner_dir).expanduser()
    if not (runner_dir / "testcases").is_dir():
        print(f"[FAIL] 运行器 testcases 目录不存在: {runner_dir / 'testcases'}", file=sys.stderr)
        return 3

    if args.action == "list":
        for name in listing(runner_dir) or ["（无派生文件）"]:
            print(name)
        return 0

    if not args.module:
        print("[FAIL] 需要 --module", file=sys.stderr)
        return 2
    if args.action == "cleanup":
        removed = cleanup(runner_dir, args.module)
        print("已删除: " + (", ".join(removed) if removed else "（无派生文件）"))
        return 0

    if not args.case:
        print("[FAIL] prepare 需要 --case", file=sys.stderr)
        return 2
    try:
        info = prepare(runner_dir, args.module, args.case)
    except FileNotFoundError as error:
        print(f"[FAIL] {error}", file=sys.stderr)
        return 3
    except CaseModuleError as error:
        print(f"[FAIL] {error}", file=sys.stderr)
        return 2
    print(f"{info['action']} {Path(info['derived_json']).name} · 只跑 {info['case']}")
    if args.json_out:
        out = Path(args.json_out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"证据: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
