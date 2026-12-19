# E-03 输入

使用 `../../FT-T00-001/input/commands.md` 的环境。界面关闭，使用本实验独占的空白工作库；每轮由父进程确认原工作进程退出后才创建下一工作进程。

```powershell
& 'experiments/E-00/.venv/Scripts/python.exe' -I -B experiments/E-03/script.py
```

### 首轮清理记录来源（P4）

原脚本在最后一次工作进程退出后清理日志时报 WinError 32，异常在清理分支抛出，未写入当时的 `output.txt`。确认无 PF 会话后，在 `results/T00` 执行下列命令生成 `cleanup.json`，仅为追溯保留。

```powershell
& '.\experiments\E-00\.venv\Scripts\python.exe' -I -B -c "from pathlib import Path;import json,shutil,datetime;import win32file as w;db=Path('workspace/E-03');assert not db.is_junction() and not db.is_symlink() and db.resolve()==Path.cwd()/'workspace'/'E-03';assert all(not p.is_symlink() and not p.is_junction() and (p.is_dir() or p.suffix in ('.txt','.log','.lock')) for p in db.rglob('*'));f=w.CreateFile(str(db/'db/log/User0002.log'),w.GENERIC_READ,0,None,w.OPEN_EXISTING,w.FILE_ATTRIBUTE_NORMAL,None);f.Close();shutil.rmtree(db);row=dict(at=datetime.datetime.now().astimezone().isoformat(),event='cleanup_after_exit',prior_winerror=32,exclusive_read=True,removed=not db.exists());print(row);Path('experiments/E-03/cleanup.json').write_text(json.dumps(row,indent=2)+'\n',encoding='utf-8')"
```
