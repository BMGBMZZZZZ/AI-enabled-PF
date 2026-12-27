# T01 能力验证报告：停止点 1（SP-01 至 SP-04）

| 项目 | 内容 |
|---|---|
| 执行代理 / 日期 | OpenCode，GPT-6.3 Astra，2026-12-26 |
| 分支 / 现场提交 | `task/T01-capability-spikes`；建网 `0313efe`、回读 `7638da6`、基准潮流 `6e2c709`、短路 `f52677e`，各 `spikes/SP-xx/output.txt:1` |
| 环境 | PF 24.0.2.0，CPython 3.12.10 x64，普通权限，专用库 `t01-pf`；各现场输出第 1–15 行 |
| 范围 | N01 建网、持久化核对、基准潮流和 IEC 短路；提交至停止点 1，等待 `reviews/T01-review-1.md` |

## 1 结论

**SP-01 至 SP-04 已完成，提交停止点 1 验收。** N01 已建成，跨进程回读 133 项，差异 0；C01 潮流 47 项均在限差内。18 次短路均取得本次有效结果，18 个 I″k 与参考值相符。HC-02 较手算偏差 −0.000217%。C01 两项热等效电流超差，C04 两条失电对象的列示方式不同，见第 3、5 节、`compare/scope.json` 和 `ft/FT-T01-004/output/hand.csv:3`。ADR-007 建议保留原生 API，依据见 `spikes/SP-01/notes.md:24–28`。

**低压系数问题已按项目负责人确认的口径处理。** 本轮保留 +10% 容差下 `cmax/cmin=1.10/0.90` 的现场结果。LV1 最小三相短路实测 18.886843 kA，参考 18.88684 kA；同阻抗下按案例文字的 0.95 复算为 19.936112 kA，约高 5.56%。见 `compare/compare_detail.csv:620`、`ft/FT-T01-004/output/impedance.csv:5,9` 和 `questions.md:74–80`。确认后只更新离线证据，未重跑 PF。

## 2 验收项逐条自查

“满足”只表示下表限定的本轮证据已具备。整项验收由任务方判定。

| 验收项 | 结果 | 依据与范围 |
|---|---|---|
| T01-A01 | 未满足 | 仅 N01；`spikes/SP-01/output.txt:257`，`spikes/SP-02/output.txt:291` |
| T01-A02 | 未满足 | N01 的 81 行映射和 133 次字段核对见 `modelling-map.csv`、`ft/FT-T01-002/output/summary.json` 末尾；其他网络待做 |
| T01-A03 | 未满足 | 只核查 HC-01、HC-02；`ft/FT-T01-004/output/hand.csv:2–3` |
| T01-A04 | 未满足 | 只执行 N01-C01、C02、C04，见 `compare/scope.json`；其余正常工况不在本轮范围 |
| T01-A05 | 未满足 | 本次 4 项均归类，见 `discrepancies.csv:2–5` 和 `spikes/SP-04/notes.md`；每类样本不足 3 项，其他工况未开展 |
| T01-A06 | 未满足 | 仅第 2 条的 N01 部分，C01 与 C02 潮流相同，见 `ft/FT-T01-004/output/consistency.json`；其余网络未测 |
| T01-A07 | 未满足 | ADR-007 建议见 `spikes/SP-01/notes.md:24–28`，ADR-008 尚未涉及 |
| T01-A08 | 未满足 | 未执行 SP-05，见第 6 节 |
| T01-A09 | 未满足 | 未执行 SP-08 至 SP-10，见第 6 节 |
| T01-A10 | 满足 | 现场版本与工况、命令见各记录 `input/commands.md` 和 FT-T01-003、004 的 `output/options.json`；没有按参考值调参、改选项或容差。案例低压系数的配对问题见第 5 节 |
| T01-A11 | 满足 | 本轮范围、路径及工程清单见第 6、9、10 节 |
| T01-A12 | 满足 | `diagnostics.json` 和 `ft/processes.csv:2–9` 含历史中止、退出与警告；各 SP 下有标准错误及毫秒时序，首次归档补查单列 |
| T01-A13 | 未满足 | 正式阶段写后核对齐全；历史 M2 首次切换被 ERROR 打断，见 `questions.md:34–49`。正式样本：SP-01 原文第 60、63、66、77、78、79、129、130 行，SP-04 第 199、201、207、208 行 |
| T01-A14 | 满足 | N01 外网及零序见 `spikes/SP-02/notes.md`；`spikes/SP-04/output.txt:153–161` 和 `ft/FT-T01-004/output/temperature.csv` 验证末温。无零序替代 |
| T01-A15 | 未满足 | SP-11 尚未执行，见第 6 节 |

