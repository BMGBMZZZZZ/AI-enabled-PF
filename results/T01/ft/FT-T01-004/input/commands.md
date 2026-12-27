# SP-04 现场与离线证据

沿用 FT-T01-001 环境，普通权限，工作目录 `results/T01`，`f52677e`。读取 `cases/networks/N01_RAD.json`、`cases/suites/core.csv:2,3,5` 和 FT-T01-002 已核对的工程。命令原值和回读见 `../output/options.json`。以下是现场入口。项目负责人确认低压系数后仅执行下文离线步骤，未重跑现场入口。

```powershell
& 'spikes/.venv/Scripts/python.exe' -I -B -X utf8 spikes/SP-04/script.py
```

以下从仓库根目录整理已记录的输出。离线步骤不导入 PF，使用原版比较程序和完整参考目录。最初的结果和对比已移至 `history/sp01-04`，其 `compare/scope.csv` 仅按工况号摘录，并保留原明细行号。`warnings.json` 另由本机日志按进程、时刻、分类与 `diagnostics.json` 匹配，只记风险及失电关键词命中情况；原件不公开。

```powershell
py -3.12 -I -B -X utf8 results/T01/spikes/evidence.py
py -3.12 -I -B -X utf8 cases/tools/compare.py cases/expected results/T01/history/sp01-04/pf-results results/T01/history/sp01-04/compare
py -3.12 -I -B -X utf8 results/T01/spikes/SP-04/crosscheck.py
py -3.12 -I -B -X utf8 results/T01/spikes/facts.py
```
