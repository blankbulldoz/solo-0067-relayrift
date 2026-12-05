import {api} from "./transport.js";
import {byId, node, options} from "./elements.js";

const state = {review: null, cursors: {}, results: [], running: false};

function banner(message, isError = false) {
  const output = byId("cross-notice");
  output.hidden = !message;
  output.textContent = message;
  output.dataset.error = String(isError);
}

function verdictClass(verdict) {
  return ({confirmed: "v-confirmed", possible: "v-possible", excluded: "v-excluded",
    insufficient: "v-insufficient"})[verdict] || "v-open";
}

function verdictLabel(result) {
  return result.verdict_label || "还没查完";
}

function evidenceLink(folio, revision, eventId) {
  if (!eventId) return null;
  const link = node("a", eventId);
  link.href = `/api/folios/${folio}?revision=${revision}`;
  link.target = "_blank";
  link.rel = "noopener";
  link.title = `打开 ${folio} 修订 ${revision} 的封存快照证据`;
  return link;
}

function bindingTable(result, review) {
  const table = node("table", "", "binding-table");
  const headRow = node("tr");
  headRow.append(node("th", "角色"), node("th", "绑定的候选事件（可点回修订证据）"));
  const head = node("thead");
  head.append(headRow);
  const body = node("tbody");
  const witness = result.witnesses?.[0]?.binding || {};
  for (const role of review.roles) {
    const tr = node("tr");
    tr.append(node("td", role));
    const cell = node("td");
    const link = evidenceLink(result.folio, result.revision, witness[role]);
    if (link) cell.append(link);
    else cell.textContent = "（尚未枚举到该角色）";
    tr.append(cell);
    body.append(tr);
  }
  table.append(head, body);
  return table;
}

function cycleBlock(violations) {
  const wrap = node("div", "", "cycle-wrap");
  for (const item of violations) {
    if (!item?.cycle?.length) continue;
    const details = node("details");
    const label = item.condition
      ? `查看矛盾环证据（条件 ${item.condition} 触发）`
      : "查看矛盾环证据";
    details.append(node("summary", label));
    const list = node("ol");
    for (const edge of item.cycle) {
      list.append(node("li", `${edge.from} → ${edge.to} · 上界 ${edge.upper} · ${edge.fact}`));
    }
    details.append(list);
    wrap.append(details);
  }
  return wrap;
}

function renderResults() {
  const region = byId("cross-results");
  region.replaceChildren();
  if (!state.results.length) {
    region.append(node("p", "运行后逐卷给出复发已证实、可能复发、排除或材料不足的依据。", "empty"));
    return;
  }
  for (const result of state.results) {
    const card = node("article", "", `folio-card ${verdictClass(result.verdict)}`);
    const head = node("div", "", "folio-head");
    head.append(node("strong", `${result.label}（${result.folio} · 修订 ${result.revision}）`));
    head.append(node("span", verdictLabel(result), "verdict-badge"));
    card.append(head);
    const basis = node("ul", "", "basis-list");
    for (const line of result.basis || []) basis.append(node("li", line));
    card.append(basis);
    card.append(node("p",
      `搜索节点 ${result.nodes_visited} · 完整排布 ${result.leaves_checked} · ` +
      `耗时 ${result.elapsed_ms}ms · 拒绝 ${result.violation_total} · 状态 ${result.status === "complete" ? "已查完" : "到点未查完"}`,
      "muted small"));
    if (result.witnesses?.length) card.append(bindingTable(result, state.review));
    if (result.violations?.length) card.append(cycleBlock(result.violations));
    if (result.status === "interrupted") {
      const resume = node("button", "从游标继续复核本卷", "quiet resume-btn");
      resume.type = "button";
      resume.dataset.key = result.key;
      card.append(resume);
    }
    region.append(card);
  }
}

async function loadReview(identity) {
  const data = await api(`cross-reviews/${identity}/run`);
  state.review = data.review;
  state.cursors = data.cursors || {};
  state.results = [];
  byId("cross-title").textContent = data.review.title;
  byId("cross-meta").textContent =
    `${data.review.roles.length} 个角色 · ${data.review.conditions.length} 条时差条件 · ${data.review.folios.length} 个卷（参考零点互不对齐）`;
  const cond = node("ul", "", "condition-list");
  for (const c of data.review.conditions) {
    cond.append(node("li", `${c.id}：${c.left}→${c.right} ∈ [${c.low}, ${c.high}] ms${c.note ? ` · ${c.note}` : ""}`));
  }
  byId("cross-conditions").replaceChildren(cond);
  renderResults();
}

