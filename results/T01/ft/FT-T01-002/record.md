# FT-T01-002 持久化核对

PF 24.0.2.0、CPython 3.12.10 x64，`7638da6`。按 `input/commands.md` 在新工作进程打开原工程，核对接线，逐字段反算。`log.txt:1–20` 为环境及对象，`21–291` 为 133 项读回，差异 0。`292–303` 停用、恢复、退出，窗口与工作库无警错。`log.txt` 与 `../../spikes/SP-02/output.txt` 相同。原始调用及标准错误见同目录 `calls-run-1.tsv`、`stderr-run-1.txt`。`output/readback.csv` 按原文行号列出逐字段证据。
