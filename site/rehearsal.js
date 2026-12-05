import {byId, node, proofList} from "./elements.js";

const STATUS = {
  optimal: ["可签收 · 总代价最低", "ok"],
  feasible_unproven: ["窗口已尽 · 可行处置未证最优", "warn"],
  no_feasible_within_window: ["窗口已尽 · 尚未找到可行处置", "warn"],
  infeasible: ["必保限制 · 确定无法处置", "conflict"],
};

const VERDICT = {
  confirmed: ["复核通过 · 可签收", "ok"],
  open: ["复核未闭合 · 暂不可签收", "warn"],
  rejected: ["复核未通过", "conflict"],
};

function banner(text, state) {
  const label = node("span", text, "status");
  if (state !== "ok") label.dataset.state = state === "warn" ? "warn" : "conflict";
  const row = node("p", "", "rehearsal-banner");
  row.append(label);
  return row;
}

function cycleDetails(summary, cycle) {
  const detail = node("details");
  detail.append(node("summary", summary), proofList(cycle));
  return detail;
}

export function showRehearsal(ticket) {
  const region = byId("rehearsal-result");
  const {outcome, plan, window_ms} = ticket.payload;
  const [label, state] = STATUS[outcome.status];
  const costs = new Map(plan.bundles.map(bundle => [bundle.id, bundle.cost]));
  const parts = [banner(label, state)];
  const figures = [];
  if (outcome.cost !== null) figures.push(`总代价 ${outcome.cost}`);
  if (outcome.lower_bound !== null) figures.push(`代价下界 ${outcome.lower_bound}`);
  figures.push(`冲突分量 ${outcome.components} 个`, `用时 ${outcome.elapsed_ms} / 窗口 ${window_ms} 毫秒`);
  parts.push(node("p", figures.join(" · "), "muted"));
  if (outcome.disable.length) {
    const list = node("ul");
    for (const bid of outcome.disable) list.append(node("li", `${bid}（代价 ${costs.get(bid)}）`));
    parts.push(node("h3", "处置束（整束停用）"), list);
  }
  if (outcome.sources.length) {
    parts.push(node("h3", "起作用的冲突来源"));
    for (const source of outcome.sources) {
      parts.push(cycleDetails(`${source.bundle} · 环合计 ${source.total}`, source.cycle));
    }
  } else if (!outcome.sources_complete) {
    parts.push(node("p", "窗口已尽，冲突来源未能全部取回。", "muted"));
  }
  for (const blocked of outcome.blocking) {
    parts.push(node("h3", `挡住签收的证据 · 环合计 ${blocked.total}`));
    const list = node("ul");
    for (const item of blocked.items) {
      const tags = [item.must_keep ? "必保" : "", item.bundle ? `束 ${item.bundle}` : "未入束", item.structural ? "结构性" : ""]
        .filter(Boolean).join(" · ");
      list.append(node("li", `${item.fact}（${tags}）`));
    }
    parts.push(cycleDetails("查看冲突环", blocked.cycle), list);
  }
  region.replaceChildren(...parts);
}

export function showVerdict(verdict) {
  const region = byId("rehearsal-verdict");
  const [label, state] = VERDICT[verdict.verdict];
  const parts = [banner(label, state), node("p", verdict.reason)];
  const recomputed = verdict.recomputed;
  const figures = [`复核卷 ${verdict.folio} · 修订 ${verdict.revision}`, `重算状态 ${STATUS[recomputed.status][0]}`];
  if (recomputed.cost !== null) figures.push(`重算代价 ${recomputed.cost}`);
  if (recomputed.lower_bound !== null) figures.push(`重算下界 ${recomputed.lower_bound}`);
  parts.push(node("p", figures.join(" · "), "muted"));
  region.replaceChildren(...parts);
}
