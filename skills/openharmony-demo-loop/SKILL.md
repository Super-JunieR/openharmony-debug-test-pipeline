---
name: openharmony-demo-loop
description: 演示模式（demo mode）：拿一份真实失败的 XTS 报告与一个用例文件，10 分钟内从 report 跑到 regression——报告/分诊/设备部署/单用例冒烟/包预检/OTA 真刷/单用例回归全程现场真跑，只有门禁是本地替身并明说。当用户说「演示模式 / demo / 彩排一遍闭环 / 拿 MR260 讲一遍全流程」时使用。
metadata:
  short-description: 10 分钟跑通 OpenHarmony 调测闭环的演示模式
---

# 演示模式（demo loop）

把「失败报告 → 分诊 → 修复 → MR → 冒烟 → 门禁 → OTA → 回归 → 收尾」压进 10 分钟。
**演示模式的产出不是幻灯片，是一条真跑记录**：9 个阶段各留一份证据，来源标注可核对。

顺序是契约，不是排版：**冒烟（只跑原失败项）没过不许进门禁；门禁没过不许升级；升完再回归**。
2026-12-08 实测全程 2:50（9/9，8 live + 1 local-staged）。

## 硬边界（先读，违反即演示失信）

1. **每个阶段必须自带来源**：`live`（现场真跑）／`local-staged`（本地准备、替代平台）／
   `recorded`（历史回放）。开讲前一句话说明，不许含糊。
2. **门禁是替身**：`gate_stage.py` 产出 `mode=demo-local` 的产物契约，**不是** Jenkins 构建。
   不伪造构建号、不访问 Jenkins API；真实构建页只作对照链接。
3. **OTA 全程真刷，没有回放档**：投递包 → `write_updater updater <包>` 写 misc →
   `reboot updater` → 有界重连 → 读 `updater_result` 与分区写入日志 → 启动验证 → 升级后回归。
   `ota_preflight.sh` 只是投递前的预检，**不能拿它代替升级**。
   2026-12-08 实测：投递 791533123 B 用 32.6s（24 MB/s）、刷写 `install_time=77.42`、重启到回连 98s。
   唯一可降级的场景是设备不在线／包与设备版本不匹配，那时整段标 `recorded` 并在口播里说清楚。
4. **测试侧问题不得改用例**：分诊结论是测试/环境侧就走豁免，这条在演示里也要说出口。
5. **不碰真实状态**：演示状态只在 `~/.dsh/demo/`；`~/.dsh/pipeline-state.json`
   与 ci-orchestrator 状态目录零写入。
6. 演示结束跑 `reset --yes`，并报告残留（设备是否仍是修复版、包是否被移动）。
6b. **演示模式不强制校验设备版本与型号**：升级后 `const.product.model` 会变成镜像自带的型号
   （实测 `DH-76AM-KS11C` → `DH-76BC-HL4`），只记录、不判失败。唯一硬门禁是 updater 自己的
   `CheckVersion`（device `software.version` 必须在包 `version_list` 内，否则根本刷不进去）。
7. **单用例只缩范围、不放宽判定**：`--case` 生成的 `__demoCase` 描述符跑完即删，
   判定仍走 `test_harness.verdict`；不能为了快把「全通过才算过」改成「跑完就算过」。
8. **演示窗口不做知识库落盘（2026-12-09 用户要求）**：从 `democtl start` 到输出结果，**不写复盘、
   不写知识笔记、不 `git add/commit/push` 知识库**。收尾只 `reset --yes` + 报残留 + 在会话里直接输出
   结论（含「会后沉淀包」）。三个流程工具（复盘／知识笔记／提交推送）单项就要 3 分钟以上，
   混进来会把 6 分钟演示讲成 11 分钟。闭环留到会后、由用户明确说「闭环／沉淀」时单独做。
