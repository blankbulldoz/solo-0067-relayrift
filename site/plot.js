import {bounds, byId, node, proofList} from "./elements.js";

function rail(row, min, max) {
  const track = node("div", "", "track");
  if (row.min !== null && row.max !== null) {
    const left = 100 * (row.min - min) / (max - min);
    const width = 100 * (row.max - row.min) / (max - min);
    const shape = node("span", "", width ? "interval-mark" : "instant-mark");
    shape.style.left = `${left}%`;
    if (width) shape.style.width = `${width}%`;
    track.append(shape);
  }
  return track;
}

export function drawTimeline(report, facts) {
  const panel = byId("timeline");
  const badge = byId("timeline-status");
  panel.replaceChildren();
  badge.dataset.state = report.status;
  badge.textContent = report.status === "conflict" ? "证据冲突"
    : (report.notices?.length ? `可复核 · ${report.notices.length} 条归段提示` : "可复核");
  if (report.notices?.length) badge.dataset.state = "warning";
  if (report.status === "conflict") {
    const warning = node("div", "", "conflict");
    warning.append(node("strong", `约束形成 ${report.total} 毫秒的矛盾环`), proofList(report.cycle));
    panel.append(warning);
    return;
  }
  if (!report.events.length) {
    panel.append(node("p", "本卷还没有登记事件。", "empty"));
    return;
  }
  const clocks = new Map(facts.clocks.map(clock => [clock.id, clock.label]));
  const finite = report.events.flatMap(row => [row.min, row.max]).filter(value => value !== null);
  const min = finite.length ? Math.min(...finite) : 0;
  const max = finite.length ? Math.max(min + 1, ...finite) : 1;
  const board = node("div", "", "chrono-board");
  const axis = node("div", "", "chrono-row chrono-axis");
  const markers = node("div", "", "axis-labels");
  if (finite.length) [0, 1, 2, 3, 4].map(tick => min + (max - min) * tick / 4).forEach(value => markers.append(node("span", String(value))));
  axis.append(node("span", "事件 / 采集钟域"), markers, node("span", "参考时间范围"));
  board.append(axis);
  const events = [...report.events].sort((a, b) => (a.min ?? Infinity) - (b.min ?? Infinity) || a.id.localeCompare(b.id));
  for (const row of events) {
    const line = node("div", "", "chrono-row");
    const name = node("div");
    const clockLabel = clocks.get(row.clock) ?? row.clock;
    let subLabel = clockLabel;
    if (row.phase && row.phase !== "main") {
      subLabel = `${clockLabel} · ${row.phase_text ?? row.phase} · 采集序号 ${row.seq ?? "—"}`;
    } else if (row.seq !== null && row.seq !== undefined) {
      subLabel = `${clockLabel} · 采集序号 ${row.seq}`;
    }
    name.append(node("span", row.label, "event-name"), node("span", subLabel, "event-clock"));
    const range = row.min === null && row.max === null ? "未锚定" : bounds(row);
    line.append(name, rail(row, min, max), node("span", range, "chrono-range"));
    board.append(line);
  }
  panel.append(board);
}
