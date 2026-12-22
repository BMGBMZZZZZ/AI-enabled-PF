在 `results/T00` 设置 `PF_HOME=<PF_HOME>`，用 `py -3.12 -I -B experiments/E-07/script.py` 运行，使用本机 `pypdf==6.9.2`。输出在仓库外 `<WORKSPACE>/_ref/pf2024/`。
只读打开 `<PF_HOME>/datascheme.db`，按 Build 和类 ID 联接，生成 `attributes.csv`。两个内置版本分别为 1,048 类、32,231 条属性和 1,076 类、33,380 条属性；跨版本去重为 1,081 个类名、33,512 个类名与属性名组合，分版本统计见 `output.txt:2`。
`<PF_HOME>/Help/PythonReference_en.pdf` 用 `pypdf` 逐页转为带 PDF 页码的 `python-reference.txt`，按接口名称检索，见 `output.txt:3`。