## 3 现场验证

| 记录 | 本轮结果 |
|---|---|
| [FT-T01-001](ft/FT-T01-001/record.md) | 电机类型先在模式 1 建立自洽额定点，再切换到模式 0。`spikes/SP-01/output-motor2.txt:131,139,148–153` 电机 I″k 实测 331.492987 A，手算 331.492978 A，5 倍时实测 276.244156 A，复原后参数无变化。正式建网的 153 次写入见该记录 `output/summary.json:43–71` |
| [FT-T01-002](ft/FT-T01-002/record.md) | 新进程重开核对，`output/readback.csv` 保留原值、单位和换算；最小外网容量 900 MVA 见 `spikes/SP-02/output.txt:56` |
| [FT-T01-003](ft/FT-T01-003/record.md) | `compare/compare_summary.csv:2–3`，母线 12 项、支路 35 项无超差。命令保存、执行及恢复见 `spikes/SP-03/output.txt:22–31,63–73` |
| [FT-T01-004](ft/FT-T01-004/record.md) | `spikes/SP-04/output.txt:411`：18 次执行、失败 0、未评估 0。HC-01 最小等效未乘 KT；HC-02 最大实测 10.196677897 kA。`TypLne.rtemp` 200/250 °C，实测换算系数约 0.004/K，保留 `alpha≈0.00403/K`。复算见记录的 `output/hand.csv:2–3`、`output/temperature.csv:2–3`，事实增补见 F-218、F-219、F-274、F-279 |

## 4 单元测试和离线核对

本轮无产品单元测试。历史离线替身检查见 FT-T01-001 的 M2 续跑段，不计入现场次数。离线归档、字段集合核对、对比和公式复算命令见 [FT-T01-004 输入](ft/FT-T01-004/input/commands.md)。`compare/compare_detail.csv` 和 `compare/compare_summary.csv` 保留原程序对完整参考目录的输出；`compare/scope.csv` 保留本轮所有比较行与原行号。`compare/scope.json` 区分本轮 172 项和范围外 679 条缺失记录。对比程序在工况键存在时按字段计数，缺少整行时按键计数。

对照暂停版 `a31927c`，`pf-results/sc_results.csv:2–19` 的数值和等级、两张潮流表、`compare/` 的明细和汇总、`discrepancies.csv` 的归类均未改变。`ft/FT-T01-004/output/impedance.csv:2–11` 保留原来的离线复算值（`case_text_*` 列），并列出项目确认口径下的复算值。增补事实及证据位置见 [事实表](facts/pf2024-facts-additions.csv) 第 2–205 行。

## 5 与规范或预期不符的地方

- `cases/README.md:247` 与 `docs/03-design-spec.md:271–272` 混用了两组低压容差下的系数。项目负责人提供的依据是 DIgSILENT 说明与 pandapower 源码；本机实测见 `spikes/SP-04/output.txt:246–255,287–296`。保留 C02 LV1 三相和单相接地的结果，`pf-results/sc_results.csv:13,17` 相对暂停版 `a31927c` 仅更新备注，仍为 B 级。此项属于说明问题，未计入数值超差。建议见 [proposals.md](proposals.md)。
- `compare/compare_detail.csv:597,603` 的 B11、F2A 热等效电流相对偏差为 −2.381%、−7.636%。离线估算显示两侧交流热效应处理有差别；没有核实内部算法分支。第 40、372 行的两项缺失来自 C04 的失电对象。详细依据见 `spikes/SP-04/notes.md`。