async function run(folioKey = null) {
  if (state.running || !state.review) return;
  state.running = true;
  banner("复核进行中，每卷预算 10 秒；到点会保留已证实见证或已检查范围。");
  byId("cross-run").disabled = true;
  try {
    const data = await api(`cross-reviews/${state.review.id}/run`, {
      time_budget: 10, max_nodes: null, cursors: state.cursors, folio_key: folioKey,
    });
    state.cursors = data.cursors || {};
    if (folioKey) {
      state.results = state.results.map(row =>
        row.key === folioKey ? data.results.find(updated => updated.key === folioKey) : row);
    } else {
      state.results = data.results;
    }
    renderResults();
    const unfinished = state.results.some(row => row.status === "interrupted");
    banner(unfinished
      ? "存在到点未查完的卷：已区分“还没查完”与“已经排除”，可在卡片上从游标继续。"
      : "全部卷已在预算内完成复核。", unfinished);
  } catch (error) {
    banner(error.message, true);
  } finally {
    state.running = false;
    byId("cross-run").disabled = false;
  }
}

export async function initCrossReview() {
  const select = byId("cross-select");
  const listing = await api("cross-reviews");
  options(select, [["", "选择跨案复核文档"], ...listing.map(row => [row.id, row.id])]);
  const demos = await api("cross-demos");
  const demoBox = byId("cross-demos");
  demoBox.replaceChildren();
  for (const demo of demos) {
    const button = node("button", demo.label, "quiet");
    button.type = "button";
    button.addEventListener("click", async () => {
      banner("载入固定演习材料…");
      await api(`cross-demos/${demo.id}`, {});
      const refreshed = await api("cross-reviews");
      options(select, [["", "选择跨案复核文档"], ...refreshed.map(row => [row.id, row.id])], demo.id);
      await loadReview(demo.id);
      banner("演习材料已载入，点击开始跨案复核。");
    });
    demoBox.append(button);
  }
  select.addEventListener("change", async () => {
    if (!select.value) return;
    await loadReview(select.value);
  });
  byId("cross-run").addEventListener("click", () => run());
  byId("cross-results").addEventListener("click", event => {
    const button = event.target.closest(".resume-btn");
    if (button) run(button.dataset.key);
  });
  byId("cross-import").addEventListener("submit", async event => {
    event.preventDefault();
    const file = event.elements.namedItem("doc").files[0];
    if (!file) return banner("请选择跨案复核 JSON 文档。", true);
    try {
      const doc = JSON.parse(await file.text());
      const saved = await api("cross-reviews", doc);
      const listing2 = await api("cross-reviews");
      options(select, [["", "选择跨案复核文档"], ...listing2.map(row => [row.id, row.id])], saved.id);
      await loadReview(saved.id);
      banner("跨案复核文档已导入。");
      event.reset();
    } catch (error) {
      banner(error.message, true);
    }
  });
  byId("cross-packet").addEventListener("click", async () => {
    if (!state.review) return banner("请先打开一个跨案复核。", true);
    const packet = await api(`cross-reviews/${state.review.id}/packet`);
    const blob = new Blob([JSON.stringify(packet, null, 2)], {type: "application/json"});
    const url = URL.createObjectURL(blob);
    const anchor = Object.assign(document.createElement("a"),
      {href: url, download: `cross-review-${state.review.id}.json`});
    anchor.click();
    URL.revokeObjectURL(url);
  });
  byId("cross-verify").addEventListener("submit", async event => {
    event.preventDefault();
    const file = event.elements.namedItem("packet").files[0];
    if (!file) return;
    try {
      const packet = JSON.parse(await file.text());
      const result = await api("cross-verify", packet);
      banner(`交接卷摘要校验通过：${result.id} · ${result.folios} 卷 · ${result.roles} 角色。`);
    } catch (error) {
      banner(error.message, true);
    }
  });
}
