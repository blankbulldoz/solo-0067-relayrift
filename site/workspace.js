import {api, query} from "./transport.js";
import {byId, node, options} from "./elements.js";
import {drawTimeline} from "./plot.js";
import {showEvidence} from "./evidence.js";
import {showCompare, showHandoffs, showPair, showWindow} from "./results.js";
import {showRehearsal, showVerdict} from "./rehearsal.js";

const selection = {snapshot: null, reading: 0, ticket: null};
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
  selection.ticket = null;
  for (const id of ["rehearsal-result", "rehearsal-verdict"]) byId(id).replaceChildren();
  byId("rehearsal-verify").disabled = true;
  byId("rehearsal-download").hidden = true;
  byId("rehearsal-scope").textContent = `预演基于修订 ${snapshot.revision}（在上方切换修订），不改动卷。`;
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

byId("rehearsal-demos").addEventListener("click", runner(async () => {
  const items = await api("rehearsal-demos"), dialog = byId("rehearsal-demo-dialog");
  byId("rehearsal-demo-items").replaceChildren(...items.map(item => {
    const button = node("button", item.label);
    button.type = "button";
    button.addEventListener("click", runner(async () => {
      const loaded = await api(`rehearsal-demos/${item.id}`, {});
      dialog.close();
      formField(byId("rehearsal"), "plan").value = JSON.stringify(loaded.plan, null, 1);
      await refresh(loaded.snapshot.folio);
      note(`预演示例已载入 · ${loaded.snapshot.title}`);
    }));
    return button;
  }));
  dialog.showModal();
}));

onForm("rehearsal", async form => {
  const snapshot = needSnapshot();
  let plan;
  try { plan = JSON.parse(form.get("plan")); }
  catch { throw new Error("处置计划须为有效的 JSON"); }
  const ticket = await api(`${path(snapshot)}/rehearse`, {
    revision: snapshot.revision, plan, budget_ms: Number(form.get("budget")),
  });
  if (snapshot !== selection.snapshot) return;
  selection.ticket = ticket;
  showRehearsal(ticket);
  byId("rehearsal-verify").disabled = false;
  const download = byId("rehearsal-download");
  download.hidden = false;
  download.href = URL.createObjectURL(new Blob([JSON.stringify(ticket, null, 1)], {type: "application/json"}));
  download.download = `预演单-${snapshot.folio}-r${snapshot.revision}.json`;
});

byId("rehearsal-verify").addEventListener("click", runner(async () => {
  if (!selection.ticket) return;
  showVerdict(await api("rehearsals/verify", selection.ticket));
}));

onForm("rehearsal-check", async form => {
  let ticket;
  try { ticket = JSON.parse(await form.get("ticket").text()); }
  catch { throw new Error("预演单须为有效的 JSON 文件"); }
  showVerdict(await api("rehearsals/verify", ticket));
});

runner(refresh)();
