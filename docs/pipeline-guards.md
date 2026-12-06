# 闭环防呆门禁

这三道门禁解决同一类问题：**用低成本动作冒充验证**。
起因是 2026-12-06 的 HFP 修复：设备明明在池里在线，却以「smoke 可选」跳过冒烟；
随后用 `hdc file send` + `cp` 热替换单个 `/system/lib64/libbtservice.z.so`，
看到 `bluetooth_service` 进程起来了就写进 MR 正文「替换库后正常启动」。
10 分钟后该进程 cppcrash，蓝牙开关点不动，MR 里那句话是假的。

## 1. 冒烟门禁 `scripts/smoke_gate.py`

`pipeline_state.py` 把 `smoke` 放在 `SOFT_STAGES`，任何状态推进都不会因为它缺失被拦。
本脚本把「能不能跳过」从人的说法换成机器事实：

```bash
python3 scripts/smoke_gate.py check \
  --profile skills/openharmony-ci-orchestrator/profiles/a333-2g-primary-standby.json \
  --product a333_medical_dsi_800x1280
```

- 读 profile 的设备池，与 `hdc list targets` 求交；
- 交集非空 ⇒ `skip_allowed=false`，`smokeEvidence` 缺失直接 `exit 2`；
- `smokeEvidence.evidence` 必须是「命令 + 输出」形态，`进程活着 / 服务起来了` 这类弱证据判不合格；
- 设备池一台都不在线时才允许跳过（`exit 0`，请把 `hdc list targets` 原文存档）。

用在 **fix 收尾 → 进 mr 之前**，`exit 2` 就停。

## 2. 设备写守卫 `scripts/device_write_guard.py`

任何往设备写的操作（OTA、推文件、替换库）前后各拍一次快照：

```bash
python3 scripts/device_write_guard.py snapshot --serial <sn> --out /tmp/snap.json
# …写操作…
python3 scripts/device_write_guard.py verify   --serial <sn> --snap /tmp/snap.json
```

- 记录 `/system/lib64/libbt*.so`、`libbluetooth*.so` 的 md5 与 `/data/log/faultlog/faultlogger` 文件集合；
- `changed_libs` 非空 ⇒ `exit 4`（发生过热替换）；
- `new_crashes` 非空 ⇒ `exit 5`（出现了新的 cppcrash）。

热替换本身不是受支持的验证通道：设备镜像与本地 `out/` 常是不同批次构建，
跨批次替换单个 `.so` 会 ABI 不匹配。守卫的作用是让这种操作立刻可见，而不是半小时后才被发现。

## 3. 声称校验（`create_glab_mr.py` 内置）

`check_claims()` 扫描 commit 正文里的 `已验证 / 已通过 / 正常启动 / 正常执行` 等断言：
同一行或紧随其后的两行内没有 `证据: <命令输出/日志/CI 链接>`，也没有可复核的路径/命令，
直接拒绝提交。写成 `未验证 / 待 OTA / 待复测` 的句子放行。

因此正文推荐形态（4 行以内）：

```text
具体:
    对端 SDP 无 HFP/HSP 记录时状态机卡在 CONNECTING 直到 60s 超时。
    SdpHspHsCallback 补失败上报，状态改为按设备记录。
    已验证：btservice 编译通过。
    证据: /tmp/build_btservice2.log 末尾 "build successful"，耗时 3:24。
```

## 回归用例

`smoke_gate.py`：设备在线且无 `smokeEvidence` ⇒ `exit 2`；池内设备全部离线 ⇒ `exit 0`。
`device_write_guard.py`：替换前后 `verify` 报 `changed_libs`；事后崩溃报 `new_crashes`。
`check_claims.py`（函数级）：
- `已验证：设备替换库后蓝牙服务正常启动。` ⇒ 拒绝
- `已验证：btservice 编译通过。` + 下一行 `证据: ...` ⇒ 通过
- `真机验证待 OTA 整包后执行。` ⇒ 通过
