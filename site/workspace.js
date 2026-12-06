import {api, query} from "./transport.js";
import {byId, node, options} from "./elements.js";
import {drawTimeline} from "./plot.js";
import {showEvidence} from "./evidence.js";
import {showCompare, showHandoffs, showPair, showWindow} from "./results.js";
import {showPlan, showPlanPending} from "./plan.js";

const selection = {snapshot: null, reading: 0};
const folio = byId("folio"), revision = byId("revision");
const compareForm = byId("compare"), pairForm = byId("pair");
const formField = (form, name) => form.elements.namedItem(name);
const path = (snapshot = selection.snapshot) => `folios/${snapshot.folio}`;

function note(message = "", error = false) {
  const output = byId("notice");
  output.hidden = !message;
  output.textContent = message;
  output.dataset.error = String(error);
}

function runner(action) {
  return async (...args) => {
    note();
    try { await action(...args); }
    catch (error) { note(error.message, true); }
  };
}

function needSnapshot() {
  if (!selection.snapshot) throw new Error("请先打开复盘卷");
  return selection.snapshot;
}

function revisionOptions(head) {
  return Array.from({length:head}, (_, i) => [head - i, `修订 ${head - i}`]);
}

function currentPair() {
  const left = formField(pairForm,"left").value, right = formField(pairForm,"right").value;
  if (!left || !right || left === right) throw new Error("请在事件对照选择两个不同事件");
  return {left, right};
}

async function refresh(identity, number) {
  const reading = ++selection.reading;
  const listing = await api("folios");
  if (reading !== selection.reading) return;
  const active = listing.find(row => row.id === identity) ?? listing[0];
  options(folio, [["", "选择复盘卷"], ...listing.map(row => [row.id, row.title])], active?.id);
  if (!active) return;
  const selected = number ?? active.head;
  const where = `folios/${active.id}`;
  const [snapshot, report, handoffs] = await Promise.all([
    api(query(where, {revision:selected})), api(query(`${where}/timeline`, {revision:selected})), api(`${where}/handoffs`),
  ]);
  if (reading !== selection.reading) return;
  selection.snapshot = snapshot;
  const revisions = revisionOptions(active.head);
  options(revision, revisions, snapshot.revision);
  options(formField(compareForm,"old"), revisions, Math.max(1, snapshot.revision - 1));
  options(formField(compareForm,"new"), revisions, snapshot.revision);
  const rows = snapshot.facts.events.map(event => [event.id, event.label]);
  planDefaults(snapshot);
  options(formField(pairForm,"left"), rows, snapshot.folio === "night-arc" ? "queue" : rows[0]?.[0]);
  options(formField(pairForm,"right"), rows, snapshot.folio === "night-arc" ? "degrade" : rows[1]?.[0]);
  const editable = snapshot.revision === active.head;
  byId("folio-title").textContent = snapshot.title;
  byId("case-summary").textContent = `${snapshot.facts.events.length} 条目击事件 · ${snapshot.held.length} 项证据已搁置${editable ? "" : " · 历史修订"}`;
  byId("import").querySelector('[value="append"]').disabled = !editable;
  for (const id of ["compare", "pair", "window", "seal"]) {
    const ready = id === "window" || rows.length >= 2;
    byId(id).querySelector("button").disabled = !ready;
  }
  preparePlan(snapshot, rows);
  for (const id of ["pair-result", "window-result", "compare-result"]) byId(id).replaceChildren();
  drawTimeline(report, snapshot.facts);
  showEvidence(snapshot, editable, runner(async (kind, id, hold, toggle) => {
    toggle.disabled = true;
    try {
      await api(`${path(snapshot)}/hold`, {expected:snapshot.revision, kind, id, hold});
      if (selection.snapshot === snapshot) await refresh(snapshot.folio);
    } finally { toggle.disabled = false; }
  }));
  showHandoffs(handoffs);
}

function onForm(id, action) {
  byId(id).addEventListener("submit", event => {
    event.preventDefault();
    runner(action)(new FormData(event.currentTarget), event.submitter);
  });
}

folio.addEventListener("change", runner(() => refresh(folio.value)));
revision.addEventListener("change", runner(() => refresh(folio.value, Number(revision.value))));
byId("load-demo").addEventListener("click", runner(async () => {
  const items = await api("demos"), dialog = byId("demos");
  byId("demo-items").replaceChildren(...items.map(item => {
    const button = node("button", item.label);
    button.type = "button";
    button.addEventListener("click", runner(async () => {
      await api(`demos/${item.id}`, {});
      dialog.close();
      await refresh(item.id);
    }));
    return button;
  }));
  dialog.showModal();
}));

