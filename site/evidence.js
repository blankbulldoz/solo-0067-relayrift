import {byId, node} from "./elements.js";

const PHASE_TEXT = {pre: "前段 pre", post: "新段 post"};

function endpointText(row, side, names) {
  const id = row[side];
  const base = names.get(id) ?? id;
  const phase = row[`${side}_segment`];
  return phase ? `${base} / ${PHASE_TEXT[phase] ?? phase}` : base;
}

export function showEvidence(snapshot, editable, onHold) {
  const section = byId("evidence");
  const facts = snapshot.facts;
  const clocks = new Map(facts.clocks.map(item => [item.id, item.label]));
  clocks.set("ref", "参考零点");
  const events = new Map(facts.events.map(item => [item.id, item.label]));
  const wrapper = node("div", "", "evidence-wrap");
  const table = node("table", "", "evidence-table");
  const headings = node("tr");
  for (const name of ["证据", "端点（含采集段）", "区间（毫秒）", "来源", "参与状态"]) headings.append(node("th", name));
  const head = node("thead"), body = node("tbody");
  head.append(headings);
  table.append(head, body);

  const addHoldRow = (kind, label, row, endpointCell, intervalCell) => {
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
    tr.append(node("td", `${label} · ${row.id}`), endpointCell, intervalCell, node("td", row.source), control);
    body.append(tr);
  };

  for (const row of facts.calibrations ?? []) {
    const endpoints = node("td",
      `${endpointText(row, "left", clocks)} → ${endpointText(row, "right", clocks)}`);
    const interval = node("td", `[${row.low}, ${row.high}]`);
    addHoldRow("calibrations", "校时", row, endpoints, interval);
  }
  for (const row of facts.links ?? []) {
    const endpoints = node("td", `${events.get(row.left) ?? row.left} → ${events.get(row.right) ?? row.right}`);
    const interval = node("td", `[${row.low}, ${row.high}]`);
    addHoldRow("links", "链路", row, endpoints, interval);
  }
  for (const row of facts.jumps ?? []) {
    const tr = node("tr", "", "jump-row");
    const clockLabel = clocks.get(row.clock) ?? row.clock;
    tr.append(
      node("td", `跳变边界 · ${row.id}`),
      node("td", `${clockLabel} · 跳变起始序号 J=${row.seq}（seq=${row.seq} 的观测归新段）`),
      node("td", `J = ${row.seq}`),
      node("td", row.source),
      node("td", "边界事实"),
    );
    body.append(tr);
  }

  wrapper.append(table);
  section.replaceChildren(body.childElementCount ? wrapper : node("p", "本卷暂无可搁置证据。", "empty"));
}
