#!/usr/bin/env python3
"""设备写操作守卫：给「往设备里写东西」这件事加上前后快照。

背景：2026-12-06 用 `hdc file send` + `cp` 直接替换 /system/lib64/libbtservice.z.so，
     事后 8 分钟 bluetooth_service 崩了（cppcrash），而当时只看「进程起来了」就当成验证通过。
     这类热替换不是受支持的验证通道：设备镜像是 12-05 构建，out 目录是 11-19 构建，
     跨版本单库替换必然 ABI 不匹配。

用法:
  guard snapshot --serial <sn> --out /tmp/snap.json    # 写操作前
  guard verify   --serial <sn> --snap /tmp/snap.json   # 写操作后（立即、以及过一会儿再跑一次）

退出码:
  0 无变化
  4 蓝牙相关库的 md5 变了（发生过热替换）
  5 出现了新的崩溃日志
  6 设备不可达 / 快照缺失
"""

import argparse
import json
import re
import shutil
import subprocess
import sys

LIB_GLOB = "/system/lib64/libbt*.so /system/lib64/libbluetooth*.so"
CRASH_DIR = "/data/log/faultlog/faultlogger"


def run(cmd, timeout=40):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as exc:  # noqa: BLE001
        return 1, f"{type(exc).__name__}: {exc}"


def hdc_bin():
    return shutil.which("hdc") or "hdc"


def probe(serial):
    hdc = hdc_bin()
    rc, out = run([hdc, "-t", serial, "shell",
                   f"md5sum {LIB_GLOB} 2>/dev/null; echo __CRASH__; ls {CRASH_DIR} 2>/dev/null"])
    if rc != 0:
        return None, out
    libs, _, crashes = out.partition("__CRASH__")
    libs_map = {}
    for line in libs.splitlines():
        m = re.match(r"([0-9a-f]{32})\s+(\S+)", line.strip())
        if m:
            libs_map[m.group(2)] = m.group(1)
    crash_set = sorted(x.strip() for x in crashes.splitlines() if x.strip().endswith(".log"))
    return {"libs": libs_map, "crashes": crash_set}, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["snapshot", "verify"])
    ap.add_argument("--serial", required=True)
    ap.add_argument("--out", default="", help="snapshot 输出路径")
    ap.add_argument("--snap", default="", help="verify 读取的快照路径")
    args = ap.parse_args()

    data, raw = probe(args.serial)
    if data is None:
        print(json.dumps({"error": "device unreachable", "raw": raw[-400:]}, ensure_ascii=False, indent=2))
        return 6

    if args.action == "snapshot":
        out = args.out or f"/tmp/device_snap_{args.serial}.json"
        with open(out, "w", encoding="utf-8") as fh:
            json.dump({"serial": args.serial, **data}, fh, ensure_ascii=False, indent=2)
        print(json.dumps({"snapshot": out, "libs": len(data["libs"]),
                          "crashes": len(data["crashes"])}, ensure_ascii=False, indent=2))
        return 0

    snap_path = args.snap or f"/tmp/device_snap_{args.serial}.json"
    with open(snap_path, encoding="utf-8") as fh:
        base = json.load(fh)

    changed = [k for k, v in data["libs"].items()
               if base["libs"].get(k) and base["libs"][k] != v]
    new_crashes = [c for c in data["crashes"] if c not in set(base["crashes"])]

    report = {
        "serial": args.serial,
        "changed_libs": changed,
        "new_crashes": new_crashes,
        "verdict": "clean",
    }
    rc = 0
    if changed:
        report["verdict"] = "hot_replaced"
        rc = 4
    if new_crashes:
        report["verdict"] = "crash_detected"
        rc = 5
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return rc


if __name__ == "__main__":
    sys.exit(main())
