# FT-T01-004 IEC 短路与停运工况

PF 24.0.2.0，CPython 3.12.10 x64，`f52677e`。按 `input/commands.md` 执行。`log.txt` 同 `../../spikes/SP-04/output.txt`；同目录另有 `calls-run-1.tsv`、`stderr-run-1.txt`。

- 第 20–24、152–161、306–308 行分别定位 C01、C02 和 C04 的输入。第 411 行记录 18 次短路均执行完成。3 次潮流、18 次短路的返回和有效标志见 `output/options.json`。第 297–305、378–423 行为恢复、退出与日志摘要。
- `output/summary.json` 为执行统计；`warnings.json` 为工作库告警补查；`consistency.json` 为跨工况潮流核对。`hand.csv` 复算 HC-01、HC-02；`temperature.csv` 由故障点电阻相减验证末温；`thermal.csv` 保留首轮估算，`thermal-correction.csv` 修正指数。当前热等效结论和单相系数的独立复算分别见 `../FT-T01-007/output/thermal.csv:2,4`、`../FT-T01-007/output/sequence.csv:17`。
- **低压系数复核。** `output/impedance.csv:5,9`：LV1 三相反算 `cmax/cmin≈1.10/0.90`。项目负责人确认保留 +10% 下的三相和单相接地结果；案例文字 0.95 的离线对照见 `case_text_*` 列。首轮仅反算三相。全网复盘用原始单相电流和独立序网反推 c≈0.89999998，未补跑 PF。见 `../../questions.md:64–80,124` 与 `../../spikes/SP-04/notes.md`。
