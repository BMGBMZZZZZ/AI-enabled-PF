# T01 结果索引

[阶段报告](report.md) · [离线复现](reproduction.md) · [授权、故障与勘误](questions.md) · [案例与设计建议](proposals.md)

**按工况找结论，先打开 [by-case.csv](compare/by-case.csv)。** 以 `case_id` 查一行，分开看现场覆盖、原版比较、补比较、运行越限及告警。用 [ikss-check.csv](compare/ikss-check.csv) 查故障点，或用 [issue-trace.csv](compare/issue-trace.csv) 追查差异。下列行号均从 1 开始，CSV 包括表头。没有另行标注的路径相对 `results/T01/`。

## 从问题到原始记录

| 要核实什么 | 先看 | 再查 |
|---|---|---|
| 实跑了哪些工况，哪些被拒绝 | [核心工况](../../cases/suites/core.csv)、[覆盖](ft/FT-T01-007/output/coverage.csv)、[缺陷工况](ft/FT-T01-007/output/negative.csv) | [各批出处和计数](ft/FT-T01-007/output/coverage.json)、[失电与停运](ft/FT-T01-007/output/excluded.csv)、[八倍负荷电压界](ft/FT-T01-007/output/voltage-bound.json) |
| 输入如何落到工程和端口 | [建模对应](modelling-map.csv)、[逐网盘点](ft/FT-T01-007/output/models.csv)、[端口及间隔](ft/FT-T01-007/output/ports.csv) | [原始字段与换算](ft/FT-T01-007/output/field-checks.csv)、[写入与重开](ft/FT-T01-007/output/model-writes.csv)、[零序、末温、外网和限流](ft/FT-T01-007/output/critical-fields.csv) |
| 类、属性、单位和默认值 | [T00 基线](../T00/facts/pf2024-facts.csv)、[T01 增补](facts/pf2024-facts-additions.csv) | [逐条证据](facts/evidence.csv)、[覆盖](facts/coverage.json)、[证据边界及 G1/G2](facts/checks.md)、[两次默认值盘点](ft/FT-T01-001/output/defaults-repeat.csv) |
| 每次写入和命令如何复查 | [逐次写入](ft/write-ledger.csv)、[命令选项来源](ft/command-sources.csv)、[保存与恢复](ft/restorations.csv) | [抽查](ft/write-sample.csv)、[例外](ft/write-exceptions.csv)、[逐批统计及恢复缺口](ft/audit.json) |
| 主表的量从哪里来 | [母线](pf-results/lf_bus.csv)、[支路](pf-results/lf_branch.csv)、[IEC 故障](pf-results/sc_results.csv) | [主表行→结果事件及岛号](ft/FT-T01-007/output/provenance.csv)、[逐次选项](pf-results/options.json)、[全批求解台账](ft/solve-ledger.csv) |
| 支路电流、过载与开路 | [逐端负载率](ft/branch-loading.csv)、[开路端条件复算](ft/open-ports.csv) | [功率和取端说明](spikes/SP-07/notes.md)第 10 节、[覆盖与差额](ft/repeats.json)第 423–750 行、[理想开路电缆](ft/FT-T01-007/output/open-cable.csv) |
| 同名电流、零值和缺测如何区分 | [按方法分列的测量通道](ft/measurement-channels.csv)、[计数与说明差异](ft/repeats.json) | [原始记录示例](spikes/SP-07/output-angles.txt)第 1917–1918、1951–1953 行及 [SP-07 第 9 节](spikes/SP-07/notes.md) |
| 独立比较是否完整 | [原版执行](compare/execution.json)、[明细](compare/compare_detail.csv)、[汇总](compare/compare_summary.csv) | [逐项判据和行号](compare/scope.csv)、[分母与归类](compare/scope.json)、[分字段](compare/by-field.csv)、[极值及并列](compare/extrema.csv)、[舍入与差额](compare/overview.json) |
| 差异为何保留 | [原版差异](discrepancies.csv)、[归因依据](compare/evidence.csv) | [补比较](compare/supplement.csv)、[补充差异](compare/supplemental-discrepancies.csv)、[现场、参考和模型逐行定位](compare/issue-trace.csv) |
| 手算和相互约束 | [手算点](ft/FT-T01-007/output/hand.csv)、[手算等值](ft/FT-T01-007/output/hand-models.csv)、[五条检查](ft/FT-T01-007/output/physics.json) | [相同工况](ft/FT-T01-007/output/equal-cases.csv)、[两相](ft/FT-T01-007/output/two-phase.csv)、[最大最小配对](ft/FT-T01-007/output/minmax.csv)、[柴油机相量](ft/FT-T01-007/output/diesel-vectors.csv) |
| N05 的附加电流、实际端电流和零电压 | [独立电路](ft/FT-T01-005/output/terminal-circuit.csv)、[实测相量](ft/FT-T01-005/output/terminal-phasors.csv) | [邻点电流平衡](ft/FT-T01-005/output/node-balance.csv)、[同母线电源复核](ft/FT-T01-005/output/node-sources.csv)、[数据来源及限制](spikes/SP-05/notes.md) |
| 单相接地端口的预测和事后复算 | [测前登记](ft/FT-T01-007/output/ground-plan.csv)、[逐端结果](ft/FT-T01-007/output/ground-test.csv)、[分相说明](spikes/SP-07/ground.md) | [单路同点比值](ft/FT-T01-007/output/ground-transfer.csv)、[仅零序的端口](ft/FT-T01-007/output/ground-zero.csv)、[无馈入端口和径向分流核查](ft/FT-T01-007/output/ground-test.json)第 93–129 行 |
| 外推千例用哪段时间 | [全批、扫描及逐调用合计](ft/FT-T01-010/output/benchmark.json)、[计时区间](spikes/SP-10/notes.md) | [逐例](ft/FT-T01-010/output/timings.csv)的 `solve_ref` 和[逐点](ft/FT-T01-010/output/scan.csv)的 `ref` 定位求解事件；两表的 `trace_ref` 定位逐调用时序 |
| 能否实际运行 | [逐岛功率平衡](ft/FT-T01-007/output/island-balance.csv)、[电源功率](ft/FT-T01-007/output/source-power.csv) | [电压、负载率](ft/FT-T01-007/output/screen-check.csv)、[机组有功上限](ft/FT-T01-007/output/generator-limits.csv)、[纯变流器限制](ft/FT-T01-007/output/converter-limits.csv) |
| 日志、历史中止及清理 | [进程汇总](ft/audit.json)、[工作进程](ft/workers.csv)、[中止及后续](ft/halts.csv)、[诊断](diagnostics.json) | [工作库](ft/workspace-warnings.csv)、[输出窗口](ft/windows.csv)、[工程去向](ft/projects.csv) |
| 如何独立复核 | [复现说明](reproduction.md)、[文件清单](replay/manifest.csv)、[各步输出数](replay/summary.json) | [回归日志](ft/replay-tests.txt)、[跨进程复测](ft/repeats.json)、[现场版本](ft/history-check.json)、[原件核查](ft/originals.json) |

