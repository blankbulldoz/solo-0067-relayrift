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
  region.replaceChildren(...items.map(item => {
    const link = node("a", `下载修订 ${item.revision} · ${item.id.slice(0, 12)}`);
    link.href = `/api/handoffs/${item.id}`;
    link.download = `时岔-${item.id.slice(0, 12)}.json`;
    const row = node("p");
    row.append(link);
    return row;
  }));
}

function explainBadge(code) {
  const badge = node("span", status(code), "explain-badge");
  badge.dataset.state = code;
  return badge;
}

function changeLine(key, atoms) {
  const atom = atoms.find(item => item.key === key);
  return node("li", atom ? atom.summary : key);
}

export function showExplain(data) {
  const region = byId("explain-result");
  region.replaceChildren();
  const heading = node("h3");
  heading.append(explainBadge(data.status),
    node("span", `阈值：${data.left} → ${data.right} 下界严格 > ${data.threshold} · 已评估 ${data.used}/${data.budget} 组`));
  region.append(heading);
  if (!data.exhausted) {
    region.append(node("p", `工作量上限内未穷尽，剩余替代解释尚未检查（${status(data.status)}）。`, "explain-warn"));
  }
  const baseText = data.baseline.conflict
    ? `原修订 ${data.before_revision} 基线：证据冲突，无法出具时差。`
    : `原修订 ${data.before_revision} 基线：${data.baseline.lower === null ? "下界无界" : `下界 ${data.baseline.lower}`}，不能越过阈值。`;
  region.append(node("p", baseText));
  const atomList = node("details");
  atomList.append(node("summary", `可应用变动（${data.atoms.length} 项）`));
  const ul = node("ul");
  for (const atom of data.atoms) ul.append(node("li", `${atom.summary} · ${atom.change}`));
  atomList.append(ul);
  region.append(atomList);
  if (data.explanations.length === 0) {
    region.append(node("p", data.exhausted ? "穷尽全部变动组合后，没有任何组合能在保持一致的同时把下界严格推过阈值。"
      : "已检查的组合中还没有解释。", "empty"));
  } else {
    for (const item of data.explanations) {
      const card = node("div", "", "explain-card");
      card.append(node("h4", `包含 ${item.size} 项变动的解释 · 新下界 ${item.lower} 毫秒（严格 > ${data.threshold}）`));
      const changes = node("ul");
      for (const key of item.changes) changes.append(changeLine(key, data.atoms));
      card.append(changes);
      if (item.lower_proof?.length) {
        const proof = node("details");
        proof.append(node("summary", "下界依据路径"), proofList(item.lower_proof));
        card.append(proof);
      }
      region.append(card);
    }
  }
  if (data.conflicts.length) {
    const conflictWrap = node("details", "", "explain-conflicts");
    conflictWrap.append(node("summary", `中途矛盾（${data.conflicts.length} 组，仅定位证据，不计入阈值证明）`));
    for (const conflict of data.conflicts) {
      const block = node("div", "", "conflict-block");
      block.append(node("p", `变动 ${conflict.changes.join("、") || "（无）"} · 负环合计 ${conflict.total}`));
      block.append(proofList(conflict.cycle));
      conflictWrap.append(block);
    }
    region.append(conflictWrap);
  }
  if (data.dangling?.length) {
    const wrap = node("details", "", "explain-conflicts");
    wrap.append(node("summary", `端点缺失的组合（${data.dangling.length} 组，不能成立）`));
    for (const item of data.dangling) {
      wrap.append(node("p", `变动 ${item.changes.join("、") || "（无）"} · 证据 ${item.evidence} 引用了尚未新增的端点`));
    }
    region.append(wrap);
  }
}
