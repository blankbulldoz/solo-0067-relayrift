"""Turn raw joint-witness search results into the four handoff verdicts."""

VERDICTS = {
    "confirmed": "复发已证实",
    "possible": "可能复发",
    "excluded": "排除",
    "insufficient": "材料不足",
}


def _binding_text(binding, roles):
    return "、".join(f"{role}→{binding[role]}" for role in roles if role in binding)


def assemble(entry, review, report):
    roles = review["roles"]
    conditions = review["conditions"]
    basis = []
    if report["material"] == "conflict":
        return {"verdict": "insufficient", "verdict_label": VERDICTS["insufficient"],
                "basis": [f"修订 {entry['revision']} 自身存在矛盾环，时序推断已暂停，无法复核时差条件。",
                          report.get("reason", "")],
                **{key: report[key] for key in report if key != "reason"}}
    if report["material"] == "incomplete":
        missing = "、".join(report.get("missing_events", [])) or "（未列出）"
        return {"verdict": "insufficient", "verdict_label": VERDICTS["insufficient"],
                "basis": [f"固定修订 {entry['revision']} 中缺少候选事件：{missing}。",
                          "材料不足，不能对角色绑定作出支持或排除。"],
                **{key: report[key] for key in report if key != "reason"}}

    witnesses = report["witnesses"]
    if report["status"] == "interrupted":
        if witnesses:
            basis = [
                f"已检查 {report['nodes_visited']} 个部分绑定、{report['leaves_checked']} 个完整排布，"
                "到点仍未查完；目前已找到满足全部时差条件的同一组联合绑定，先按“可能复发”交班。",
                "已证实的联合见证（示例）：" + _binding_text(witnesses[0]["binding"], roles),
                "这是“还没查完”而不是“已经排除”：其余排布尚未枚举，不能升级为复发已证实。",
            ]
            verdict = "possible"
        else:
            basis = [
                f"到点仍未查完：已检查 {report['nodes_visited']} 个部分绑定、"
                f"{report['leaves_checked']} 个完整排布，均未通过全部时差条件。",
                "这是“还没查完”而不是“已经排除”，保留续查游标，接班后可从同一深度优先位置继续。",
            ]
            if report["violation_total"]:
                first = report["first_violation"]
                detail = f"条件 {first['condition']} 在该绑定下形成矛盾环" if first.get("condition") else "候选时差在该绑定下形成矛盾环"
                basis.append(f"已检查范围内的代表性反例：{detail}；共记录 {report['violation_total']} 次拒绝。")
            verdict = None
        result = {"verdict": verdict, "verdict_label": "还没查完" if verdict is None else VERDICTS[verdict]}
        result["basis"] = basis
        result.update({key: report[key] for key in report})
        return result

    if not witnesses:
        basis = [
            f"枚举了全部 {report['nodes_visited']} 个部分绑定（含 {report['leaves_checked']} 个完整排布），"
            "没有任何一组角色绑定能在同一张差约束图上同时满足全部时差条件。",
            f"共 {report['violation_total']} 次绑定被矛盾环拒绝；逐条条件各自可能有解，但解要求的不是同一次重试或同一组钟域偏移。",
        ]
        if report["violation_total"]:
            first = report["first_violation"]
            if first.get("condition"):
                basis.append(f"代表性闭环：绑定 {_binding_text(first['partial'], roles)} "
                             f"加入条件 {first['condition']} 后形成负权环（见下）。")
        return {"verdict": "excluded", "verdict_label": VERDICTS["excluded"],
                "basis": basis, **report}

    if report["witness_count_known"] and len(witnesses) == 1:
        binding = witnesses[0]["binding"]
        basis = [
            f"完整枚举 {report['nodes_visited']} 个部分绑定、{report['leaves_checked']} 个完整排布后，"
            "全部可行排布收敛到唯一一组同一角色绑定。",
            "唯一联合见证：" + _binding_text(binding, roles),
            "因此该绑定对全部可行排布成立：任何其它候选组合都在某条时差条件上形成矛盾环而被拒绝，"
            f"共 {report['violation_total']} 次拒绝。复发已证实。",
        ]
        for condition in conditions:
            basis.append(f"条件 {condition['id']}（{condition['left']}→{condition['right']}，"
                         f"{condition['low']} 至 {condition['high']} 毫秒）由同一组绑定中的两个事件共同满足，"
                         "未为不同条件改用不同候选。")
        return {"verdict": "confirmed", "verdict_label": VERDICTS["confirmed"],
                "basis": basis, **report}

    basis = [
        f"找到至少一组满足全部 {len(conditions)} 条时差条件的同一角色绑定，"
        f"已检查 {report['nodes_visited']} 个部分绑定、{report['leaves_checked']} 个完整排布。",
        "联合见证（示例）：" + _binding_text(witnesses[0]["binding"], roles),
    ]
    if len(witnesses) > 1:
        basis.append("存在多组不同绑定均可同时满足全部条件，没有任何一组固定绑定能覆盖全部可行排布，"
                     "故只能报“可能复发”，不能报“复发已证实”。")
    else:
        basis.append("枚举提前在见证上限处停止；在补全枚举前不主张唯一性。")
    return {"verdict": "possible", "verdict_label": VERDICTS["possible"],
            "basis": basis, **report}
