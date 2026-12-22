# FT-T00-004 释放后再连接

PF 24.0.2.0、Python 3.12.10 x64，执行版本 `aa25157`。见 `../../env.json` 和 `input/commands.md`。

同进程内释放应用对象并再次获取，三次均返回 7000；新进程获取三次均成功。`output/summary.json` 的 `line` 指向 `log.txt` 的错误原文和成功记录。进程退出见第 25、45、69、89、113、133 行。

外层清理遇到 WinError 32，确认日志可独占读取后完成删除，见 `../../experiments/E-03/cleanup.json`。
