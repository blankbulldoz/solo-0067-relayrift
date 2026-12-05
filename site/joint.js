import {api} from "./transport.js";
import {byId, node, proofList} from "./elements.js";

let snapshot = null;
let runSeq = 0;
let autoKey = "";

const PICK_SETS = {
  iso: ["iso-zero", "iso-eight"],
  cross: ["cross-a", "cross-b"],
  boundary: ["end-tick"],
};

function eventBox() {
  return byId("joint-events");
}

function checkedIds() {
  return Array.from(eventBox().querySelectorAll('input[type=checkbox]:checked')).map(cb => cb.value);
}

function setChecks(ids) {
  const wanted = new Set(ids);
  for (const cb of eventBox().querySelectorAll('input[type=checkbox]')) {
    cb.checked = wanted.has(cb.value);
  }
}

export function populateJoint(next) {
  snapshot = next;
  const box = eventBox();
  const region = byId("joint-result");
  const badge = byId("joint-status");
  region.replaceChildren();
  badge.dataset.state = "idle";
  badge.textContent = next ? "待计算" : "未打开卷";
  if (!next) {
    box.replaceChildren(node("p", "选择复盘卷后，这里会列出可纳入联合计数的事件。", "empty"));
    return;
  }
  const previous = new Set(checkedIds());
  const firstBuild = box.dataset.built !== next.folio;
  box.dataset.built = next.folio;
  const events = next.facts.events;
  box.replaceChildren(...events.map(event => {
    const label = node("label", "", "joint-event-check");
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.value = event.id;
    cb.name = "joint-event";
    cb.setAttribute("aria-label", event.label);
    let checked = previous.has(event.id);
    if (firstBuild && next.folio === "joint-window") {
      checked = PICK_SETS.iso.includes(event.id);
    }
    cb.checked = checked;
    const text = node("span", `${event.label}（${event.id}）`, "joint-event-name");
    label.append(cb, text);
    return label;
  }));
  const submit = byId("joint").querySelector("button[type=submit]");
  submit.disabled = events.length === 0;
  if (next.folio === "joint-window") {
    const key = `${next.folio}:${next.revision}`;
    if (autoKey !== key) {
      autoKey = key;
      byId("joint").elements.start.value = 100;
      byId("joint").elements.end.value = 108;
      runJoint();
    }
  }
}

function stateChip(state, atEndpoint) {
  const labels = {
    in: "窗口内",
    "out-before": "窗口前",
    "out-after": atEndpoint ? "恰在终点 · 排除" : "终点后 · 排除",
  };
  return node("span", labels[state] || state, `joint-chip ${state}`);
}

function strip(arrangement, start, end) {
  const track = node("div", "", "joint-strip-track");
  const times = arrangement.selected.map(row => row.reference_time);
  const lo = Math.min(start, ...times);
  const hi = Math.max(end, ...times);
  const span = hi - lo || 1;
  const band = node("span", "", "joint-strip-window");
  band.style.left = `${((start - lo) / span) * 100}%`;
  band.style.width = `${((end - start) / span) * 100}%`;
  band.title = `半开窗口 [${start}, ${end})`;
  track.append(band);
  for (const row of arrangement.selected) {
    const dot = node("span", "", `joint-strip-dot ${row.in_window ? "in" : "out"}`);
    dot.style.left = `${((row.reference_time - lo) / span) * 100}%`;
    dot.title = `${row.label}：参考时间 ${row.reference_time} 毫秒（${row.state_label}）`;
    track.append(dot);
  }
  return track;
}

function arrangementCard(title, payload, data, qs) {
  const card = node("article", "", `joint-card ${payload.proven ? "proven" : "unproven"}`);
  const head = node("div", "", "joint-card-head");
  head.append(node("h3", title));
  head.append(node("span", payload.proven ? "已证明" : "未证明",
    `proof-badge ${payload.proven ? "yes" : "no"}`));
  card.append(head);
  const countLine = node("p", "", "joint-count-line");
  countLine.append(node("span", String(payload.arrangement.count), "joint-count"), node("span", "条", "joint-unit"));
  card.append(countLine);
  card.append(node("p", `证明依据：${payload.basis === "exhaustive-search" ? "搜索空间已穷尽"
    : payload.basis === "attained-lower-bound" ? "达到不可再低的全局下界"
      : payload.basis === "attained-upper-bound" ? "达到不可再高的全局上界"
        : "预算内已找到的可行排布，最优性未证明"}`, "joint-basis"));
  card.append(strip(payload.arrangement, data.start, data.end));

  const table = node("table", "", "joint-rows");
  const headRow = node("tr");
  for (const name of ["所选事件", "采集口径", "排布参考时间", "窗口判定"]) headRow.append(node("th", name));
  const thead = node("thead");
  thead.append(headRow);
  table.append(thead);
  const tbody = node("tbody");
  for (const row of payload.arrangement.selected) {
    const tr = node("tr");
    tr.append(node("td", `${row.label} · ${row.id}`));
    tr.append(node("td", `${row.clock}｜本地 ${row.local} ± ${row.error}`));
    tr.append(node("td", String(row.reference_time), "joint-time"));
    const td = node("td");
    td.append(stateChip(row.window_state, row.at_endpoint));
    tr.append(td);
    tbody.append(tr);
  }
  table.append(tbody);
  card.append(table);

  const details = node("details");
  details.append(node("summary", `查看与全部在用证据共同成立的完整排布（${payload.arrangement.count} 条在窗）`));
  const check = payload.arrangement.evidence_check;
  details.append(node("p",
    `约束复算：在用差分边 ${check.constraints} 条，满足 ${check.satisfied} 条——${check.valid ? "排布通过全部证据校验。" : "存在违例，不应出现。"}`,
    check.valid ? "joint-check ok" : "joint-check bad"));
  const kv = node("pre",
    `钟域偏移（参考零点 ref=0）:\n${Object.entries(payload.arrangement.offsets)
      .map(([key, value]) => `  ${key} = ${value}`).join("\n")}\n\n`
    + `全部事件参考时间:\n${Object.entries(payload.arrangement.times)
      .map(([key, value]) => `  ${key} = ${value}`).join("\n")}`, "joint-kv");
  details.append(kv);
  card.append(details);
  return card;
}

