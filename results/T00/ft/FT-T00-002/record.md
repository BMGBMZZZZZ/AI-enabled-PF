# FT-T00-002 独立进程外部启动

PF 24.0.2.0、Python 3.12.10 x64，环境见 `../../env.json`。执行版本 `25fb74f`，恢复 `52758ed`。步骤见 `input/commands.md`。

计时从进入 `GetApplicationExt` 至返回。四次成功，一次异常退出，详见 `log.txt` 第 8、28、48、68、82–89 行。首次初始化空白库的时间计入均值，未返回的调用没有可用的成功耗时。成功样本均值及各次进程号见 `output/summary.json`。

另一次恢复记录见 `../../experiments/E-01/recovery.txt`，未纳入五次样本。
