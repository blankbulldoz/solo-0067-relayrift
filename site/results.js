import {bounds, byId, node, proofList, status} from "./elements.js";

export function showPair(data) {
  const region = byId("pair-result");
  region.replaceChildren(node("h3", [status(data.status), bounds(data)].filter(Boolean).join(" · ")));
  if (data.segments) {
    const chips = node("div", "pair-segments");
    for (const side of ["left", "right"]) {
      const assignment = data.segments[side];
      const phase = assignment.phase ?? "none";
      const text = `${side === "left" ? "左" : "右"} · ${assignment.label} · seq ${
        assignment.seq === null || assignment.seq === undefined ? "缺失" : assignment.seq
      } · ${assignment.phase_text ?? "归段未定"}`;
      chips.append(node("span", `seg-chip phase-${phase}`, text));
    }
    region.append(chips);
  }
  if (data.attribution === "unresolved") {
    region.append(node("p", "pair-warning",
      data.ambiguous_reason || "归段材料不足：当前范围可能只是假定同一偏移的本机毫秒对照。"));
    for (const notice of data.notices ?? []) {
      region.append(node("p", "pair-hint", `可操作提示 · ${notice.hint}`));
    }
  }
  for (const [key, label] of [["upper_proof", "时差上界依据"], ["lower_proof", "时差下界依据（反向）"]]) {
    if (!data[key]?.length) continue;
    const proof = node("details");
    proof.append(node("summary", label), proofList(data[key], data.node_labels ?? {}));
    region.append(proof);
  }
}

export function showWindow(data) {
  const region = byId("window-result");
  if (data.status === "conflict") {
    region.replaceChildren(node("p", "证据冲突，窗口结论暂停。"));
    return;
  }
  const list = node("ul", "", "window-list");
  for (const event of data.events) {
    const item = node("li");
    item.append(node("span", event.label), node("strong", status(event.membership)));
    list.append(item);
  }
  region.replaceChildren(list.children.length ? list : node("p", "本卷暂无事件。"));
}

export function showCompare(data) {
  const region = byId("compare-result");
  region.replaceChildren(...[data.before, data.after].map(change => {
    const line = node("p", `修订 ${change.revision} · ${status(change.status)} ${bounds(change)}`);
    if (change.attribution === "unresolved") line.classList.add("pair-warning");
    return line;
  }));
  for (const [key, label] of [["added", "新增"], ["absent", "缺少"], ["held", "搁置"], ["restored", "恢复"]]) {
    if (data[key].length) region.append(node("p", `${label} · ${data[key].join("、")}`));
  }
}

export function showHandoffs(items) {
  const region = byId("handoffs");
  region.replaceChildren(...items.map(item => {
    const link = node("a", `下载修订 ${item.revision} · ${item.id.slice(0, 12)}`);
    link.href = `/api/handoffs/${item.id}`;
    link.download = `时岔-${item.id.slice(0, 12)}.json`;
    const row = node("p");
    row.append(link);
    return row;
  }));
}