## 实例：N11-C01 的 LV048 热等效电流

1. [逐工况表第 33 行](compare/by-case.csv) 的 `discrepancy_lines=55` 指向 [差异表](discrepancies.csv) 和 [追溯表](compare/issue-trace.csv) 第 55 行。追溯表第 2–55 行对应原版，第 56–59 行另指补比较；两种比较的 `comparison_line` 属于各自明细表。
2. 此处对应 [原版明细第 2710 行](compare/compare_detail.csv)、[参考第 233 行](../../cases/expected/sc_results.csv)、[PF 主表第 233 行](pf-results/sc_results.csv)。两侧为 43.40058 和 40.78928343 kA。原判据为 2%，[分字段表第 13 行](compare/by-field.csv) 给出同类项。
3. [原始输出第 250–257 行](spikes/SP-07/output-motor.txt) 依次给出选项、窗口、求解、窗口、母线测量、设备测量、观察和结果行。第 254 行的 `ElmTerm:LV048`、`m:Ith`、`kA` 是本条的取数依据。[运行表第 12 行](ft/FT-T01-007/input/runs.csv) 给出首行 9158，故该测量在 [合并日志](ft/FT-T01-007/log.txt) 第 `9158+254−1=9411` 行。
4. [求解台账](ft/solve-ledger.csv) 第 279 行为本次主表来源。`command_line=291` 指向 [命令来源](ft/command-sources.csv)；`write_lines` 中 `shcobj=3601` 指向 [写入表](ft/write-ledger.csv) 第 3601 行，原文第 248 行的对象是 `ElmTerm:LV048`。上一条写入指向 B138B。按故障点全路径和复读选项确认本次对象，不能沿用上次结果。
5. [逐调用时序](spikes/SP-07/calls-motor-1.tsv) 第 1629–1630 行是故障点写入和回读，第 1636–1639 行核实活动工程、算例、运行方式和在役电网。第 1660、1661、1672、1673 行是 `ResetCalculation`、`IsShcValid`、`Execute`、`IsShcValid`。原文第 20、24、249 行核实电网、算例命令和位置，第 252 行记录 `before=0, rc=0, valid=1`。CSV 和 TSV 行号均计表头，调用号比时序行号小 1。
6. 时序第 1681 行是求解后清窗复查的末次取值，结束于现场时间 `19:52:19.113`；原文第 254、255 行的两组测量共九个有值字段，分别记录于 `.201` 和 `.207`，均在第 1722 行下一次写入的 `.225` 之前。时序表可核调用次序和数量，取量名称来自原文。[通道表](ft/measurement-channels.csv)第 120 行为 IEC 母线 `m:Ith`，第 21 行为完整法同名量。两行各举一条完成批次的样本。
7. [恢复表](ft/restorations.csv) 第 48 行可回到原文第 191 行保存值、写入表第 3625–3640 行及原文第 390–391 行整组复读与恢复。求解台账第 628 行同标签来自中止进程，已排除；第 667、712 行为独立复测。可用 `solve_ref` 和 `baseline_ref` 区分。
8. [热等效逐点表第 190 行](ft/FT-T01-007/output/heat-points.csv) 把当次 `m:Ik` 作为条件，另有 [参考等值第 190 行](ft/FT-T01-007/output/peak-thermal-model.csv) 与 [端口合成第 31 行](ft/FT-T01-007/output/feeder-totals.csv)。两侧等值解释差额，原版超差保留。详见 [热效应说明](spikes/SP-07/heat.md)。

