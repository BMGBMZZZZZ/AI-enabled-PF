"""从 T01 已落盘的逐次测量生成增补；只收录实际存在的属性。"""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def rows():
    files = ["SP-01/output-fields.txt", "SP-01/output-enums.txt", "SP-01/output-motor.txt"]
    files.append("SP-01/output-motor2.txt")
    files.extend(f"SP-{n:02}/output.txt" for n in range(1, 5))
    for name in files:
        source = ROOT / "spikes" / name
        if not source.is_file():
            continue
        for i, line in enumerate(source.read_text(encoding="utf8").splitlines(), 1):
            yield json.loads(line), f"spikes/{name}:{i}"


def collect():
    seen = {}

    def add(cls, key, subject, value, unit, ref, default=False):
        entry = seen.setdefault((cls, key), dict(subject=subject or key, unit=unit.strip(), default="",
                                                  refs=[], values=[]))
        if default:
            entry["default"] = str(value)
        if isinstance(value, list):
            value = value[0]
        if len(entry["values"]) < 14 and str(value) not in entry["values"]:
            entry["values"].append(str(value))
            entry["refs"].append(ref)

    for row, ref in rows():
        event = row["event"]
        if event == "object":
            cls, name = row["readback"]
            add(cls, "loc_name", "创建并核对类、名称", name, "", ref)
        if event == "command":
            cls, name = row["identity"]
            add(cls, "loc_name", "算例命令", name, "", ref)
        if event == "port" and row["reciprocal"]:
            add("StaCubic", "obj_id", "端口反向引用", row["element"].split(".")[-1], "", ref)
        if event == "write":
            action = "专项观察" if "output-motor" in ref else "暂停"
            value = row["readback"] if row["matches"] else f"写入 {row['requested']} 回读 {row['readback']}（不符，{action}）"
            add(row["obj"][0], row["key"], row["description"], value, row["unit"], ref)
        if event == "motor_readback":
            for key, value in row["values"].items():
                add("TypAsmo", key, key, value, "", ref)
        if event == "candidate" and row["eligible"]:
            add("TypAsmo", "i_mode", "输入模式", "模式1起写，模式0收尾：" + "→".join(row["order"]), "", ref)
        if event == "placeholders":
            for key in row["keys"]:
                add("TypAsmo", key, key, "默认电路占位量；不可用于起动或动态仿真", "", ref)
        if event == "contribution":
            add("ComShc", "iopt_mot", "异步电机", f"0 时电机贡献 {row['motor_a']:.6f} A", "", ref)
        if event == "energized":
            add("ElmTerm", "IsEnergized", "拓扑带电状态", row["status"], "", ref)
        if event == "inventory":
            for name in ("case", "grid", "lf", "sc"):
                obj, cls = row["paths"][name].rsplit("\\", 1)[1].rsplit(".", 1)
                add(cls, "loc_name", "工程内对象名称", obj, "", ref)
        if event == "fault" and "fault_id" in row:
            add("ComShc", "GetFaultType", "实际故障编号", row["fault_id"], "", ref)
        if "fields" in row and "obj" in row:
            for key, item in row["fields"].items():
                if item is not None:
                    add(row["obj"][0], key, item["description"], item["value"], item["unit"], ref,
                         "output-fields.txt" in ref or (event == "motor_initial" and row["obj"][1] == "AIPF_default"))
    if (ROOT/"ft/FT-T01-004/output/temperature.csv").is_file():
        temp = "ft/FT-T01-004/output/temperature.csv:2-3"
        add("TypLne", "rtemp", "", "C02 最小：架空线 200、电缆 250；由故障点电阻差复核", "", temp)
        add("TypLne", "alpha", "", "保留默认值；本次 IEC 最小实测等效系数约 0.004/K", "", temp)
        add("ComShc", "iopt_tdef", "", "0 时上述两条路径电阻与类型末温相符", "", temp)
        add("ComShc", "i_lvtol", "", "10% 且标准模式，LV1 三相反算 cmax≈1.10、cmin≈0.90",
            "", "ft/FT-T01-004/output/impedance.csv:5-9")
        add("ComShc", "i_lvtol", "", "SP-04 恢复回读 6%，未按 6% 求解", "", "spikes/SP-04/output.txt:390-397")
        add("ComShc", "iMotor4Min", "", "0 时 C02 F2A 三相电机馈入为零", "", "spikes/SP-04/output.txt:244")
        add("ElmTerm", "m:Skss:A", "", "单相接地 A 相值；保留 PF 口径，未作三相换算", "",
            "spikes/SP-04/output.txt:122-124")
    return seen


def main():
    folder = ROOT / "facts"
    folder.mkdir(exist_ok=True)
    with (ROOT.parent / "T00/facts/pf2024-facts.csv").open(encoding="utf-8-sig") as f:
        header = next(csv.reader(f))
    with (folder / "pf2024-facts-additions.csv").open("w", encoding="utf-8-sig", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(header)
        for i, ((cls, key), item) in enumerate(collect().items(), 141):
            out.writerow([f"F-{i:03}", "N01", item["subject"], cls, key, "；".join(item["values"]),
                          item["default"], "实测", "；".join(item["refs"]),
                          "实测样本；内部模式" + ("；" + item["unit"] if item["unit"] else "")])


if __name__ == "__main__":
    main()
