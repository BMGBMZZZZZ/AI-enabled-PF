# FT-T01-004 IEC 短路与停运工况（暂停）

PF 24.0.2.0，CPython 3.12.10 x64，`f52677e`。按 `input/commands.md` 执行。`log.txt` 同 `../../spikes/SP-04/output.txt`；同目录另有 `calls-run-1.tsv`、`stderr-run-1.txt`。

- 第 20–24、152–161、306–308 行分别定位 C01、C02 和 C04 的输入。第 411 行记录 18 次短路均执行完成。3 次潮流、18 次短路的返回和有效标志见 `output/options.json`。第 297–305、378–423 行为恢复、退出与日志摘要。
- `output/summary.json` 为执行统计；`warnings.json` 为工作库告警补查；`consistency.json` 为跨工况潮流核对。`hand.csv` 复算 HC-01、HC-02；`temperature.csv` 由故障点电阻相减验证末温；`thermal.csv` 分析热等效电流差异。
- **执行后发现口径冲突。** `output/impedance.csv:9`：LV1 三相最小有效系数约 0.90，案例规定 0.95。相关两条现场数据仅供诊断，未继续调用 PF。见 `../../questions.md:64–72` 与 `../../spikes/SP-04/notes.md`。
