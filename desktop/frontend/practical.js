let rulePolling = false, rulesSignature = "", highlightTarget = "0", collectionView = null;
let savedSnippets = {};
let playingPreview = false;

function resourceButtons() {
  $("resourcePreview").hidden = !selected || selected.node;
  disabledIfChanged($("resourcePreview"), !connected || busy);
  $("resourceStop").hidden = !playingPreview;
  disabledIfChanged($("resourceStop"), !connected || busy);
}

function clearResourceImage() {
  $("resourceImage").hidden = true;
  $("resourceImage").replaceChildren();
}

$("resourcePreview").onclick = () => action(async () => {
  const result = await api("resource_preview", {id: selected.id});
  if (result.kind === "audio") {
    playingPreview = true;
    status(joinUI([msg("試聴中", "Playing preview"), selected.title], " · "));
    return;
  }
  const img = document.createElement("img");
  img.src = "data:image/png;base64," + result.png;
  img.alt = selected.title + " · " + result.width + " × " + result.height;
  const panel = $("resourceImage");
  panel.replaceChildren(img);
  panel.hidden = false;
  tab("properties");
  status(result.width + " × " + result.height + " px · " + selected.title);
});
$("resourceStop").onclick = () => action(async () => {
  await api("preview_stop");
  playingPreview = false;
  status(msg("試聴を停止", "Stop audio preview"));
});
iconButton($("resourcePreview"), "play", msg("Texture・音声をプレビュー", "Preview texture or audio"));
iconButton($("resourceStop"), "stop", msg("試聴を停止", "Stop audio preview"));
let stopHistory = [], lastStop = null, comparison = null, visibleChanges = 100;
const stopScopeName = scope => scope === "target" ? msg("対象のみ", "Selected target") : msg("シーン全体", "Whole scene");
const stopLabel = event => joinUI([event.path || "#" + event.id, event.code || msg("対象の消滅", "Target disappearance")], " · ");

$("runtimeMetrics").onclick = () => action(async () => {
  const metrics = await api("runtime_metrics");
  const displayMs = us => (us / 1000).toFixed(2) + " ms";
  const {fps, last_us, max_us, requests} = metrics;
  textIfChanged($("runtimeMetricsStatus"), msg(`${fps} FPS · 直近 ${displayMs(last_us)} · 最大 ${displayMs(max_us)} · ${requests} 要求`,
    `${fps} FPS · Latest ${displayMs(last_us)} · Peak ${displayMs(max_us)} · Requests: ${requests}`));
});
iconButton($("runtimeMetrics"), "gauge", msg("ランタイムの処理時間を計測", "Measure runtime processing time"));

