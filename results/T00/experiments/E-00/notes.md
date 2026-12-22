本机 Windows 11，PF 2024 x64 文件版本 24.0.2.0；启动窗口未读到服务包标识，许可类型读不到。独立工作库脚本启动成功、清理完成（`output.txt` 的 `inventory`、`location`、`startup`、`exit`、`cleanup`）。
选 CPython 3.12.10 x64：已注册且有 PF 接口的最高版本；新建虚拟环境内 `mcp` 2.4.0 可导入，要求 Python ≥3.11（`env.json` 的 `python`、`sdk`）。
OpenCode CLI 2.6.4；从父工作目录发现项目配置，stdio 和目录 Skill 支持依据见 `env.json` 的 `agent`，未做协议互通测试。
首次运行见提交 `5462b39`；其中输出里三次 `Method` 依脚本顺序为工作库、安装目录和活动工程回读。后续脚本显式记录方法名。