## 实例：N03-C02 的 T1 从哪一侧取值

1. [支路主表](pf-results/lf_branch.csv)与[逐端负载率](ft/branch-loading.csv)第 57 行同序。`i_ka` 为高压端 0.0457912 kA；`loading_pct` 为 13.113872%，取自低压端。电流和负载率各自的端口见 `i_port`、`loading_port`。
2. [字段核查表](ft/FT-T01-007/output/field-checks.csv) 第 297 行给出 `T1.typ_id`，第 409–411 行给出容量 20 MVA 以及高、低压绕组的 33、11 kV。每侧用 `Sn/(√3·Un)` 算额定电流，再以实测电流除以各侧额定电流，依次得到 13.086592%、13.113872%。
3. [原文](spikes/SP-07/output-radial.txt)第 531–532 行有两个端口、功率方向、负载率通道和结果；对应[求解台账](ft/solve-ledger.csv)第 157 行和 [FT 日志](ft/FT-T01-007/log.txt)第 4493–4494 行。`different_ports=True` 只说明取端不同。是否过载看 `over_100`，本例为否。
4. N02-C03 T2 和 N02-C05 L3 在逐端表第 37、45 行，`screen_line` 指向[越限筛查](ft/FT-T01-007/output/screen-check.csv)第 7、9 行。若端口断开，另按 `pf_line` 查[开路端表](ft/open-ports.csv)；同一位置并列中立输入和重开回读，`implied_u2_kv` 为推算的设备侧电压。

