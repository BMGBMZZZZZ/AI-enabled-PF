# E-13 输入与复核

在 `results/T00` 按 `../../FT-T00-006/input/commands.md` 准备解释器和 `PF_HOME`，确认界面关闭、无其他引擎、`workspace/E-13` 不存在。现场执行版本 `5bbbdfd`。

```powershell
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-13/script.py
```

仅使用本次新建的专用库。输入取 `experiments/network.py` 的 `build` 和 `loadflow`，与 E-05 相同。提交基准，停用工程，释放进程。每次新进程核对基准后发出就绪通知。父进程以自己创建的进程句柄核实模块，收到目标调用开始、尚无结束通知时才终止。中断目标依次为两轮循环中的 `ComLdf.Execute` 和在研究工况目录创建 `IntCase` 的 `CreateObject`。出现未预期异常时保留现场。

以下为已提交原始数据的离线复核，不启动 PF。要求 Git 可从当前会话找到；从 Git 读执行提交的脚本内容计算摘要。

```powershell
$env:Path = '<GIT_CMD>;' + $env:Path
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-13/verify.py
& 'experiments/.venv/Scripts/python.exe' -B experiments/check_records.py
```