function renderJoint(data, qs) {
  const region = byId("joint-result");
  const badge = byId("joint-status");
  region.replaceChildren();
  if (data.status === "conflict") {
    badge.dataset.state = "conflict";
    badge.textContent = "证据冲突";
    const box = node("div", "", "conflict");
    box.append(node("strong", `矛盾卷：参与证据形成总和 ${data.total} 毫秒的负权环，联合计数暂停`));
    box.append(node("p", "下列原始证据环上的约束无法同时成立，因此不存在任何可成立的时间排布：", ""));
    box.append(proofList(data.cycle));
    region.append(box);
    return;
  }
  badge.dataset.state = data.search.truncated ? "limit" : "ready";
  badge.textContent = `${data.unproven.length ? "部分未证明 · " : ""}最少 ${data.min_count} · 最多 ${data.max_count}`;

  const meta = node("p", "", "joint-meta");
  meta.textContent = `修订 ${data.revision} · 窗口 [${data.start}, ${data.end})（含起点、不含终点）· 选中 ${data.selection.length} 个事件 · 搜索检查 ${data.search.checks} / 上限 ${data.search.limit}`
    + (data.search.truncated ? "（已达到配置上限）" : "（搜索已穷尽）");
  region.append(meta);

  const notice = node("p", data.notice, `joint-notice ${data.unproven.length ? "warn" : "ok"}`);
  region.append(notice);

  const cards = node("div", "", "joint-cards");
  cards.append(arrangementCard("最少可同时出现", data.minimum, data, qs));
  cards.append(arrangementCard("最多可同时出现", data.maximum, data, qs));
  region.append(cards);

  const links = node("p", "", "joint-json-links");
  const link = node("a", "在新标签页读取本次结果 JSON");
  link.href = `/api/folios/${data.folio}/joint-window?${qs}`;
  link.target = "_blank";
  link.rel = "noopener";
  const postHint = node("span", " ｜ 同一结果也可用 POST /api/folios/" + data.folio + "/joint-window 提交事件数组读取。", "muted");
  links.append(link, postHint);
  region.append(links);
}

export async function runJoint() {
  const form = byId("joint");
  const snap = snapshot;
  if (!snap) throw new Error("请先打开复盘卷");
  const selected = checkedIds();
  if (!selected.length) throw new Error("请至少选择一个事件");
  const start = Number(form.elements.start.value);
  const end = Number(form.elements.end.value);
  const limit = Number(form.elements.limit.value);
  if (!Number.isInteger(start) || !Number.isInteger(end)) throw new Error("窗口端点需要整数毫秒");
  if (start >= end) throw new Error("影响窗口须有正长度");
  if (!Number.isInteger(limit) || limit < 0) throw new Error("搜索上限需要非负整数");

  const seq = ++runSeq;
  const qs = new URLSearchParams();
  qs.set("revision", String(snap.revision));
  qs.set("start", String(start));
  qs.set("end", String(end));
  qs.set("limit", String(limit));
  for (const id of selected) qs.append("events", id);

  const region = byId("joint-result");
  region.replaceChildren(node("p", "正在在整卷证据上搜索可行排布…", "empty"));
  const data = await api(`folios/${snap.folio}/joint-window?${qs.toString()}`);
  if (seq !== runSeq || snapshot !== snap) return;
  renderJoint(data, qs.toString());
}

function showJointError(message) {
  const region = byId("joint-result");
  const badge = byId("joint-status");
  badge.dataset.state = "conflict";
  badge.textContent = "请求未完成";
  const box = node("p", message, "notice");
  box.dataset.error = "true";
  region.replaceChildren(box);
}

byId("joint").addEventListener("submit", event => {
  event.preventDefault();
  runJoint().catch(error => showJointError(error.message || "联合计数失败"));
});

byId("joint").addEventListener("click", event => {
  const button = event.target.closest("button[data-pick]");
  if (!button) return;
  const pick = button.dataset.pick;
  const events = snapshot ? snapshot.facts.events.map(row => row.id) : [];
  if (pick === "all") setChecks(events);
  else if (pick === "none") setChecks([]);
  else setChecks(PICK_SETS[pick] || []);
  runJoint().catch(error => showJointError(error.message || "联合计数失败"));
});

populateJoint(null);
