# SP-08 输入与命令

沿用 [FT-T01-001 环境](../../FT-T01-001/input/commands.md)，工作目录 `results/T01`。输入为 N02、N07 的中立网络、`cases/suites/core.csv` 正常工况及已建源工程。导出文件均为本次生成，位置 `workspace/roundtrip/`，逐个摘要见 `../output/archives.csv`。历史命令及版本见 [runs.csv](runs.csv)，前两步在 `t01-pf`，后两步在 `t01-import`。

```powershell
& 'spikes/.venv/Scripts/python.exe' -I -B spikes/SP-08/script.py fields
& 'spikes/.venv/Scripts/python.exe' -I -B spikes/SP-08/script.py run
& 'spikes/.venv/Scripts/python.exe' -I -B spikes/SP-08/script.py load
& 'spikes/.venv/Scripts/python.exe' -I -B spikes/SP-08/script.py recalculate
```

`load` 要求全新空库，已有导入副本不得再次首导。离线命令 `py -3.12 -I -B -X utf8 spikes/SP-08/roundtrip.py`。仅当本机两份原件仍在时加 `--local` 核验文件字节，不连接 PF。
