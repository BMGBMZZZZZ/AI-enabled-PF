# E-12 界面与脚本使用不同实验库

从 `results/T00` 按 `../../FT-T00-006/input/commands.md` 准备解释器与 `PF_HOME`。开始时关闭 PF 界面，确认没有其他引擎。每步核对输出及退出码，遇到异常停下。

```powershell
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-12/script.py prepare
```

脚本创建 `workspace/E-12-gui` 和 `workspace/E-12-engine` 两个空目录。负责人在同一目录下用 PowerShell 启动界面：

```powershell
$gui = (Resolve-Path -LiteralPath 'workspace/E-12-gui').Path
Start-Process -FilePath (Join-Path $env:PF_HOME 'PowerFactory.exe') -ArgumentList ('/general.workspacedirectory "' + $gui + '"')
```

负责人确认已登录实验库，保持窗口打开，不打开任何工程。执行方用脚本库进行两次常规连接：

```powershell
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-12/script.py open
```

负责人反馈有无界面报错及是否需要操作，正常退出整个应用并确认进程已退出。执行方核对两库身份及界面退出日志后，由脚本清理：

```powershell
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-12/script.py close
```
