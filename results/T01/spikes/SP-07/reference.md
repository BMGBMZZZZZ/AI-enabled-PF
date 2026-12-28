# 参考实现核查：pandapower 3.5.6

**参考侧的峰值电阻、热等效交流项和频率可在源码里直接定位。** 用案例输入独立计算，231 个数值 I″k、191 个 ip 和 191 个 Ith 均能按 5 位小数复现发布表。完整证据见 [序网络汇总](../../ft/FT-T01-007/output/sequence.json)、[初始电流](../../ft/FT-T01-007/output/sequence.csv) 和 [峰值及热效应](../../ft/FT-T01-007/output/peak-thermal-model.csv)。这里核对公开版本与公开结果；没有重跑发布方环境，也没有证据能确认其本机安装包从未修改。

## 1 来源和复核方法

`cases/expected/sc_results.csv` 数值行的 `ref_source` 标为 pandapower 3.5.6。2026-12-27 查验 [e2nIEE/pandapower](https://github.com/e2nIEE/pandapower)，标签 [v3.5.6](https://github.com/e2nIEE/pandapower/releases/tag/v3.5.6) 的 Git 标签对象为 `d648d9c13e2316b72321bb816f9f1c3ee922627d`，指向提交 `fe517927858f8ffb8ef28db5a15f1a175f57dbbd`。下列路径相对于该提交的 `pandapower/`。按提交树核对 Git 文件对象，解码 GitHub Git Data API 返回的 blob 内容，与同标签的原始文件按字节比较。原始站点间歇超时时用同标签 jsDelivr 文件交叉核对。九个对象均核对一致。后续重复访问曾遇连接超时和 API 限流，不影响已取得的版本证据。

| 文件及入口 | 字节数 | Git blob ID | 核查行 |
|---|---:|---|---|
| [auxiliary.py](https://github.com/e2nIEE/pandapower/blob/fe517927858f8ffb8ef28db5a15f1a175f57dbbd/pandapower/auxiliary.py#L2118) | 95863 | `49e0666f75c6246ae468ced38be2e4a93fe52d06` | 2118 |
| [run.py](https://github.com/e2nIEE/pandapower/blob/fe517927858f8ffb8ef28db5a15f1a175f57dbbd/pandapower/run.py#L69) | 31967 | `f85d973682573f061d03fbd3c02c27bc4e6888da` | 69 |
| [build_bus.py](https://github.com/e2nIEE/pandapower/blob/fe517927858f8ffb8ef28db5a15f1a175f57dbbd/pandapower/build_bus.py#L1107-L1122) | 50079 | `dfcd226cc3dd225461ea4795324d7f6f87e086c4` | 739–750、1008–1037、1039–1068、1107–1122 |
| [build_branch.py](https://github.com/e2nIEE/pandapower/blob/fe517927858f8ffb8ef28db5a15f1a175f57dbbd/pandapower/build_branch.py#L1587-L1599) | 82105 | `5dcff8d99060457a3f20bb541349cbe881577412` | 251–263、552、635–666、1539–1548、1587–1599、1624–1625、1653–1669、1697–1716 |
| [pd2ppc_zero.py](https://github.com/e2nIEE/pandapower/blob/fe517927858f8ffb8ef28db5a15f1a175f57dbbd/pandapower/pd2ppc_zero.py#L371-L376) | 32617 | `b4e40301cb871716e3422c0cf06a5b5093981932` | 269–296、331、371–376、540–541、561–586 |
| [shortcircuit/calc_sc.py](https://github.com/e2nIEE/pandapower/blob/fe517927858f8ffb8ef28db5a15f1a175f57dbbd/pandapower/shortcircuit/calc_sc.py#L29-L32) | 10252 | `e9f53a79d3ebe9eaacbd9989afadabaa7ed927df` | 29–32、110–114、130–152 |
| [shortcircuit/ppc_conversion.py](https://github.com/e2nIEE/pandapower/blob/fe517927858f8ffb8ef28db5a15f1a175f57dbbd/pandapower/shortcircuit/ppc_conversion.py#L182-L207) | 14593 | `164065f3298d8d839fcc4ca815ef6eafc26cc53b` | 182–207、299–303 |
| [shortcircuit/kappa.py](https://github.com/e2nIEE/pandapower/blob/fe517927858f8ffb8ef28db5a15f1a175f57dbbd/pandapower/shortcircuit/kappa.py#L37-L75) | 5212 | `d9d7bb11012e523afa01db07b96328a304130d50` | 37–75 |
| [shortcircuit/currents.py](https://github.com/e2nIEE/pandapower/blob/fe517927858f8ffb8ef28db5a15f1a175f57dbbd/pandapower/shortcircuit/currents.py#L217-L231) | 30212 | `bfe427d4f61b8eb3a5551abf1201ff57de502d77` | 56–88、103–128、131–212、217–231 |

对已有的独立上游 Git 副本，可用 `git rev-parse v3.5.6`、`git rev-parse 'v3.5.6^{commit}'` 与 `git ls-tree -rl v3.5.6 -- pandapower/shortcircuit/currents.py` 核对对象和大小，其余文件同理。这里的对象 ID 按 Git 原件计算，与本仓库现场文本的 LF 归一化 SHA-256 分开。上游 [许可](https://github.com/e2nIEE/pandapower/blob/fe517927858f8ffb8ef28db5a15f1a175f57dbbd/LICENSE) 为 BSD-3-Clause。仅核查其数据处理与数学定义，未复制源代码或引入运行依赖；本期离线求解使用 Python 标准库。离线重建不依赖外网。

## 2 哪个环节决定了结果

| 环节 | 直接依据 | 本期影响 |
|---|---|---|
| 参考输入、计算与取整 | `cases/reference/run.py:53–103,105–124`；`cases/reference/export.py:21–26,46–87` | 变流器额定 kA 在中立表保留 6 位；参考电流源由 MVA 计算。潮流用平衡模型，短路另算；取 `tk_s=1`、`lv_tol_percent=10`。参考短路表各电流只保留 5 位，纯变流器部分是解析上限或无馈入预期。 |
| 纯变流器稳态列 | `cases/reference/export.py:69–77` | 最大方式六行把 `Σ k_limit·Sn/(√3·11)` 取五位小数，写入初始和稳态两列。该 `ik_ka` 不能当成独立稳态仿真结果。最小方式的 `ik_ka` 留空。对照 [逐点表](../../compare/ikss-check.csv) 第 68–71、208–210 行。 |
| 极值选择 | `cases/reference/export.py:21–26,61–65` | 选最低和最高电压对象用未取整的母线电压，最高负载率对象按已导出的支路值选择。并列时选择顺序可影响对象名，见 [极值核对](../../compare/extrema.csv)。 |
| 短路电压、温度、分接 | `build_bus.py`、`build_branch.py`、`shortcircuit/calc_sc.py` 表中行 | 低压判别为 **低于** 1 kV；10% 取 1.10/0.90，6% 取 1.05/0.95。其他电压取 1.10/1.00。本组没有恰好 1 kV 的母线。未采用故障前电压叠加时，短路使用额定变比，最小方式电阻按末温和 0.004/K 修正，电动机退出，KT=1。 |
| 三绕组 | `run.py`、`auxiliary.py`、`build_branch.py` 表中行 | 潮流默认 T 型，三绕组励磁损耗分配给高压臂。短路时按各对容量和阻抗先作 KT 修正，再作星形转换。`cases/reference/export.py:62` 的汇总只加线路与双绕组损耗；三绕组损耗在支路表可见。 |
| 零序 | `pd2ppc_zero.py`、`shortcircuit/calc_sc.py`、`shortcircuit/currents.py:103–128` | 本组短路的 π 模型中，Dyn 低压侧有对地通道。外网按对应方式的零序比值，线路零序计充电和末温；与正序串联等值区分。只核对本组有定义的接地故障。 |
| 同步机 | `shortcircuit/ppc_conversion.py` 表中行 | 本组非电站单元的 KG 仍取 `C_MAX`，含最小方式。初始短路按输入定子电阻；峰值的独立等值网络对本批高于 1 kV、小于 100 MVA 的机组用 0.07X。没有给 PF 改写该电阻。 |
| 电流源和峰值 | `shortcircuit/currents.py:131–219`、`shortcircuit/kappa.py` | 本组最大方式采用未另给相角的电流源，按接入点阻抗相角和转移阻抗叠加，取合量的模。峰值为 √2 乘以电压源项的 κ 倍与电流源项之和。方法 C 在 50/60 Hz 系统采用 20/24 Hz 等效频率。近同步机的适用范围见 `calc_sc.py:110–114` 和 `cases/README.md:212–221`。 |
| 热等效 | `shortcircuit/currents.py:222–231` | 固定 f=50 Hz、n=1；令 `a=2 f Tk ln(κ−1)`，则 `m=expm1(2a)/a`，κ>1.99 时发布版另取 m=0。本批参考 κ 最大 1.941146，没有覆盖这个特殊分支。Ith 按总初始电流乘 `√(m+n)` 计算。 |
| 故障容量 | `cases/reference/export.py:81–87` | 每种相制均按 `√3·Un·I″k` 重新换算；不能据导出列推断上游软件对非对称故障的原始变量定义。 |

## 3 证据边界

现场证明的是 PF 命令、状态、实际变量、单位和数值。对 PF 侧的分路峰值，依据本机 `TechRef_CommonResultVariables_ShortCircuit.pdf` §2、式 (5)、(6)、(24)、(25) 建立可检验的电路模型；式 (10) 支持区分热效应 m 与 n。分路选择、等效修正系数、内部插值和交流衰减量均没有直接读取。独立重建与实测的残差见 [SP-07 说明](notes.md)。源码确认的处理只适用于上述参考版本与选项，无权据此判定哪一侧符合标准原文。

## 4 用 PyPI 的两个发行包复核源码

**第 1 节的九个文件在 wheel 和源码包中逐字节相同，按原字节计算的 Git blob ID 也都与固定提交一致。** 2026-12-28 从 PyPI 查询 `pandapower` 3.5.6 的发布元数据，分别核对以下两个文件的长度和 SHA-256。只在内存中读取包，未安装或执行其代码。版本分别由 wheel 的 `METADATA` 和源码包的 `PKG-INFO` 核实。网络访问中曾出现 TLS 握手超时，随后按已取得的发行文件地址和摘要核实。两份包均不随本项目分发；这项旁证不参与 32 步离线重建。

| PyPI 文件 | 字节数 | SHA-256 |
|---|---:|---|
| `pandapower-3.5.6-py3-none-any.whl` | 5664256 | `b6d15d0d506136fd0b8d58a18c2e05ad4947fe1c8d5db2b74c9615cbb473c877` |
| `pandapower-3.5.6.tar.gz` | 5345259 | `41820e7f365ed76e71d82adb7063006a44c4b4d21c3012fc382e83e8f5e32cd8` |

下表相对 wheel 内的 `pandapower/`、源码包内的 `pandapower-3.5.6/pandapower/`。逐文件核对第 1 节的长度、Git 对象和行号范围；另将 SHA-256 的 URL 安全 Base64 编码去掉末尾填充，与 wheel 中 `pandapower-3.5.6.dist-info/RECORD` 的 `sha256=` 后缀及对应字节数核对。行数按 UTF-8 解码后 `splitlines()` 统计。摘要计算不转换换行符。

| 相对路径 | 行数 | 两个发行包内文件共同的 SHA-256 |
|---|---:|---|
| `auxiliary.py` | 2427 | `61fb26009bea6f168c32016531294fd0d11343917a8f368dd66ff3249897b296` |
| `run.py` | 553 | `3315cf4973fc21bc4169b6e3d78cd5bd668e08c7bdc20cf54b24b6bada798670` |
| `build_bus.py` | 1122 | `cadedacbceb376649a6aae69d0e75a1bcbae63b8dd614c3607b9005d6fba8616` |
| `build_branch.py` | 1793 | `d951d6d0e0e7518c193e9b40daa72030139cad9ae922c50b04b005e53fe7a3f6` |
| `pd2ppc_zero.py` | 774 | `ad82e9b453dbfd11164450e728e96ca1fe619b13ac873d5265c6f3d85520095a` |
| `shortcircuit/calc_sc.py` | 263 | `2423be47603124115f63ba11a50689fb34f9baaaf5f285967639d4137b26a8d4` |
| `shortcircuit/ppc_conversion.py` | 326 | `85a6259c6db9d769a4ee5bbb9350ce85dc7c5480e89f9dc123261f83060c4ca5` |
| `shortcircuit/kappa.py` | 127 | `f48c4287ab92271a5277e6e1be5921cf0b231d836e3289b3778b88bb09c291e4` |
| `shortcircuit/currents.py` | 663 | `ea764661c27ec0f1c84c766892e462fe92ab0ca06906dabf89e165f9a0c73077` |

例如，从 wheel 只读取得 `pandapower/shortcircuit/currents.py` 的字节串 `data`，核对 `len(data)=30212` 和本表末行；用 `hashlib.sha1(b"blob 30212\0" + data).hexdigest()` 可对应第 1 节的 `bfe427d4…`。该文件第 225–231 行给出第 2 节所述的热效应计算。这里核实的是两种公开发行物中的文件身份，发布参考结果时的实际安装环境仍未取得。