9. **不做修复前复现（2026-12-09 用户要求）**：不要再装旧版 IME／回刷旧镜像去追 FAIL，也不要为复现多跑
   一次单用例。`report` 段只做两件事：解析历史失败报告 → 截报告页。**固定三张截图**：report（历史失败报告
   929/928/1）、smoke（本轮 1/1）、regression（OTA 后 1/1），不多截、不补拍。
   依据：三块板四次复现尝试全部 PASS（版本号不足以触发），且 OTA 包会把系统镜像里的 IME 一并换成修复版，
   复现样本用一次即失效。

## 骨架（OTA 真刷，实测 6–7 分钟 / 预算 10:00）

| 时间 | 阶段 | 现场动作 | 来源 |
| --- | --- | --- | --- |
| 0:00 | 开场 | 一句话定位 + `democtl start` | — |
| 0:20 | report | `summarize_report.py` 出表 + **截历史失败报告图**（929/928/1，Passing Rate 99.89%） | live |
| 0:40 | triage | 单簇/多簇证据 → 当场说分流（修 / 豁免） | live |
| 1:10 | fix | HAP：`hdc install -r`；库：`deploy_fix.py` | live |
| 1:30 | mr | `glab api` 取事实，**GenUI 必须给可点击 MR 链接**（`link` 组件指向 `case.mr.url`） | live / recorded |
| 1:50 | **smoke** | `regression_fast.py --case` 只跑原失败项（≈28s）+ **截报告图**（1/1、Failed=0），PASS 才继续 | live |
| 2:30 | ci | `gate_stage.py --require-smoke`（≈15s，包在 ext4 上） | local-staged |
| 2:50 | ota | 预检 → `hdc file send` → `write_updater updater <包>` → `reboot updater` → 有界重连 → 读 `updater_result`（实测 ≈2:45：投递 33s + 刷写 77s + 回连 98s） | live |
| 5:40 | regression | 同一条用例在**真升级后**重跑（≈28s）+ **截报告图** | live |
| 6:10 | done | 9/9 + updater 证据 + 残留（model 会变） | live |

**没有后台并行了**：单用例只剩 27 秒，串行更清楚；旧版「回归后台跑、讲到 7:30 再收」
的写法在整模块（929 例 / 5 分钟）时代才需要。

## 三张截图（GenUI 必须显示）

ACTS 的 JS 用例是**无界面执行**的：`snapshot_display` 只能拍到桌面，拍不到测试界面。
所以「截图」一律截 **xdevice 的 `summary_report.html`**（Modules / Total / Passed / Failed / Passing Rate，
带设备型号与版本），用 headless Chrome/Edge 出图：

```bash
python3 $DEMO/report_shot.py --report-dir <历史失败报告> --tag report-FAILED   --out-dir 'D:\ohos\demo-shots'
python3 $DEMO/report_shot.py --report-dir <冒烟报告>     --tag smoke-PASS     --out-dir 'D:\ohos\demo-shots'
python3 $DEMO/report_shot.py --report-dir <回归报告>     --tag regression-PASS --out-dir 'D:\ohos\demo-shots'
```

| 时刻 | 用哪份报告 | 画面要点 |
| --- | --- | --- |
| report | 历史失败报告 | Total Tests 929 / Passed 928 / **Failed 1** / Passing Rate 99.89% |
| smoke | 本次单用例报告 | Tests 1 / Passed 1 / **Failed 0** / 100%，模块名带 `__demoCase` |
| regression | OTA 后单用例报告 | 同上，Test Devices 里是升级后的设备 |

围栏里用 `image` / `image-group` 渲染脚本输出的 `url`（`/api/file?path=…`）。
`device_shot.py` 仍保留（`--shot-dir`），但只用于「设备在场」这类辅助画面，
**不能当作测试结论的截图**——它拍到的永远是桌面。

## 命令

```bash
REPO=/home/cx/os/openharmony-debug-test-pipeline
DEMO="{{DEMO_SCRIPT_DIR}}"

python3 $DEMO/democtl.py preflight --case mr260        # 演出前（≈2s）
python3 $DEMO/democtl.py start --case mr260
python3 $DEMO/democtl.py status                        # 投屏状态卡
python3 $DEMO/democtl.py stage report --shot --note "929/928/1"     # 顺手截报告页
python3 $DEMO/democtl.py stage triage --provenance live --evidence <file>
```

