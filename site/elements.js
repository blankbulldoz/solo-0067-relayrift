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
  return ({equal:"同刻", before:"左事件在先", after:"右事件在先", open:"未定",
    ambiguous:"归段未定", inside:"可证在内", outside:"可证在外", conflict:"证据冲突",
    missing:"缺少事件"})[code] || code;
}

export function bounds(result) {
  return result.min === undefined ? "" : `${result.min ?? "−∞"} 至 ${result.max ?? "+∞"} 毫秒`;
}

export function proofList(edges, labels = {}) {
  const list = node("ol");
  for (const edge of edges) {
    const from = labels[edge.from] ?? edge.from;
    const to = labels[edge.to] ?? edge.to;
    list.append(node("li", `${from} → ${to} · 上界 ${edge.upper} · ${edge.fact}`));
  }
  return list;
}