function practicalButtons() {
  disabledIfChanged($("runtimeMetrics"), !connected || busy);
  for (const id of ["captureA", "captureB", "captureDiff"]) disabledIfChanged($(id), !connected || busy);
  disabledIfChanged($("stopDiff"), !connected || busy || !stopHistory.length);
  for (const id of ["highlight", "stopAdd"]) disabledIfChanged($(id), !connected || busy || !selected);
  disabledIfChanged($("collectionOpen"), !connected || busy || !property || !(/^(Array|Dictionary|Packed)/.test(property.type)));
}
function practicalReset() {
  textIfChanged($("runtimeMetricsStatus"), "");
  rulePolling = false; rulesSignature = ""; highlightTarget = "0"; collectionView = null;
  stopHistory = []; lastStop = null; comparison = null;
  playingPreview = false;
  clearResourceImage();
  $("stopHistory").replaceChildren();
  for (const id of ["stopHistory", "stopDiff", "captureSearch", "captureDirection", "captureMore"]) $(id).hidden = true;
  $("highlight").setAttribute("aria-pressed", "false");
  for (const id of ["stopRules", "captureChanges", "collectionEntries"]) $(id).replaceChildren();
  for (const id of ["stopEvent", "captureStatus"]) textIfChanged($(id), "");
  $("collectionPanel").hidden = true;
}
function practicalNeedsPoll() { return rulePolling; }
async function practicalPoll() {
  if (!rulePolling) return;
  const result = await api("stop_status");
  const signature = JSON.stringify(result);
  if (signature === rulesSignature) return;
  rulesSignature = signature;
  $("stopRules").replaceChildren();
  for (const rule of result.rules) {
    const row = document.createElement("div"), label = document.createElement("span"), remove = document.createElement("button");
    row.className = "row";
    const detail = joinUI([rule.error ? "⚠ " : rule.active ? "● " : "○ ", stopLabel(rule)]);
    textIfChanged(label, rule.error ? joinUI([detail, rule.error], " · ") : detail);
    setUIField(label, "title", rule.error || joinUI([
      rule.active ? msg("待機中", "Armed") : msg("発動済み", "Triggered"), stopScopeName(rule.scope)
    ], " · "));
    iconButton(remove, "close", msg("条件を削除", "Remove condition"));
    remove.onclick = () => action(async () => { await api("stop_remove", {key: rule.key}); rulesSignature = ""; rulePolling = true; await practicalPoll(); });
    row.append(label, remove); $("stopRules").append(row);
  }
  const last = result.events.at(-1);
  const newStop = last && (last.rule !== lastStop?.rule || last.time !== lastStop?.time);
  rulePolling = result.rules.some(rule => rule.active);
  await updateState();
  if (!newStop) return;
  lastStop = last;
  stopHistory = [...result.events].reverse();
  $("stopHistory").replaceChildren(...stopHistory.map((event, index) => {
    const option = document.createElement("option");
    option.value = index;
    textIfChanged(option, joinUI([event.rule === undefined ? "" : "#" + event.rule + " · ", stopLabel(event)]));
    return option;
  }));
  $("stopHistory").value = "0";
  $("stopHistory").hidden = $("stopDiff").hidden = false;
  const label = joinUI(["⏸ ", stopLabel(last), " · ", last.time, "ms"]);
  textIfChanged($("stopEvent"), label);
  status(label);
  buttons();
  if (activeTab === "diagnostics") {
    try { await showDiff(last); }
    catch (error) { textIfChanged($("captureStatus"), error.message); }
  }
}
$("diagnosticsTab").onclick = () => {
  tab("diagnostics");
  if (!comparison && lastStop) action(() => showDiff(lastStop));
};
$("stopKind").onchange = () => {
  $("stopExpression").hidden = $("stopKind").value === "missing";
  if (!$("stopExpression").hidden) $("stopExpression").focus();
};
$("stopForm").onsubmit = event => {
  event.preventDefault();
  if (!connected || !selected) return;
  const kind = $("stopKind").value, code = kind === "missing" ? "" : $("stopExpression").value.trim();
  if (kind === "expression" && !code) {
    $("stopExpression").focus();
    return status(msg("停止条件を入力してください", "Enter a pause condition"));
  }
  const args = {id: selected.id, kind, code, scope: $("stopScope").value || "target", hold_ms: Number($("stopHold").value || 0)};
  action(async () => {
    await api("stop_add", args);
    rulePolling = true; rulesSignature = ""; await practicalPoll();
  });
};
$("highlight").onclick = () => action(async () => {
  const id = highlightTarget === selected.id ? "0" : selected.id;
  await api("highlight", {id}); highlightTarget = id;
  $("highlight").setAttribute("aria-pressed", id !== "0" ? "true" : "false");
});
for (const slot of ["A", "B"]) $("capture" + slot).onclick = () => action(async () => {
  const result = await api("capture", {slot});
  const summary = `${slot} · ${result.nodes} nodes · ${(result.total_us / 1000).toFixed(0)} ms`;
  status(result.truncated ? joinUI([summary, msg("一部の値は要約表示", "Some values are summarized")], " · ") : summary);
  const span = result.frame === result.frame_end ? result.frame : result.frame + "→" + result.frame_end;
  const elapsed = (result.elapsed_us / 1000).toFixed(2);
  const capture = msg(`${slot} · フレーム ${span} · ゲーム内 ${elapsed} ms`, `${slot} · Frame ${span} · In game ${elapsed} ms`);
  setUIField($("capture" + slot), "title", result.paused ? joinUI([capture, msg("停止中", "Paused")], " · ") : capture);
});
async function showDiff(event = null) {
  const result = await api("capture_diff", {stop: Boolean(event), event: event?.rule});
  if (event) result.changes.sort((a, b) => (b.id === event.id) - (a.id === event.id));
  comparison = {result, title: event ? joinUI([stopLabel(event), stopScopeName(event.scope)], " · ") : "A → B"};
  visibleChanges = 100;
  $("captureSearch").value = "";
  $("captureSearch").hidden = !result.changes.length;
  $("captureDirection").value = "";
  $("captureDirection").hidden = !result.changes.length;
  renderDiff();
}

