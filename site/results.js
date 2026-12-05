import {bounds, byId, node, proofList, status} from "./elements.js";

export function showPair(data) {
  const region = byId("pair-result");
  region.replaceChildren(node("h3", [status(data.status), bounds(data)].filter(Boolean).join(" · ")));
  for (const [key, label] of [["upper_proof", "时差上界依据"], ["lower_proof", "时差下界依据（反向）"]]) {
    if (!data[key]?.length) continue;
    const proof = node("details");
    proof.append(node("summary", label), proofList(data[key]));
    region.append(proof);
  }
}

export function showWindow(data) {
  const region = byId("window-result");
  if (data.status === "conflict") {
    region.replaceChildren(node("p", "证据冲突，窗口结论暂停。"));
    return;
  }
  const list = node("ul", "", "window-list");
  for (const event of data.events) {
    const item = node("li");
    item.append(node("span", event.label), node("strong", status(event.membership)));
    list.append(item);
  }
  region.replaceChildren(list.children.length ? list : node("p", "本卷暂无事件。"));
}

export function showCompare(data) {
  const region = byId("compare-result");
  region.replaceChildren(...[data.before, data.after].map(change => node("p", `修订 ${change.revision} · ${status(change.status)} ${bounds(change)}`)));
  for (const [key, label] of [["added", "新增"], ["absent", "缺少"], ["held", "搁置"], ["restored", "恢复"]]) {
    if (data[key].length) region.append(node("p", `${label} · ${data[key].join("、")}`));
  }
}

export function showHandoffs(items) {
  const region = byId("handoffs");
  region.replaceChildren();
  if (!items.length) return;
  const list = node("ol", "", "handoff-list");
  for (const item of items) {
    const link = node("a", `下载修订 ${item.revision} · ${item.id.slice(0, 12)}`);
    link.href = `/api/handoffs/${item.id}`;
    link.download = `时岔-${item.id.slice(0, 12)}.json`;
    const row = node("li");
    row.append(link);
    if (item.kind === "relayrift-supplement/1") {
      row.append(node("span", ` · 补交 · 祖件 ${String(item.parent ?? "").slice(0, 12)} · ${item.change_count} 项新增`, "muted"));
    } else {
      row.append(node("span", " · 整包", "muted"));
    }
    list.append(row);
  }
  region.append(node("h3", "本卷交接件"), list);
}

function statusText(row) {
  return status(row.status);
}

export function showSupplementChain(packet, lineage) {
  const region = byId("chain-result");
  const revision = packet.payload?.snapshot?.revision;
  const rows = lineage?.trail?.length ? lineage.trail : [];
  const heading = packet.payload?.format === "relayrift-supplement/1"
    ? `补交件 修订 ${revision} 依赖 ${rows.length} 段交接链`
    : `整包 修订 ${revision}`;
  const list = node("ol", "", "chain-list");
  for (const row of rows) {
    const item = node("li");
    item.append(node("span", `${row.format === "relayrift-handoff/1" ? "整包" : "补交"} · 修订 ${row.revision}`));
    item.append(node("span", row.digest.slice(0, 12), "muted"));
    list.append(item);
  }
  region.replaceChildren(node("h3", heading), list);
  if (!lineage?.complete) {
    region.append(node("p", `本机缺少祖件 ${String(lineage?.missing ?? "").slice(0, 12)}，无法回读完整链。`, "refusal"));
  }
}

export function showSupplementChanges(changes) {
  const region = byId("chain-result");
  if (!changes) return;
  const parts = [];
  if (changes.added.length) parts.push(`新增 ${changes.added.join("、")}`);
  if (changes.held.length) parts.push(`搁置 ${changes.held.join("、")}`);
  if (changes.restored.length) parts.push(`恢复 ${changes.restored.join("、")}`);
  if (parts.length) region.append(node("p", parts.join(" · ")));
  for (const claim of changes.claims) {
    const before = claim.before.status === "absent" ? "祖件缺失" : statusText(claim.before);
    region.append(node("p", `${claim.left} → ${claim.right} · ${before} ⇒ ${statusText(claim.after)}`, "verdict"));
  }
}

export function showArchive(result, stored) {
  const region = byId("verify-result");
  const kind = result.kind === "supplement" ? "补交件" : "整包";
  const summary = stored ? `${kind}已入库` : `${kind}复算一致`;
  region.replaceChildren(node("h3", `${summary} · ${result.folio} / 修订 ${result.revision} · ${result.digest.slice(0, 12)}`));
  const chain = node("ol", "", "chain-list");
  for (const link of result.chain) {
    chain.append(node("li", `${link.kind === "handoff" ? "整包" : "补交"} · 修订 ${link.revision} · ${link.digest.slice(0, 12)}`));
  }
  region.append(node("p", "本次结论依赖的交接链："), chain);
  showSupplementChanges(result.changes);
}

export function showRefusal(error, reason) {
  const region = byId("verify-result");
  const labels = {
    missing_ancestor: "缺中间补件",
    ancestor_identity: "同号祖件身份不一致",
    identity_conflict: "改写祖件同标识记录",
    revision_occupied: "同卷同修订号已被占用",
    replay_mismatch: "重新计算结果不一致",
    digest_mismatch: "内容摘要不一致",
    snapshot_invalid: "快照不规范",
    unsupported_format: "格式不受支持",
    archive_corrupt: "归档内容损坏",
  };
  region.replaceChildren(node("h3", `拒收 · ${labels[reason] ?? "交接件不合格"}`),
                         node("p", error, "refusal"));
}
