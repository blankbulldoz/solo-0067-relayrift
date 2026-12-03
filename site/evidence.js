import {byId, node} from "./elements.js";

export function showEvidence(snapshot, editable, onHold) {
  const section = byId("evidence");
  const descriptors = [["calibrations", "校时"], ["links", "链路"]];
  const clocks = new Map(snapshot.facts.clocks.map(item => [item.id, item.label]));
  clocks.set("ref", "参考零点");
  const events = new Map(snapshot.facts.events.map(item => [item.id, item.label]));
  const wrapper = node("div", "", "evidence-wrap");
  const table = node("table", "", "evidence-table");
  const headings = node("tr");
  for (const name of ["证据", "端点及区间（毫秒）", "来源", "参与状态"]) headings.append(node("th", name));
  const head = node("thead"), body = node("tbody");
  head.append(headings);
  table.append(head, body);
  for (const [kind, label] of descriptors) {
    const endpoints = kind === "calibrations" ? clocks : events;
    for (const row of snapshot.facts[kind]) {
      const held = snapshot.held.includes(`${kind}/${row.id}`);
      const tr = node("tr");
      tr.dataset.held = String(held);
      const control = node("td");
      if (editable) {
        const toggle = node("button", held ? "恢复" : "搁置", "quiet");
        toggle.type = "button";
        toggle.setAttribute("aria-label", `${toggle.textContent} ${row.id}`);
        toggle.addEventListener("click", () => onHold(kind, row.id, !held, toggle));
        control.append(toggle);
      } else {
        control.textContent = held ? "已搁置" : "参与";
      }
      tr.append(node("td", `${label} · ${row.id}`), node("td", `${endpoints.get(row.left)} → ${endpoints.get(row.right)}  [${row.low}, ${row.high}]`), node("td", row.source), control);
      body.append(tr);
    }
  }
  wrapper.append(table);
  section.replaceChildren(body.childElementCount ? wrapper : node("p", "本卷暂无可搁置证据。", "empty"));
}
