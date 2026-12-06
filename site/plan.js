import {byId, node, status} from "./elements.js";

const pairText = (pair) => pair.join(" ~ ");

function replyText(replies) {
  return replies.map((entry) => `${entry.probe}=${entry.reply}`).join("、");
}

function boundsText(item) {
  const low = item.minimum === null || item.minimum === undefined ? "−∞" : item.minimum;
  const high = item.maximum === null || item.maximum === undefined ? "+∞" : item.maximum;
  return `${low} 至 ${high} 毫秒`;
}

function proofList(edges) {
  const list = node("ol");
  for (const edge of edges) list.append(node("li", `${edge.from} → ${edge.to} · 上界 ${edge.upper} · ${edge.fact}`));
  return list;
}

function basisBlock(pair, record) {
  const details = node("details");
  const summary = node("summary", `${pairText(pair)} · ${status(record.status)} · ${basisText(record)}`);
  details.append(summary);
  details.append(node("p", `相容回包：${record.worlds} 个；各类回包方向 ${directionText(record.classes)}${record.allowed_tie ? "（含同刻，按允许的未解情形保留）" : ""}。`));
  if (record.witness?.length) details.append(node("p", `所选回包：${replyText(record.witness)}`));
  if (record.proof?.length) details.append(proofList(record.proof));
  return details;
}

function basisText(record) {
  return `${record.minimum ?? "−∞"} 至 ${record.maximum ?? "+∞"} 毫秒`;
}

function directionText(classes) {
  const labels = [["before", "严格在前"], ["after", "严格在后"], ["before-or-equal", "在前或同刻"],
    ["after-or-equal", "在后或同刻"], ["equal", "同刻"], ["open", "未定"]];
  return labels.filter(([key]) => classes?.[key]).map(([key, label]) => `${label} ${classes[key]}`).join("；") || "无";
}

function unresolvedBlock(item) {
  const details = node("details");
  const title = `${pairText(item.pair)} · 未解 · ${boundsText(item)}`;
  details.append(node("summary", title));
  const left = item.low_witness?.length ? replyText(item.low_witness) : "无（原证据）";
  const right = item.high_witness?.length ? replyText(item.high_witness) : "无（原证据）";
  details.append(node("p", `最紧下界的回包：${left}`));
  details.append(node("p", `最紧上界的回包：${right}`));
  if (item.low_bounds) details.append(node("p", `下界回包的时差范围：${boundsText(item.low_bounds)}`));
  if (item.high_bounds) details.append(node("p", `上界回包的时差范围：${boundsText(item.high_bounds)}`));
  return details;
}

export function showPlanPending(message) {
  const region = byId("plan-result");
  const badge = byId("plan-status");
  badge.dataset.state = "conflict";
  badge.textContent = "尚未算完";
  region.replaceChildren(node("p", message));
}

function candidateBlock(row, label) {
  const details = node("details");
  const heading = row.recommended || label === "推荐"
    ? `推荐 · ${row.probes.join("、")} · 花费 ${row.cost} · 最坏解决 ${row.guaranteed} 条`
    : `${label} · ${row.probes.join("、")} · 花费 ${row.cost} · 最坏解决 ${row.guaranteed} 条`;
  details.append(node("summary", heading));
  details.append(node("p", `共检视 ${row.compatible ?? 0} 个相容回包世界（候选回包 ${row.worlds ?? 0} 个）。`));
  for (const [pair, record] of Object.entries(row.basis ?? {})) {
    details.append(basisBlock(pair.split("/"), record));
  }
  for (const item of row.unresolved ?? []) details.append(unresolvedBlock(item));
  return details;
}

export function showPlan(data, complete = data.complete !== false) {
  const region = byId("plan-result");
  const badge = byId("plan-status");
  const blocks = [];
  if (data.summary) blocks.push(node("p", data.summary));
  badge.dataset.state = complete ? "ready" : "conflict";
  badge.textContent = complete ? `已核对 ${data.checked} 组` : "尚未算完";
  if (!complete) {
    blocks.push(node("p", `搜索尚未完成：已检视 ${data.examined ?? 0} / ${data.total ?? "?"} 组，下面的保证只是当前候选的最坏值，仍可能被后续组合推翻。`, "plan-note"));
  }
  blocks.push(node("p", `已检视组合 ${data.checked} 组，共枚举 ${data.worlds_examined} 个相容回包世界；基线最坏可解决 ${data.baseline?.guaranteed ?? 0} 条。`));
  if (data.frontier?.length) {
    const list = node("ul");
    for (const row of data.frontier) {
      list.append(node("li", `解决 ${row.guaranteed} 条 · 花费 ${row.cost} · ${row.probes.join("、")}`));
    }
    blocks.push(node("p", "花费与保证的边界："), list);
  }
  if (data.baseline?.unresolved?.length) {
    const list = node("ul");
    for (const item of data.baseline.unresolved) {
      list.append(node("li", `${item.pair.join(" ~ ")} · 未发探针时 ${boundsText(item)}`));
    }
    blocks.push(node("p", "未发探针前的未解争议："), list);
  }
  if (data.recommended) blocks.push(candidateBlock(data.recommended, "推荐"));
  if (!complete && data.recommended) {
    blocks.push(node("p", "尚未算完：推荐只基于已检视组合，下面列出仍可能改变推荐的争议。"));
  }
  if (data.pending?.length) {
    const total = data.candidate_count ?? data.pending.length;
    blocks.push(node("p", `仍在比较的候选（前 ${Math.min(6, data.pending.length)} 组，共 ${total} 组）：`));
    for (const row of data.pending.slice(0, 6)) blocks.push(candidateBlock(row, "候选"));
  }
  if (data.same_cost?.length) {
    const list = node("ul");
    for (const row of data.same_cost) {
      list.append(node("li", `同为花费 ${row.cost}：${row.best.probes.join("、")} 保证 ${row.best.guaranteed} 条；` +
        `${row.worst.probes.join("、")} 只保证 ${row.worst.guaranteed} 条。`));
    }
    blocks.push(node("p", "同花费、不同保证："), list);
  }
  if (data.swing?.length) {
    const list = node("ul");
    for (const row of data.swing) {
      list.append(node("li", `${row.pair.join(" ~ ")}：推荐组合下未解，${row.decided_by} 个候选组合能给出该顺序；例如 ${row.examples.map(p => p.join("、")).join("；")}。`));
    }
    blocks.push(node("p", "仍可能改变推荐的争议："), list);
  }
  if (data.rejected?.length) {
    const list = node("ul");
    for (const row of data.rejected) list.append(node("li", `${row.probes.join("、")} · 与原证据矛盾的探针：${row.impossible.join("、")}`));
    blocks.push(node("p", "已排除的组合："), list);
  }
  region.replaceChildren(...blocks);
}