## 实例：N01-C02 的 B11 单相差额能查到哪里

1. [主表](pf-results/sc_results.csv)第 10、14 行分别是 B11 三相、单相接地；[来源表](ft/FT-T01-007/output/provenance.csv)第 32、36 行对应 [SP-04 原文](spikes/SP-04/output.txt)第 224、266 行。单相峰值和热等效没有独立参考，不能把两种故障的实测比值当成参考值。
2. [原序网复算](ft/FT-T01-007/output/ground.csv)第 6 行保留两项差额。[同点复算](ft/FT-T01-007/output/ground-transfer.csv)第 2 行的 `ground_line=6` 指向该行，`path_line=11` 指向[分流表](ft/FT-T01-007/output/ground-paths.csv)第 11 行 T1 低压端。`reopened_*` 只换用重开的零序网络参数，仍有差额。
3. [仅零序端口表](ft/FT-T01-007/output/ground-zero.csv)第 2–3 行的 `transfer_line=2` 回到同一组复算。L_F2 的 `within_bounds=True` 表示反推的数值落入所检范围。`port_ref` 和实测栏为空，未实测这两个端口。与 [N11-C02 的不符项](ft/FT-T01-007/output/ground-test.csv)第 43 行不同，B11 没有进入端口补测。详见[分相说明第 5 节](spikes/SP-07/ground.md)。

## 复核即时回读和历史缺口

- [写入表](ft/write-ledger.csv) 按工作进程、调用号排列。`call` 和 `read_call` 为两次实际调用号，`trace_ref` 定位写入。`requested_json`、`readback_json` 保留类型；`null` 表示读到空引用，空栏表示没有该记录。浮点请求值非零时，`relative_error=|回读−请求|/|请求|`，未乘 100。`model_line`、`sample_line`、`exception_line`、`restoration_line` 分别指向[正式建网写入](ft/FT-T01-007/output/model-writes.csv)、[抽查](ft/write-sample.csv)、[例外](ft/write-exceptions.csv)、[恢复](ft/restorations.csv)的行号。
- 第 22、23、362 行缺即时回读，`source` 指向异常。第 16、19、20 行有即时回读，实际值与请求值不符。六条均属中止批次。第 3630 行的 `shcobj` 读回 `null`，该行恢复已核实。
- [命令来源](ft/command-sources.csv)第 511–512 行为限次前后两次潮流的复读。`itrlx` 首次来自 `baseline_ref`，限次试验来自写入表第 4353 行，恢复见第 4354 行和恢复表第 69 行。恢复表 `depth` 是同一对象的保存嵌套层次；第 9 行 `later_read_ref` 仅给出中断后另一次进程的观察。

## 各项能力试验

每项记录所在目录均有 `input/commands.md`、`input/runs.csv`、`log.txt`、`output/`。SP 目录的 `output*.txt` 是独立进程记录，`calls-*.tsv` 和 `stderr-*.txt` 按运行表关联。`script.py` 是现场入口，离线检查请使用 [replay.py](spikes/replay.py)。