function renderDiff() {
  if (!comparison) return;
  const {result, title: source} = comparison;
  const query = $("captureSearch").value.trim().toLowerCase();
  const direction = $("captureDirection").value;
  const matches = result.changes.filter(change => (!direction || change.kind === direction || change.direction === direction) && (!query || [change.path, change.property, change.before?.text ?? change.before, change.after?.text ?? change.after].some(value => String(value ?? "").toLowerCase().includes(query))));
  const count = query || direction ? matches.length + " / " + result.changes.length : result.changes.length;
  let summary = msg(`${count} 件の差分`, `Changes: ${count}`);
  if (!matches.length) summary = query || direction ? msg("一致なし", "No matches") : msg("取得範囲に差分なし", "No changes in captured state");
  const unknown = Object.values(result.unknown ?? {}).reduce((total, count) => total + count, 0);
  const details = [summary];
  if (unknown) details.push(msg(`判定不能 ${unknown} 件`, `Indeterminate: ${unknown}`));
  if (result.digest_equal) details.push(msg(`ハッシュ一致 ${result.digest_equal} 件`, `Matching hashes: ${result.digest_equal}`));
  if (result.coverage_incomplete) details.push(msg("未取得範囲あり", "Some values could not be captured"));
  else if (result.truncated) details.push(msg("一部の値は要約表示", "Some values are summarized"));
  textIfChanged($("captureStatus"), joinUI([source, ...details], " · "));
  $("captureChanges").replaceChildren();
  $("captureMore").hidden = matches.length <= visibleChanges;
  const fragment = document.createDocumentFragment();
  for (const change of matches.slice(0, visibleChanges)) {
    const row = document.createElement("details"), title = document.createElement("summary"), values = document.createElement("pre"), open = document.createElement("button");
    title.textContent = ({added: "+", removed: "−", changed: "Δ"})[change.kind] + " " + change.path + (change.property ? " / " + change.property : "");
    const before = display(change.before?.text ?? change.before);
    const after = display(change.after?.text ?? change.after);
    const readings = ["− " + before, "+ " + after];
    if (change.delta !== undefined) readings.push("Δ " + change.delta);
    if (change.field === "property" && change.before && change.after && before === after) {
      readings.push(msg("比較データで差分を検出", "Comparison detected a change"));
    }
    textIfChanged(values, joinUI(readings, "\n"));
    iconButton(open, "external", msg("現在のObjectを開く", "Open the current object"));
    open.disabled = change.kind === "removed";
    open.onclick = () => action(async () => { await inspect(change.id, change.path, change.node ?? true); tab("properties"); });
    row.append(title, values, open); fragment.append(row);
  }
  $("captureChanges").append(fragment);
}
$("captureDirection").onchange = $("captureSearch").oninput = () => { visibleChanges = 100; renderDiff(); };
$("captureMore").onclick = () => { visibleChanges += 100; renderDiff(); };
$("captureDiff").onclick = () => action(() => showDiff());
$("stopHistory").onchange = $("stopDiff").onclick = () => {
  const event = stopHistory[Number($("stopHistory").value)];
  if (event) action(() => showDiff(event));
};

