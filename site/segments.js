import {byId, node} from "./elements.js";

const NOTICE_TITLES = {
  "event-seq-missing": "材料不足 · 事件缺少采集序号",
  "calibration-segment-missing": "归属歧义 · 校时未标明约束段",
  "calibration-segment-conflict": "归属冲突 · 校时无法落到采集段",
  "jump-conflict": "边界冲突 · 跳变起始序号不一致",
};

function seqRange( bounds) {
  if (!bounds) return "";
  const [low, high] = bounds;
  const left = low === null || low === undefined ? "…" : String(low);
  const right = high === null || high === undefined ? "…" : String(high);
  return `序号 ${left}–${right}`;
}

export function showSegments(registry) {
  const panel = byId("segments-panel");
  const body = byId("segments");
  const badge = byId("segments-status");
  body.replaceChildren();
  if (!registry) {
    panel.hidden = true;
    return;
  }
  panel.hidden = false;
  const warningCount = registry.notices.length;
  badge.textContent = registry.active ? (warningCount ? `${warningCount} 条归段提示` : "分段已判定") : "整域单段";
  badge.dataset.state = warningCount ? "warning" : "ready";

  const board = node("div", "segment-board");
  for (const clock of registry.clocks) {
    const card = node("div", "segment-clock");
    const title = node("div", "segment-clock-head");
    title.append(node("strong", clock.label), node("span", "muted", clock.id));
    card.append(title);
    if (clock.jump?.conflict) {
      card.append(node("p", "segment-jump conflict-text",
        `跳变边界冲突：${clock.jump.evidence.map(item => `${item.id}@seq ${item.seq}`).join("、")}`));
    } else if (clock.jump) {
      card.append(node("p", "segment-jump",
        `跳变起始序号 J = ${clock.jump.seq}（证据 ${clock.jump.id}）；J 自身的观测归新段`));
    }
    const phases = node("div", "segment-phases");
    for (const segment of clock.segments) {
      const chip = node("div", `phase-chip phase-${segment.phase}`);
      const head = node("div", "phase-head");
      head.append(node("strong", segment.label), node("span", "muted", segment.node));
      chip.append(head, node("p", "phase-rule", segment.rule));
      if (segment.seq_bounds) chip.append(node("p", "phase-range", seqRange(segment.seq_bounds)));
      phases.append(chip);
    }
    card.append(phases);
    board.append(card);
  }
  body.append(board);

  if (registry.assignments.length) {
    const tableWrap = node("div", "evidence-wrap");
    const table = node("table", "", "evidence-table segment-table");
    const head = node("tr");
    for (const name of ["事件", "钟域", "采集序号", "归段", "判定依据"]) head.append(node("th", name));
    const thead = node("thead");
    thead.append(head);
    const tbody = node("tbody");
    for (const item of registry.assignments) {
      const tr = node("tr");
      const phaseText = item.phase_text ?? "未判定";
      tr.append(
        node("td", `${item.label} · ${item.event}`),
        node("td", item.clock_label),
        node("td", item.seq === null || item.seq === undefined ? "缺失" : String(item.seq)),
        (() => {
          const td = node("td");
          td.append(node("span", `phase-tag phase-${item.phase ?? "none"}`, phaseText));
          return td;
        })(),
        node("td", item.detail ?? item.rule ?? ""),
      );
      tbody.append(tr);
    }
    table.append(thead, tbody);
    tableWrap.append(table);
    body.append(tableWrap);
  }

  if (registry.notices.length) {
    const notes = node("div", "segment-notices");
    for (const notice of registry.notices) {
      const item = node("div", "segment-notice");
      item.append(node("strong", NOTICE_TITLES[notice.code] ?? notice.code),
                  node("p", "", notice.message),
                  node("p", "segment-hint", `现场处置：${notice.hint}`));
      notes.append(item);
    }
    body.append(notes);
  }
}
