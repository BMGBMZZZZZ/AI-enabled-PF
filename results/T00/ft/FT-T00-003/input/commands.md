# E-02 输入

见 `../../FT-T00-001/input/commands.md` 的工作目录、环境变量和虚拟环境。每步先核对上一步结果。常规方式仅指定实验库；内存副本另传 `/inMemory /instance AIPF_T00`。界面指向同一个专用实验库，项目负责人使用同一默认用户并确认无活动工程。

```powershell
& 'experiments/E-00/.venv/Scripts/python.exe' -I -B experiments/E-02/script.py closed
```

项目负责人在 `results/T00` 执行下列命令并确认已登录。不要在其他数据库上做界面共存实验。

```powershell
Start-Process -FilePath (Join-Path $env:PF_HOME 'PowerFactory.exe') -ArgumentList ('/general.workspacedirectory "' + (Resolve-Path 'workspace/E-02').Path + '"')
```

```powershell
& 'experiments/E-00/.venv/Scripts/python.exe' -I -B experiments/E-02/script.py open
```

本次第三个开启组样本异常退出，确认后用 `resume` 仅做剩余样本。正常重跑无此步。项目负责人观察界面影响，正常关闭整个应用，确认进程完全退出后执行：

```powershell
& 'experiments/E-00/.venv/Scripts/python.exe' -I -B experiments/E-02/script.py verify
```