真跑命令（`RUN=~/.dsh/demo/runs/<时间戳>`）：

```bash
# fix：HAP 走 hdc（≈1 秒）；.z.so 走 deploy_fix.py（≈2 分钟、会重启）
hdc -t <SN> install -r 'D:\ohos\XTS6.1\testcase\acts\testcases\<fix>.hap'

# smoke：只跑原失败项（≈27 秒）——不 PASS 就别往下走
python3 $DEMO/regression_fast.py --module <Module> \
  --case '<Class#testCase>' --serial <SN> --json-out $RUN/evidence/smoke.json

# ci：带冒烟门禁（≈42 秒，含包预检）
python3 $DEMO/gate_stage.py --package <门禁固件.zip> --mr-iid <iid> \
  --source-sha <head-sha> --require-smoke $RUN/evidence/smoke.json --out $RUN/gate

# ota 预检（≈39 秒）
bash $REPO/skills/openharmony-ota-upgrade/scripts/ota_preflight.sh <门禁固件.zip>

# regression：只重跑原失败项（≈27 秒；session_root 落在 WSL 私有路径时会自动改到运行器目录）
python3 $DEMO/regression_fast.py --module <Module> --case '<Class#testCase>' \
  --serial <SN> --shot-dir 'D:\\ohos\\demo-shots' --shot-tag regression-PASS \
  --json-out $RUN/evidence/regression.json
```

单用例怎么做到的（不用改 xdevice）：`case_module.py` 复制模块 json，只给 driver 加
`-s class Class#testCase`，生成 `<Module>__demoCase.json` → 报告里就 1 条用例。
`--keep-case-module` 保留描述符排查；`case_module.py list|cleanup` 手工查/清。

报告摘要与 hilog 取证用现成 skill 的脚本：
`{{SKILLS_DIR}}/openharmony-test-report-triage/scripts/summarize_report.py`、
`extract_case_hilog.py`。

用例数据在 `{{DEMO_SCRIPT_DIR}}/cases/<case>.json`：报告路径与期望计数、分诊根因、
修复件、MR、`smoke{module,case}`、门禁包、`regression{module,case}`、每阶段口播（`cues`）。
**换用例只改这个文件**——`democtl.py preflight` 会校验 smoke 的模块描述符是否存在。
完整 runbook（含彩排清单与裁员线）见 `{{DOCS_DIR}}/演示模式.md`。

## 阶段截图（自动，2026-12-08 起）

四个阶段带 `--shot`，跑完自动截一张能直接贴进对话的图，URL 打在状态卡上：

| 阶段 | 截什么 | 为什么 |
| --- | --- | --- |
| report | 报告页 `summary_report.html` | 929/928/1 本来就是报告里的数字 |
| smoke | 本轮报告页（派生 `__demoCase` 只有 1 条） | ACTS 的 JS 用例无界面，设备桌面照几乎没有证据价值 |
| regression | OTA 后本轮报告页 | 同上，且能证明是「刷完之后」跑的 |
| done | 状态卡（`democtl status` 渲染成图） | 九段进度 + 每段截图 URL 一屏看完 |

`report_shot.py` 会把 WSL 私有路径（`/home/cx/pack/...`）的报告先镜像到
`D:\ohos\demo-shots\_mirror`，否则 headless Chrome 打不开 WSL 的 UNC 路径
（`//wsl.localhost/Ubuntu-22.04/...` 形态）
（实测 `ERR_FILE_NOT_FOUND`）。`regression_fast.py --shot-dir` 也改成截报告页，
设备连拍只在显式给 `--shot-burst` 时才发生。

## 投屏 UI 契约

每个阶段结束追加一个 `dsh-ui` 围栏，让屏幕上始终有"进度 + 证据"：

