`output.txt:69–86`：写 `IntPrj.pPrjSettings` 引用的 `SetPrj.cspqexp`，M 改为 k 后，`ElmLod.plini` 从 3 MW 变为 3000 kW，`ElmLne.dline` 仍为 2 km。`IntPrj` 自身同名字段仍显示 M，不能用它代替实际属性单位。
`output.txt:76–105`：`SetAttributeModeInternal(1)` 并以 `IsAttributeModeInternal()` 确认，两种显示下均读到 3 MW、2 km。内部写入 3，回到显示模式为 3000 kW。已恢复原模式和显示设置，重算潮流并清理（第 106–125 行）。
建议在独立工作进程内保存原模式、切到内部访问并回读，对每个字段读取 `GetAttributeUnit()`，按量纲明确换算到规范第 5.1 节的单位；写入做逆换算和回读，未知单位停止，最后恢复原模式。仅实测上述负荷和线路字段。
