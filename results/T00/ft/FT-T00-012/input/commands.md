# E-11 同库串行启动

按 `../../FT-T00-006/input/commands.md` 配置环境、解释器和 `PF_HOME`，在 `results/T00` 运行。关闭 PF 界面，确认没有其他引擎。新实验使用空的 `workspace/E-11`，下列命令独立执行整个计划：

```powershell
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-11/script.py
```

三组各 10 次，每次均使用新工作进程，常规调用 `GetApplicationExt`，取得应用对象后立即释放。A、B 由 `multiprocessing` 启动；B 在启动前检查日志独占读取。C 用 `subprocess` 启动 `direct.py`。间隔包含收集诊断和进程检查的时间。仅 B 组主动等待日志，全部完成后的独占读取供清理使用。

## 本次暂停和续跑

以下入口只供重建本次记录的执行顺序。每次停下均单独保留证据，复查和负责人确认见 `../../../questions.md`。不得在其他库或新的运行中依次套用这些入口。

| 版本 | `script.py` 后的参数 | 起点 | 输出 |
|---|---|---|---|
| `5e35097` | 无 | A 组第 1 次 | `output.txt` |
| `20d303d` | `resume` | A 组第 6 次 | `output-resume.txt` |
| `2f12f0e` | `continue` | A 组第 7 次 | `output-continue.txt` |
| `6affe8e` | `next` | A 组第 8 次 | `output-next.txt` |

每段首个样本和上一段末尾之间含人工暂停。`calls-*.tsv` 的 `exit_observed` 表示父进程观察到退出，不能当作该调用返回。`stderr-*.txt` 的已处理异常按原始次数单列。复核既有记录时，用 E-05 同一离线命令运行 `archive.py`。
