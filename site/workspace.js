import {api, query} from "./transport.js";
import {byId, node, options} from "./elements.js";
import {drawTimeline} from "./plot.js";
import {showEvidence} from "./evidence.js";
import {showCompare, showHandoffs, showPair, showWindow} from "./results.js";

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
  const [snapshot, report, handoffs, edge] = await Promise.all([
    api(query(where, {revision:selected})), api(query(`${where}/timeline`, {revision:selected})),
    api(`${where}/handoffs`), api("switch/boundary"),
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
  const sealed = edge.boundary?.role === "sealed";
  const editable = snapshot.revision === active.head && !sealed;
  byId("folio-title").textContent = snapshot.title;
  byId("case-summary").textContent = `${snapshot.facts.events.length} 条目击事件 · ${snapshot.held.length} 项证据已搁置${editable ? "" : " · 只读"}`;
  showBoundary(edge.boundary);
  byId("import").querySelector('[value="append"]').disabled = !editable;
  for (const id of ["compare", "pair", "window", "seal"]) {
    const ready = id === "window" || rows.length >= 2;
    byId(id).querySelector("button").disabled = !ready || (id === "seal" && sealed);
  }
  for (const id of ["pair-result", "window-result", "compare-result", "boundary-result"]) byId(id).replaceChildren();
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

function showBoundary(boundary) {
  const badge = byId("boundary-status");
  const region = byId("boundary-result");
  const link = byId("transfer-link");
  byId("close-boundary").hidden = Boolean(boundary);
  if (!boundary) {
    badge.dataset.state = "open";
    badge.textContent = "未建立切换边界";
    link.hidden = true;
    return;
  }
  badge.dataset.state = boundary.role;
  badge.textContent = boundary.role === "sealed" ? "旧入口已封存 · 只读" : "接班入口已接管";
  region.replaceChildren(
    node("p", `${boundary.title} · 封存修订 ${boundary.sealed_revision} · 关闭水位 ${boundary.frontier}`),
    node("p", `卷号 ${boundary.folio} · 封存摘要 ${boundary.sealed_digest.slice(0, 16)}… · 记录 ${boundary.transfer_digest.slice(0, 16)}…`),
    node("p", boundary.memo),
  );
  link.hidden = false;
  link.href = "/api/switch/transfer";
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
byId("close-boundary").addEventListener("click", runner(async () => {
  const snapshot = needSnapshot();
  const sealed = await api("switch/seal", {era: "浏览器交接", revision: snapshot.revision, memo: "值班交接", pairs: [currentPair()]});
  note(`切换边界已建立 · 记录 ${sealed.transfer.transfer_digest.slice(0, 12)}`);
  await refresh(snapshot.folio);
}));
onForm("takeover", async (form, submitter) => {
  const region = byId("takeover-result") ?? byId("boundary-result");
  let record;
  try { record = JSON.parse(await form.get("record").text()); }
  catch { throw new Error("交接记录须为有效的 JSON 文件"); }
  if (submitter?.value === "evaluate") {
    const result = await api("switch/evaluate", record);
    const d = result.decision.detail;
    region.replaceChildren(
      node("p", `预判 · ${({confirm:"确认", replay:"重放", conflict:"冲突", stale:"落后"})[result.verdict] ?? result.verdict}`),
      node("p", `卷号 ${d.folio} · 封存修订 ${d.sealed_revision} · 记录关闭水位 ${d.head_at_close} · 本地修订 ${d.local_head ?? "空库"}`),
      node("p", `封存摘要一致 · ${d.sealed_matches === null ? "待接管后核对" : d.sealed_matches ? "是" : "否"}`),
    );
  } else {
    const result = await api("switch/adopt", record);
    note(`已接管 · ${result.folio} / 修订 ${result.revision} · ${({confirm:"确认", replay:"重放"})[result.verdict] ?? result.verdict}`);
    await refresh(result.folio);
  }
});

runner(refresh)();