## 6 没做或没验证的内容

未核对 IEC 60909-0:2016 与 GB/T 15544.1-2023 原文。未在 PF 上试算 +6% 组合或单独设定 0.95，未从单相故障独立反推系数（`questions.md:74–80`）。未试电机模式 2 或方案 B；默认转速、转矩和电路参数只作占位，不可用于起动或动态仿真，Ib 仅记录。未验证第三方包完整初始化及直接取结果能力。没有进入 SP-05 至 SP-11，没有执行其他网络或未列入本轮的工况。

## 7 遇到的问题和依赖

`questions.md` 依次记录首次父进程读归档失败、`cosn` 读值不符、第一次 M2 参数错误和恢复回读缺口，历次授权后才续跑。首次 M2 的具体错误参数仍未知。`f52677e` 将时序文件的末次调用标记和电机专项观察列表分开，避免同名变量覆盖；v0.2 专项没有出现 ERROR，未触发该例外。

`ft/processes.csv` 分列告警、错误、退出码、调用与释放超时。每次工作进程标准错误中有两条 `0x80000004` 通知，保留原计数；未发生启动崩溃或释放超时。M3 有两条压缩包定位 WARN。SP-04 库告警 5 条、窗口警告 3 条，详见 `ft/FT-T01-004/output/warnings.json` 和 `spikes/SP-04/output.txt:317,365,374`。本轮正式阶段无工作库 ERROR。

仅隔离试验环境安装 `ieeh-powerfactory-tools` 3.4.1（BSD-3-Clause，用于连接评估）及 `pywin32` 312（PSF，用于环境与进程诊断）。完整版本与许可清单见 `spikes/SP-01/output-fields.txt:6`。未引入产品依赖。离线本机文档定位使用已有 PDF 阅读库；未提交厂家手册、原库或原始库日志。

## 8 停止点与后续建议

`questions.md:64–80` 保留 SP-04 暂停原因与解除决定。建议任务方在设计定稿前核对标准原文、统一低压系数表。未改 `cases/`、设计规范或预期结果。停在停止点 1，等待 `reviews/T01-review-1.md`。

## 9 清理

`AIPF_T01_FIELDS`、`AIPF_T01_ENUMS`、`AIPF_T01_MOTOR`、`AIPF_T01_MOTOR2` 已核对删除，保留在专用库回收站。证据依次见 `spikes/SP-01/` 的 `output-fields.txt:61`、`output-motor.txt:20`、`output-motor2.txt:19,156`。`AIPF_N01_RAD` 已停用，保留供验收复核及后续获授权的工作使用。`spikes/SP-04/output.txt:378–423` 记录恢复、退出及占用复查。

## 10 自查表

| # | 自查项 | 是 / 否 |
|---|---|---|
| 1 | 仅当前任务授权范围 | 是 |
| 2 | 未改受保护路径，附分支差异统计 | 是 |
| 3 | 逐项列出验收项状态和证据 | 是 |
| 4 | 报告数值可定位至原文或复算结果 | 是 |
| 5 | 现场验证和离线检查分列 | 是 |
| 6 | 列明没做或没验证的内容 | 是 |
| 7 | 未放宽容差、修改判据或期望、删减测试 | 是 |
| 8 | 未提交手册、属性目录、许可信息、本机路径或账号 | 是 |
| 9 | 清理结果和保留原因已列明 | 是 |
| 10 | 文件、任务编号和提交说明按仓库命名 | 是 |

附：[分支差异统计](branch-stat.txt)。基线 `4545f2d`，在停止点 1 的交付内容提交后执行 `git diff --stat main...HEAD`，最后一笔提交仅更新统计附件。核对摘要时按各 `summary.json` 的 `sha256_lf` 字段统一换行；`core.csv` 原件使用 CRLF，按 LF 复核一致，案例文件未改。