| 试验 | 现场记录 | 说明或关键结果 |
|---|---|---|
| SP-01 建网、电机与原生接口 | [FT-T01-001](ft/FT-T01-001/record.md) | [方案 A、ADR-007](spikes/SP-01/notes.md)、[电机复算](ft/FT-T01-001/output/motor-check.json) |
| SP-02 重开与回读 | [FT-T01-002](ft/FT-T01-002/record.md) | [说明](spikes/SP-02/notes.md)、[原值和换算](ft/FT-T01-002/output/readback.csv) |
| SP-03 基准潮流 | [FT-T01-003](ft/FT-T01-003/record.md) | [说明](spikes/SP-03/notes.md)、[选项](ft/FT-T01-003/output/options.json) |
| SP-04 IEC、导体温度 | [FT-T01-004](ft/FT-T01-004/record.md) | [低压系数及 KT](spikes/SP-04/notes.md)、[末温实证](ft/FT-T01-004/output/temperature.csv)、[热效应勘误](ft/FT-T01-004/output/thermal-correction.csv) |
| SP-05 离网与完整法 | [FT-T01-005](ft/FT-T01-005/record.md) | [LL-17](spikes/SP-05/notes.md)、[完整法专表](ft/FT-T01-005/output/complete.csv)、[故障前量](ft/FT-T01-005/output/prefault.csv)、[独立电路](ft/FT-T01-005/output/terminal-circuit.csv)、[实测相量复核](ft/FT-T01-005/output/terminal-phasors.csv) |
| SP-06 运行方式与恢复 | [FT-T01-006](ft/FT-T01-006/record.md) | [ADR-008](spikes/SP-06/notes.md)、[逐轮证据](ft/FT-T01-006/output/trials.csv) |
| SP-07 全案例复核 | [FT-T01-007](ft/FT-T01-007/record.md) | [综合分析](spikes/SP-07/notes.md)、[参考实现](spikes/SP-07/reference.md)、[三相相量](spikes/SP-07/vectors.md)、[热等效](spikes/SP-07/heat.md)、[单相与纯变流器](spikes/SP-07/ground.md) |
| SP-08 PFD 往返 | [FT-T01-008](ft/FT-T01-008/record.md) | [步骤与范围](spikes/SP-08/notes.md)、[摘要](ft/FT-T01-008/output/archives.csv)、[跨库比较](ft/FT-T01-008/output/comparisons.csv) |
| SP-09 单线图 | [FT-T01-009](ft/FT-T01-009/record.md) | [图面抽查](spikes/SP-09/notes.md)、[N01](ft/FT-T01-009/output/N01.png)、[N08](ft/FT-T01-009/output/N08.png) |
| SP-10 批量与全母线扫描 | [FT-T01-010](ft/FT-T01-010/record.md) | [计时解释](spikes/SP-10/notes.md)、[逐例](ft/FT-T01-010/output/timings.csv)、[扫描](ft/FT-T01-010/output/scan.csv)、[独立潮流](ft/FT-T01-010/output/batch-model.json) |
| SP-11 调节及求解观察 | [FT-T01-011](ft/FT-T01-011/record.md) | [原选项及变化](spikes/SP-11/notes.md)、[观察](ft/FT-T01-011/output/observations.json)、[基线复原](ft/FT-T01-011/output/baseline.csv) |

## 读表约定

- 同一工况内，潮流按母线或支路名定位；短路还要带故障位置、相制、方法及最大/最小方式。母线总量、故障侧支路量、设备接入端量分开取。功率流入支路为正，分相与容量换算见 [SP-07 第 1 节](spikes/SP-07/notes.md)。
- `complete` 作为进程末事件表示父进程接收了该批；作为短路方法名表示完整法。`halt` 批原文只作诊断。`confidence=C` 仅限验证及上限筛查，`formal_use=False` 禁止正式使用。`B` 也不证明调度可行或保护配合合格。
- 不把未执行、失电、停运、缺少变量、零读数和微小非零残余互换。原版 `rel_pct=nan` 指分母为零，另看绝对差。预测表的“未预测”和试验表的“未评估”分别说明事前未给数值和现场没有对应量。
- [首轮快照](history/sp01-04/README.md) 保留提交 `37f8b62` 的内容。旧报告的相对链接仍以该提交的 `results/T01/` 为基准；移动后的 `ft/`、`spikes/` 等链接可从本页访问。首轮计数与本期重叠，不能相加。旧的 [热效应估算](ft/FT-T01-004/output/thermal.csv) 与 [修正表](ft/FT-T01-004/output/thermal-correction.csv) 同时保留。