- 顶部 `steps`：8 阶段，当前阶段 `status:"running"`；
- 中间按阶段选一个：`stat`（数字，如 648/644/4）、`table`（失败用例与根因）、
  `keyvalue`（包版本/sha256）、`progress`（回归 passed/total）；
- 底部 `callout`：本段来源（`live` / `local-staged` / `recorded`）+ 一句话结论。

≥3 节点或含 `table` 时先 `validate_dsh_ui`。正文不复述围栏里的数字。

## 收尾：只输出，不落盘（2026-12-09 起）

演示窗口内不做知识库闭环。收尾按顺序只做三件事，全部发生在会话里：

1. `python3 $DEMO/democtl.py reset --yes`，报残留（设备是否仍是修复版／升级态、包是否被 updater 消费删除、
   证据落在哪个 `runs/<时间戳>`）；
2. 逐段打结论并标来源（`live` / `local-staged` / `recorded`），数字取自本轮 evidence JSON，不凭记忆；
3. 打一份**会后沉淀包**（下面模板），当场只输出，不写盘。

2026-12-09 实测同一轮会话 **11:13 = 演示 6:09 + 收尾 0:50 + 知识库闭环 3:22 + 组稿 0:42**。
闭环单项比半个演示窗口还长；要守住「6 分钟」的口径，闭环必须出窗口。

会后被明确要求闭环时，把沉淀包喂给 `codex-wiki-closure`（复盘 → 知识笔记 → 提交推送），
它需要的就是下面这几行：

```text
title:       演示模式 <case> 第 N 轮：<关键结论>
goal:        用样机 <SN> 跑一遍 demo loop 九阶段，留证并报残留
result:      9/9 · <总用时> · live X / local-staged Y / recorded Z；逐段 <report 数字> → <triage 根因>
             → fix <版本 + sha256> → <MR 状态 + head/merge sha> → smoke <n/n> → ci <结果 + 用时>
             → ota <install_time + pass> → regression <n/n> → done
basis:       <RUN>/evidence/*（repro/smoke/regression/fix/ota + 三张截图）、设备实测
             （param get / bm dump sha256 / updater_result）、glab api
unresolved:  <没演成的段 + 原因；设备离线就写离线>
maintenance: <下次演示前要补的检查，必须可执行>
```

知识库里要补的是「可迁移的判断」，不是流水账：新发现的口径变化、被推翻的旧结论、工具坑。

## 降级矩阵

| 现场故障 | 处理 | 来源改标 |
| --- | --- | --- |
| GitLab 令牌失效（`401 revoked`） | MR 段用 `democtl snapshot --mr` 的快照 | `recorded` |
| Jenkins 不可达 | 门禁本就本地（只展示对照链接） | `local-staged` |
| 设备离线 / 重启不回连 | 先按 `ota-upgrade` 读 `updater_result` 与日志；确实拉不回来才跳过 fix/OTA/regression，`stage ... --degraded` | `recorded` |
| 包与设备版本不匹配（`CheckVersion` 失败） | 不硬刷；换包或换设备，OTA 段标 `recorded` 并口播说明 | `recorded` |
| 回归超时（>2 分钟） | 展示历史结果（8941 修复版 8/8×2、全模块 929/929） | `recorded` |
| 脚本报错 | 不现场 debug：念 runbook 的 canned 输出继续 | `recorded` |

## 常见故障

- **回归 `INCONCLUSIVE` / `0 devices were found`**：共享 `user_config.xml` 的 `<sn>` 是别的板子，
  `regression_fast.py` 会自动复制配置并覆盖 `<sn>`；若仍失败，检查 Windows 侧 `hdc list targets`。
- **模块名不存在**：模块名取运行器 `testcases/<Module>.json`，不是报告里的类名
  （`ActsAACommandPrintSyncTest` 是模块名，`DrawChildrenTest` 不是）。
- **`阶段越序`**：说明上一段没记；先补记，确实要跳用 `--force`（状态卡会标红）。
