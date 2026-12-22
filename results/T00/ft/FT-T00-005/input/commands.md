# E-04 输入

使用 `../../FT-T00-001/input/commands.md` 的环境。仅使用独立实验库；需要项目负责人确认允许终止实验工作进程。先完成一次正常连接，父进程仅在启动调用未返回、子进程加载指定安装下 PF 模块时终止自己的子进程。

```powershell
& 'experiments/E-00/.venv/Scripts/python.exe' -I -B experiments/E-04/script.py
```

本次首轮管道异常由最外层捕获，使用 `finish-first` 从首次重连继续。正常重跑无此步。
