"""保留原始失败；在另一空库单独检查一次启动和释放。"""
import json
from pathlib import Path
import re
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from script import p, start


if __name__ == "__main__":
    failed = p.ROOT / "workspace/E-01"
    db = p.ROOT / "workspace/E-01-recovery"
    target = Path(__file__).with_name("recovery.txt")
    with target.open("x", encoding="utf-8", newline="\n") as p._log:
        p.emit("run", command="python -I -B experiments/E-01/recovery.py", timeout_s=p.LIMIT,
               database="workspace/E-01-recovery")
        event = p.powershell("""
            $e = Get-WinEvent -FilterHashtable @{LogName='Application';Id=1000;
                StartTime=[datetime]'2026-12-19T19:12:21';EndTime=[datetime]'2026-12-19T19:13:00'} |
                Where-Object { $_.Message -match 'python.exe' } | Select-Object -First 1
            $fields = @{event_id=$e.Id; time=$e.TimeCreated.ToString('o')}
            ([xml]$e.ToXml()).Event.EventData.Data | Where-Object Name -In @(
                'AppName','AppVersion','ModuleName','ModuleVersion','ExceptionCode','ProcessId') |
                ForEach-Object { $fields[$_.Name] = $_.'#text' }
            $fields | ConvertTo-Json -Compress
        """)
        fields = json.loads(event)
        p.check(int(fields["ProcessId"], 16) == 37780, "事件与故障进程不对应")
        p.emit("application_error", **fields)
        logs = [f for f in failed.rglob("*.log") if b"37780:" in f.read_bytes()]
        p.check(len(logs) == 1, "未定位实验日志")
        text = logs[0].read_bytes()
        hits = re.findall(rb"(?i)\b(fatal|warning|warn|error|failed|denied|locked|repair|unavailable|corrupt|restriction)\b", text)
        p.emit("log_check", worker=37780, lines=len(text.splitlines()), info=text.count(b" INFO "),
               matched_alerts=len(hits))
        p.check(not hits, "待核对诊断信息")
        db.mkdir(exist_ok=False)
        p.sample(start, db, "recovery")
        p.check(not p.engines() and not p.other_workers(), "还有活动的 PF 会话")
        for path in (db, failed):
            p.check(not path.is_junction() and not path.is_symlink(), "工作库路径异常")
            shutil.rmtree(path)
            p.emit("cleanup", db=path.name, removed=not path.exists())