function renderSnippets(data) {
  savedSnippets = data;
  $("snippets").replaceChildren();
  const placeholder = document.createElement("option"); placeholder.value = "";
  textIfChanged(placeholder, msg("保存コード", "Saved scripts")); $("snippets").append(placeholder);
  for (const name of Object.keys(data).sort()) {
    const option = document.createElement("option"); option.value = name; option.textContent = name; $("snippets").append(option);
  }
}
$("snippets").onchange = () => {
  const name = $("snippets").value, snippet = savedSnippets[name];
  if (!snippet) return;
  $("snippetName").value = name; $("expression").value = snippet.code; $("consoleMode").value = snippet.mode;
};
$("snippetSave").onclick = () => action(async () => {
  renderSnippets(await api("snippet_save", {name: $("snippetName").value, code: $("expression").value, mode: $("consoleMode").value}));
  status(msg("コードを保存しました", "Script saved"));
});
$("snippetDelete").onclick = () => action(async () => {
  renderSnippets(await api("snippet_delete", {name: $("snippetName").value})); status(msg("保存コードを削除しました", "Deleted saved script"));
});

function attachWatchHistory(entry, row) {
  entry.samples ??= [];
  const details = document.createElement("details"), summary = document.createElement("summary"), graph = document.createElement("canvas"), text = document.createElement("pre");
  details.open = entry.historyDetails?.open ?? false;
  entry.historyDetails = details;
  textIfChanged(summary, msg("履歴", "History"));
  graph.width = 480; graph.height = 70;
  setUIField(graph, "aria-label", msg(`${entry.label} の監視グラフ`, `Watch graph for ${entry.label}`));
  details.append(summary, graph, text); row.append(details); entry.graph = graph; entry.historyText = text;
  details.ontoggle = () => { if (details.open) drawWatch(entry); };
  if (details.open) drawWatch(entry);
}
function sampleWatch(entry) {
  entry.samples ??= [];
  const text = String(display(entry.value) ?? "");
  let value = text.slice(0, 2048);
  // Avoid splitting a surrogate pair at the preview boundary.
  if (value.length < text.length) value = value.replace(/[\uD800-\uDBFF]$/, "");
  entry.samples.push({
    time: Date.now(), value, truncated: value.length < text.length,
    number: typeof entry.value === "number" && Number.isFinite(entry.value) ? entry.value : null
  });
  if (entry.samples.length > 300) entry.samples.shift();
  if (entry.historyDetails?.open) drawWatch(entry);
}
function drawWatch(entry) {
  if (!entry.graph) return;
  const samples = entry.samples, numbers = samples.filter(sample => sample.number !== null);
  const ctx = entry.graph.getContext("2d"); ctx.clearRect(0, 0, 480, 70);
  entry.graph.hidden = numbers.length < 2;
  if (numbers.length >= 2) {
    const min = Math.min(...numbers.map(s => s.number)), max = Math.max(...numbers.map(s => s.number));
    const first = samples[0].time, duration = Math.max(1, samples.at(-1).time - first);
    ctx.strokeStyle = "#8ce6b4"; ctx.lineWidth = 1.5; ctx.beginPath(); let started = false, previous = 0;
    for (const sample of samples) {
      if (sample.number === null) { started = false; continue; }
      const x = 4 + 472 * (sample.time - first) / duration, y = max === min ? 35 : 66 - 62 * (sample.number - min) / (max - min);
      if (!started || sample.time - previous > 5000) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      started = true; previous = sample.time;
    }
    ctx.stroke(); entry.graph.title = "min " + min + " / max " + max + " · " + (duration / 1000).toFixed(1) + "s";
  }
  textIfChanged(entry.historyText, samples.slice(-12).map(sample =>
    new Date(sample.time).toLocaleTimeString() + " · " + sample.value + (sample.truncated ? "…" : "")
  ).join("\n"));
}

$("exportWatches").onclick = () => action(async () => {
  const records = [...watches.values()].flatMap(entry => (entry.samples ?? []).map(sample => ({
    timestamp: new Date(sample.time).toISOString(),
    objectId: entry.id, object: entry.target, property: entry.name,
    value: sample.value, numeric: sample.number !== null, truncated: sample.truncated
  }))).sort((left, right) => left.timestamp.localeCompare(right.timestamp));
  if (!records.length) return;
  const response = await fetch("/watch-export", {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(records)
  });
  const result = await response.json();
  if (!result.ok) throw new Error(result.error);
  if (result.path) status(msg(`${records.length} サンプルを保存 · ${result.path}`, `Saved samples: ${records.length} · ${result.path}`));
});

