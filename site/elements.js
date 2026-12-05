export const byId = (id) => document.getElementById(id);

export function node(tag, content = "", className = "") {
  const element = document.createElement(tag);
  if (content !== "") element.textContent = content;
  if (className) element.className = className;
  return element;
}

export function options(element, entries, selected) {
  element.replaceChildren(...entries.map(([value, label]) => new Option(label, value, false, String(value) === String(selected))));
}

export function status(code) {
  return ({equal:"同刻", before:"左事件在先", after:"右事件在先", open:"未定", inside:"可证在内", outside:"可证在外",
    conflict:"证据冲突", missing:"缺少事件", proven:"已证实的变动组", partial:"尚未穷尽的替代解释",
    unsolved:"尚未找到解释", none:"确实没有解释"})[code] || code;
}

export function bounds(result) {
  return result.min === undefined ? "" : `${result.min ?? "−∞"} 至 ${result.max ?? "+∞"} 毫秒`;
}

export function proofList(edges) {
  const list = node("ol");
  for (const edge of edges) list.append(node("li", `${edge.from} → ${edge.to} · 上界 ${edge.upper} · ${edge.fact}`));
  return list;
}
