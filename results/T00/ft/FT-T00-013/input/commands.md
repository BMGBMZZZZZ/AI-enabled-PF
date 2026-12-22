# E-12 界面与脚本使用不同实验库

从 `results/T00` 按 `../../FT-T00-006/input/commands.md` 准备解释器与 `PF_HOME`。开始时关闭 PF 界面，确认没有其他引擎。每步核对输出及退出码，遇到异常停下。

```powershell
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-12/script.py prepare
```

脚本创建 `workspace/E-12-gui` 和 `workspace/E-12-engine` 两个空目录。负责人在同一目录下用普通、未提权的 PowerShell 启动界面。遇到提升权限提示时取消并报告，不改变系统、兼容性或安装设置。

```powershell
if (([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)) { throw '请换用普通 PowerShell' }
if (Get-Process -Name PowerFactory,PFEngine -ErrorAction SilentlyContinue) { throw '仍有 PF 进程，请先正常退出' }
$gui = (Resolve-Path -LiteralPath 'workspace/E-12-gui').Path
Start-Process -FilePath (Join-Path $env:PF_HOME 'PowerFactory.exe') -ArgumentList ('/general.workspacedirectory "' + $gui + '"')
```

负责人确认已登录实验库，保持窗口打开，不打开任何工程。执行方在原有普通用户会话中复查进程的完整性级别、安装路径、启动参数、专用库日志和接口来源。按路径核实本次可见进程，进程号仅用来关联本次日志以及检查实验期间界面是否更换。预检通过后用脚本库进行两次常规连接：

```powershell
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-12/script.py open
```

负责人反馈有无界面报错及是否需要操作，正常退出整个应用并确认进程已退出。执行方核对两库身份及界面退出日志后，由脚本清理：

```powershell
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-12/script.py close
```

## D1 诊断采集

`51f0b93` 暂停后，在同一任务虚拟环境、同一普通用户权限下执行 `eb8c9cd`：

```powershell
& 'experiments/.venv/Scripts/python.exe' -I -B experiments/E-12/diagnose.py
```

诊断仅导入接口，不调用 `GetApplicationExt`。`experiments/E-12/workspace/<快照编号>/` 是忽略提交的本机原始记录目录，含 `whoami /groups` 的完整性行、执行方信息、CIM 进程快照、未截断的 `Format-List` 输出、安装目录和模块位置。`experiments/E-12/<快照编号>/` 为脱敏副本。CIM 返回空值时原样记录；独立的进程映像查询只作诊断，不代替预检。

若当前窗口无法读取界面进程的命令行，负责人在与当前 PF 界面同权限的已有 PowerShell 中补录。将下面的 `<快照编号>` 替换为本次已有的编号。文件只保存在本机；不要把原始输出粘贴到公开仓库。关联时核对进程号和创建时间，进程已换时保留原样，不能用新进程的命令行填旧记录。

```powershell
$out = (Resolve-Path -LiteralPath 'experiments/E-12/workspace/<快照编号>').Path
Get-CimInstance Win32_Process -Filter "Name LIKE 'PowerFactory%' OR Name='PFEngine.exe'" |
    Format-List ProcessId,SessionId,@{n='Created';e={$_.CreationDate.ToString('o')}},ExecutablePath,CommandLine |
    Out-File -LiteralPath (Join-Path $out 'admin.txt') -Width 32767 -Encoding utf8 -NoClobber
```

## D2 对照和 D3 恢复

- 将 `executor.json` 中的执行方权限、会话和目标版本与 `processes.json` 的进程权限、会话、属主、`OriginalMatch` 对照。原比较使用 CIM 的 `ExecutablePath`，空值与文件名不相等。用 `QueryFullProcessImageNameW` 和 `os.path.samefile` 交叉核实安装，按映像文件读取版本。结果见快照内的 `d2-comparison.json`。
- 两库的设备号和文件标识须与 `workspace/E-12.json` 中 `prepare` 的记录一致。核实脚本库为空，按 `experiments/session.py` 中的 `HEADER` 解析界面库的 `*.log`，只按进程号计数，见 `d2-workspaces.json`。不能将前一次打开界面的日志计入本次。
- 权限不同时，负责人先保存工作、正常退出原界面，再按上面的普通 PowerShell 命令用原界面库登录。执行方保持未提权，不重复 `prepare`。不得强行退出界面，不调整安装、系统权限或预检判据。