function closeCollection() {
  collectionView = null;
  $("collectionPanel").hidden = true;
  $("collectionEntries").replaceChildren();
}
function currentCollection(view) {
  return view && collectionView === view && selected?.id === view.id && property?.name === view.name;
}
async function loadCollection() {
  const view = collectionView;
  if (!currentCollection(view)) return;
  const result = await api("collection", view);
  if (!currentCollection(view)) return;
  $("collectionPath").textContent = view.name + " / " + view.labels.join(" / ") + " · " + result.total;
  $("collectionEntries").replaceChildren(); $("collectionPanel").hidden = false;
  $("collectionNext").disabled = !result.truncated; $("collectionBack").disabled = !view.path.length && !view.offset;
  for (const entry of result.entries) {
    const row = document.createElement("div"), key = document.createElement("span"), value = document.createElement("input"), button = document.createElement("button");
    row.className = "row collection-entry"; key.textContent = entry.key; value.value = entry.text; value.title = entry.text;
    setUIField(value, "aria-label", msg(`${entry.key} の値`, `Value for ${entry.key}`)); value.disabled = !entry.editable;
    iconButton(button, entry.collection || entry.object !== "0" ? "external" : "check", entry.collection ? msg("展開", "Expand") : entry.object !== "0" ? msg("Objectを開く", "Open object") : msg("値を適用", "Apply value"));
    button.disabled = !entry.collection && entry.object === "0" && !entry.editable;
    button.onclick = () => action(async () => {
      if (!currentCollection(view)) return;
      if (entry.collection) { view.path.push(entry.token); view.labels.push(entry.key); view.offset = 0; await loadCollection(); }
      else if (entry.object !== "0") { await inspect(entry.object, entry.key); }
      else { await api("collection_edit", {...view, path: [...view.path, entry.token], before: entry.text, text: value.value}); await loadCollection(); status(msg("コレクションを更新しました", "Updated collection")); }
    });
    row.append(key, value, button); $("collectionEntries").append(row);
  }
}
$("collectionOpen").onclick = () => action(async () => {
  collectionView = {id: selected.id, name: property.name, path: [], labels: [], offset: 0}; await loadCollection();
});
$("collectionBack").onclick = () => action(async () => {
  if (collectionView.offset) collectionView.offset = Math.max(0, collectionView.offset - 200);
  else { collectionView.path.pop(); collectionView.labels.pop(); }
  await loadCollection();
});
$("collectionNext").onclick = () => action(async () => { collectionView.offset += 200; await loadCollection(); });
$("collectionRefresh").onclick = () => action(loadCollection);
$("collectionUndo").onclick = () => action(async () => { if (!currentCollection(collectionView)) return; await api("collection_undo", {id: collectionView.id}); await loadCollection(); });
$("collectionClose").onclick = closeCollection;
for (const [id, icon, label] of [
  ["diagnosticsTab", "gauge", msg("条件停止・状態差分", "Conditional pause and state comparison")], ["highlight", "eye", msg("選択Objectをゲーム内で表示 · 再クリックで解除", "Highlight the selected object · Click again to clear")],
  ["collectionOpen", "list", msg("Array・Dictionary・PackedArrayを展開", "Expand an array, dictionary, or packed array")], ["collectionBack", "back", msg("前ページ・上の階層", "Previous page or parent collection")],
  ["collectionRefresh", "sync", msg("再取得", "Refresh")], ["collectionUndo", "undo", msg("コレクション編集を戻す", "Undo the collection edit")],
  ["collectionNext", "external", msg("次の200件", "Next 200 entries")], ["collectionClose", "close", msg("閉じる", "Close")],
  ["snippetSave", "check", msg("名前を付けて保存 · 同名は更新", "Save by name · An existing name is overwritten")], ["snippetDelete", "trash", msg("名前に一致する保存コードを削除", "Delete the saved script with this name")],
  ["stopAdd", "plus", msg("選択Objectの停止条件を追加", "Add a pause condition for the selected object")], ["stopDiff", "pause", msg("直近の条件停止 · 登録時と停止時の差分", "Latest conditional pause · Compare registration and pause snapshots")]
]) iconButton($(id), icon, label);
practicalButtons();
enqueue(async () => renderSnippets(await api("snippets"))).catch(error => status(errorCopy(error)));
