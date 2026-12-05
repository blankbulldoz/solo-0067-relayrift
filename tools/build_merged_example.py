"""确定性地生成 examples/rehearsal-merged.json（合并事故卷演习材料）。

结构：24 组共享校时束的重叠环（ref 与各组钟域之间），4 个只有跨组证据
才会闭合的冲突，第 24 组的共享校时条目标为必保。重新运行本脚本应产生
完全一致的文件。
"""
import json
from pathlib import Path

TARGET = Path(__file__).resolve().parents[1] / "examples" / "rehearsal-merged.json"

GROUPS = 24
CROSS_PAIRS = [(1, 2), (3, 4), (5, 6), (7, 8)]


def build():
    clocks = [{"id": f"c-{number:02d}", "label": f"第 {number} 组采集钟域"} for number in range(1, GROUPS + 1)]
    calibrations = []
    for number in range(1, GROUPS + 1):
        clock = f"c-{number:02d}"
        calibrations.append({"id": f"s-{number:02d}", "left": "ref", "right": clock, "low": 0, "high": 4,
                             "source": f"第 {number} 组共享校时回执"})
        calibrations.append({"id": f"a-{number:02d}", "left": "ref", "right": clock, "low": 6, "high": 9,
                             "source": f"第 {number} 组本地校时甲"})
        calibrations.append({"id": f"b-{number:02d}", "left": clock, "right": "ref", "low": -10, "high": -7,
                             "source": f"第 {number} 组本地校时乙"})
    for index, (left_group, right_group) in enumerate(CROSS_PAIRS, start=1):
        calibrations.append({"id": f"x-{index}", "left": f"c-{right_group:02d}", "right": f"c-{left_group:02d}",
                             "low": -9, "high": -5,
                             "source": f"跨组比对回执 {index}（第 {left_group}、{right_group} 组之间）"})
    bundles = []
    for number in range(1, GROUPS + 1):
        bundles.append({"id": f"g{number:02d}-share", "cost": 5, "items": [f"calibrations/s-{number:02d}"],
                        "note": f"第 {number} 组共享校时束"})
        bundles.append({"id": f"g{number:02d}-low", "cost": 4, "items": [f"calibrations/a-{number:02d}"],
                        "note": f"第 {number} 组本地处置甲"})
        bundles.append({"id": f"g{number:02d}-high", "cost": 4, "items": [f"calibrations/b-{number:02d}"],
                        "note": f"第 {number} 组本地处置乙"})
    for index in range(1, len(CROSS_PAIRS) + 1):
        bundles.append({"id": f"x-link-{index}", "cost": 2, "items": [f"calibrations/x-{index}"],
                        "note": f"跨组证据束 {index}"})
    bundles[3 * (GROUPS - 1)]["note"] = "第 24 组共享校时束（含必保条目，整束不可停用）"
    return {
        "folio": {"id": "rehearsal-merged", "title": "合并事故卷（二十四组重叠环）",
                  "facts": {"clocks": clocks, "calibrations": calibrations}},
        "plan": {"bundles": bundles, "keep": ["calibrations/s-24"]},
    }


def main():
    payload = build()
    text = json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=False) + "\n"
    TARGET.write_text(text, encoding="utf-8")
    print(f"已写入 {TARGET}（{len(text)} 字节）")


if __name__ == "__main__":
    main()
