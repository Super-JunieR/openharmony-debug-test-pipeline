#!/usr/bin/env python3
"""smoke 门禁：把「跳过冒烟」从口头理由变成机器可验证的结论。

背景：pipeline_state.py 把 smoke 归入 SOFT_STAGES，任何阶段都不会因为它缺失而被拦。
这给了「有设备却跳过冒烟直接提 MR」的空间（2026-12-06 HFP 修复就是这么出的问题）。

本脚本只回答一个问题：这一轮到底能不能跳过 smoke。
判据不看人的说法，看两件事实：
  1. 线上有没有属于该 phase3 profile 设备池的设备（有 = 能冒烟）；
  2. 状态文件里登记的 smokeEvidence 是否具备可复核证据（命令 + 输出片段）。

用法:
  smoke_gate.py check --profile <profile.json> [--state ~/.dsh/pipeline-state.json] [--product P]

退出码:
  0  smoke 已满足（或确实无设备，允许跳过）
  2  有可用冒烟设备，但 smokeEvidence 缺失/不合格 → 必须补冒烟
  3  参数或运行环境错误
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys

WEAK_EVIDENCE = re.compile(r"^\s*(进程(活着|正常|在)|服务起来了|看进程|能开机)\s*$")
STRONG_HINT = re.compile(r"(hilog|hdc\s|bm\s|aa\s|dumpsys|md5sum|snoop|screenshot|截图|报告)", re.I)


def run(cmd, timeout=25):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as exc:  # noqa: BLE001
        return 1, f"{type(exc).__name__}: {exc}"


def hdc_bin():
    return shutil.which("hdc") or "hdc"


def online_serials():
    rc, out = run([hdc_bin(), "list", "targets"])
    if rc != 0:
        return []
    serials = []
    for line in out.splitlines():
        line = line.strip()
        if not line or line.startswith("["):
            continue
        serials.append(line)
    return serials


def load_profile(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def pool_serials(profile):
    pool = profile.get("devices") or profile.get("device_pool") or []
    out = []
    for item in pool:
        if isinstance(item, dict) and item.get("serial"):
            out.append(item["serial"])
        elif isinstance(item, str):
            out.append(item)
    return out


def evidence_ok(evidence):
    """evidence 支持 list[str] 与 list[{cmd,output,at}]；要求至少一条可复核。"""
    if not isinstance(evidence, list) or not evidence:
        return False, "evidence 为空"
    for item in evidence:
        if isinstance(item, dict):
            cmd = str(item.get("cmd") or "").strip()
            out = str(item.get("output") or "").strip()
            if cmd and out:
                return True, "ok"
            continue
        text = str(item).strip()
        if not text:
            continue
        if WEAK_EVIDENCE.match(text):
            continue
        if STRONG_HINT.search(text):
            return True, "ok"
    return False, "evidence 里没有可复核的命令+输出（或只有“进程活着”这类弱证据）"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["check"])
    ap.add_argument("--profile", required=True, help="phase3 profile（含设备池）")
    ap.add_argument("--state", default=os.path.expanduser("~/.dsh/pipeline-state.json"))
    ap.add_argument("--product", default="", help="本轮要求的产品，用于交叉校验")
    args = ap.parse_args()

    profile = load_profile(args.profile)
    pool = pool_serials(profile)
    online = online_serials()
    matched = [s for s in pool if s in online]

    state = {}
    if os.path.exists(args.state):
        with open(args.state, encoding="utf-8") as fh:
            state = json.load(fh)
    smoke = (state.get("artifacts") or {}).get("smokeEvidence")

    result = {
        "profile": args.profile,
        "device_pool": pool,
        "online_devices": online,
        "matched_pool_devices": matched,
        "smoke_evidence_present": bool(smoke),
        "skip_allowed": False,
        "verdict": "",
        "reasons": [],
    }

    if not matched:
        result["skip_allowed"] = True
        result["verdict"] = "skip_allowed_no_device"
        result["reasons"].append("设备池里没有任何在线设备，允许跳过 smoke（请把 hdc list targets 原文存档）")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if not smoke:
        result["verdict"] = "require_smoke"
        result["reasons"].append(f"{len(matched)} 台池内设备在线（{', '.join(matched)}），必须登记 smokeEvidence 才能进入 MR")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2

    if args.product:
        got = str(smoke.get("product") or "")
        if got and got != args.product:
            result["verdict"] = "product_mismatch"
            result["reasons"].append(f"smokeEvidence.product={got} 与要求 {args.product} 不一致")
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 2

    ok, why = evidence_ok(smoke.get("evidence"))
    if not ok:
        result["verdict"] = "bad_evidence"
        result["reasons"].append(why)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2

    if str(smoke.get("verdict") or "").upper() != "PASS":
        result["verdict"] = "smoke_not_pass"
        result["reasons"].append(f"smokeEvidence.verdict={smoke.get('verdict')!r}，不是 PASS")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2

    result["verdict"] = "smoke_satisfied"
    result["reasons"].append("smokeEvidence 齐备且含可复核证据")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
