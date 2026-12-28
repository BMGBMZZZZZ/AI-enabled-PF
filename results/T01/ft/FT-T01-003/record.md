# FT-T01-003 N01-C01 平衡潮流

PF 24.0.2.0、CPython 3.12.10 x64，`6e2c709`。按 `input/commands.md` 运行。`log.txt` 与 `../../spikes/SP-03/output.txt` 相同。第 20–31 行核实工程、保存并设置命令、清除旧结果、求解和核对窗口。返回 0，有效标志 0→1。第 32–62 行为母线、支路、电机 PQ 和分接头实测；第 63–81 行为设置恢复、停用、访问模式复核和退出。窗口和工作库无警错。`output/summary.json` 含输入摘要与计数，`output/options.json` 保留命令原值、请求值和回读。诊断文件在 `../../spikes/SP-03/`。
