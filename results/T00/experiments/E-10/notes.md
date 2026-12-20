工程列表只在当前用户和逐层 `IntFolder` 下调用 `GetContents("*.IntPrj", 0)`，另用同样方式找下一层文件夹。`output.txt:12–21` 含用户在内共 22 个节点，首次列举用时 0.564 s，工程数 0 → 1 → 0，前后排序名称的 SHA-256 相同。
`output-folders.txt:12–19`：`Delete()` 返回 0，原工程进了一级 `IntFolder` 内的 `IntRecycle`，`IsDeleted()` 为 1。本机 `IntRecycle` 提供恢复入口，未实测恢复；`IntPrj.Restore` 用于归档工程，不能据此推断可从回收站恢复。
`ClearRecycleBin()` 清理当前用户的整个回收站。仅在独立空库核实唯一条目后调用一次。即时检查仍见更深层条目，触发脚本中止；该次没有传入原句柄，匹配数 0 无法说明子项身份。
`output-verify.txt:13–22`：换进程重连后原工程摘要一致，包含隐藏项复核也未见工程或回收条目。未证明磁盘物理擦除，未再次清空。原始中止证据与复查分开保留。