function onRead(id, view, params, render) {
  onForm(id, async form => {
    const snapshot = needSnapshot();
    const result = await api(query(`${path(snapshot)}/${view}`, {revision:snapshot.revision, ...params(form)}));
    if (snapshot === selection.snapshot) render(result);
  });
}

onRead("pair", "pair", currentPair, showPair);
onRead("window", "window", form => Object.fromEntries(form), showWindow);
onRead("compare", "compare", form => ({...Object.fromEntries(form), ...currentPair()}), showCompare);
onForm("import", async (form, submitter) => {
  let value;
  try { value = JSON.parse(form.get("source")); }
  catch { throw new Error("材料须为有效的 JSON"); }
  if (submitter?.value === "append") {
    const snapshot = needSnapshot();
    await api(`${path(snapshot)}/append`, {expected:snapshot.revision, facts:value});
    if (selection.snapshot === snapshot) await refresh(snapshot.folio);
  } else {
    const created = await api("folios", value);
    await refresh(created.folio);
  }
  note("材料已登记");
});
onForm("seal", async form => {
  const snapshot = needSnapshot(), {left, right} = currentPair();
  const packet = await api(`${path(snapshot)}/handoffs`, {revision:snapshot.revision, memo:form.get("memo"), pairs:[[left,right]]});
  if (selection.snapshot === snapshot) {
    const items = await api(`${path(snapshot)}/handoffs`);
    if (selection.snapshot === snapshot) showHandoffs(items);
  }
  note(`交接件已封存 · ${packet.digest.slice(0, 12)}`);
});
onForm("verify", async form => {
  const region = byId("verify-result");
  region.replaceChildren();
  let packet;
  try { packet = JSON.parse(await form.get("packet").text()); }
  catch { throw new Error("交接件须为有效的 JSON 文件"); }
  const result = await api("verify", packet);
  region.textContent = `复算一致 · ${result.folio} / 修订 ${result.revision} · ${result.digest.slice(0, 12)}`;
});

function planDefaults(snapshot) {
  const form = byId("plan");
  if (!form || form.dataset.touched === "1") return;
  const disputes = snapshot.folio === "drill-anchors"
    ? ["early~late-early", "early~late-late"]
    : snapshot.folio === "drill-swarm"
      ? ["av~bv", "bv~cv0", "av~cvp", "av~cvm", "f0~gp", "f0~gm", "h0~ip", "h0~im", "j0~kp", "j0~km"]
      : [];
  form.elements.namedItem("disputes").value = disputes.join("\n");
  form.dataset.touched = "";
}

function preparePlan(snapshot, rows) {
  const form = byId("plan");
  const button = form.querySelector("button");
  button.disabled = !snapshot.facts.probes?.length || rows.length < 2;
  if (!snapshot.facts.probes?.length) {
    byId("plan-result").replaceChildren(node("p", "本卷没有候选探针。"));
    byId("plan-status").textContent = "无候选探针";
  }
}

onForm("plan", async form => {
  const snapshot = needSnapshot();
  const budget = Number(form.get("budget"));
  if (!Number.isInteger(budget) || budget < 0) throw new Error("采集预算须为非负整数");
  const disputes = form.get("disputes").split("\n").map(line => line.trim()).filter(Boolean);
  if (!disputes.length) throw new Error("请至少写一条 左~右 争议");
  form.dataset.touched = "1";
  const search = new URLSearchParams({budget, revision: snapshot.revision});
  const preview = form.elements.namedItem("preview");
  if (preview?.checked) search.set("limit", "2000");
  for (const line of disputes) {
    if (!line.includes("~")) throw new Error("每行争议须写成 左~右");
    search.append("dispute", line);
  }
    let data;
  try {
    data = await api(`${path(snapshot)}/plan?${search}`);
  } catch (error) {
    showPlanPending("计划尚未算出；下面仍可用事件对照复核已有回包依据。");
    throw error;
  }
  if (snapshot === selection.snapshot) showPlan(data, true);
});
byId("plan-swarm").addEventListener("click", runner(async () => {
  const budget = Number(byId("plan").elements.namedItem("budget").value);
  if (!Number.isInteger(budget) || budget < 0) throw new Error("采集预算须为非负整数");
  const data = await api(`swarm?${new URLSearchParams({budget})}`);
  showPlan(data, data.complete !== false);
  note(`已复算演习卷的 18 支探针计划（预算 ${budget}）`);
}));

runner(refresh)();
