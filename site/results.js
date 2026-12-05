import {bounds, byId, node, proofList, status} from "./elements.js";

export function showPair(data) {
  const region = byId("pair-result");
  region.replaceChildren(node("h3", [status(data.status), bounds(data)].filter(Boolean).join(" · ")));
  for (const [key, label] of [["upper_proof", "时差上界依据"], ["lower_proof", "时差下界依据（反向）"]]) {
    if (!data[key]?.length) continue;
    const proof = node("details");
    proof.append(node("summary", label), proofList(data[key]));
    region.append(proof);
  }
}

export function showWindow(data) {
  const region = byId("window-result");
  if (data.status === "conflict") {
    const box = node("div", "", "conflict");
    box.append(node("strong", `矛盾卷：约束形成 ${data.total ?? "?"} 毫秒的负权环，窗口结论暂停`));
    if (data.cycle?.length) box.append(proofList(data.cycle));
    region.replaceChildren(box);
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
  region.replaceChildren(...[data.before, data.after].map(change => node("p", `修订 ${change.revision} · ${status(change.status)} ${bounds(change)}`)));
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
