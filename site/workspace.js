import {api, query} from "./transport.js";
import {byId, node, options} from "./elements.js";
import {drawTimeline} from "./plot.js";
import {showEvidence} from "./evidence.js";
import {showArchive, showCompare, showHandoffs, showPair, showRefusal, showSupplementChain, showWindow} from "./results.js";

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
  const parents = handoffs.filter(item => item.kind === "relayrift-supplement/1" || item.kind === "relayrift-handoff/1");
  options(formField(byId("seal"), "parent"),
          [["", "无（整包）"], ...parents.map(item => [item.id, `修订 ${item.revision} · ${item.kind === "relayrift-supplement/1" ? "补交" : "整包"} · ${item.id.slice(0, 12)}`])],
          formField(byId("seal"), "parent").value);
  byId("chain-result").replaceChildren();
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
  const parent = form.get("parent") || "";
  const route = parent ? `${path(snapshot)}/supplements` : `${path(snapshot)}/handoffs`;
  const body = parent
    ? {parent, revision:snapshot.revision, memo:form.get("memo"), pairs:[[left,right]]}
    : {revision:snapshot.revision, memo:form.get("memo"), pairs:[[left,right]]};
  const packet = await api(route, body);
  if (selection.snapshot === snapshot) {
    const items = await api(`${path(snapshot)}/handoffs`);
    if (selection.snapshot === snapshot) {
      showHandoffs(items);
      const lineage = await api(`handoffs/${packet.digest}/lineage`);
      showSupplementChain(packet, lineage);
    }
  }
  note(`${parent ? "补交件" : "整包"}已封存 · ${packet.digest.slice(0, 12)}`);
});
onForm("verify", async (form, submitter) => {
  const region = byId("verify-result");
  region.replaceChildren();
  let packet;
  try { packet = JSON.parse(await form.get("packet").text()); }
  catch { throw new Error("交接件须为有效的 JSON 文件"); }
  const action = submitter?.value === "archive" ? "archive/handoffs" : "verify";
  try {
    const result = action === "archive" ? await api(action, {packet}) : await api(action, packet);
    showArchive(result, action === "archive");
  } catch (error) {
    if (error.reason) { showRefusal(error.message, error.reason); return; }
    throw error;
  }
});

runner(refresh)();
