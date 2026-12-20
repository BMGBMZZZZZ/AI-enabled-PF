# FT-T00-011 工程清单与回收站

PF 24.0.2.0、CPython 3.12.10 x64。运行版本与步骤见 `input/commands.md`。以下行号指向 `../../experiments/E-10/` 原始文件，合并日志位置见 `output/summary.json`。

- `output.txt:12–21`：从当前用户沿文件夹遍历，工程本身不展开，名称排序后无分隔拼接，按 UTF-8 计算 SHA-256。首次列举 0.564 s；创建和删除后数量和摘要回到基准。`output.txt:22–34` 另核实候选类是否可识别，未创建这些元件。
- `output-folders.txt:12–24`：初始工作库无工程或回收条目。`Delete()` 后普通清单恢复，回收条目内原工程的 `IsDeleted()` 为 1。清空后即时检查仍见一个更深层条目，检查抛出异常，工作进程退出 1。此时未传原对象句柄，不能用 `target_matches=0` 判定条目身份。原始记录无改动。
- `output-verify.txt:13–22`：经确认在原库重连，仅盘点。可见及含隐藏对象两种查询均未见残留，清单与原空库一致。`output-close.txt:1–7`：再次核对旧进程日志与操作范围后移除隔离库。没有再次清空。
- 本机 Python 参考手册 `DataObject.Delete`、`Application.ClearRecycleBin` 说明删除与清空的范围；本机 `IntRecycle` 界面存在恢复操作，能否恢复该工程未实测。`IntPrj.Restore` 适用于归档工程。工程列表一致不能单独证明回收站已清空。
