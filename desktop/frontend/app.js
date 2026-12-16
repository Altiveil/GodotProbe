const $ = id => document.getElementById(id);
let currentSession = null, recovering = null, searching = false, pauseAfterSearch = false;
let connected = false, busy = false, nodes = [], selected = null, property = null;
let history = [], snapshotText = "", collapsed = new Set();
let copiedType = null;
const transformNames = [
  "position", "translation", "rect_position", "rotation_degrees", "rect_rotation", "rotation",
  "scale", "rect_scale", "global_position", "global_translation", "global_rotation", "global_transform", "transform"
];
let paused = false;
let jobs = Promise.resolve(), autoRefresh = true, activeTab = "properties", expressionResult = null;
const treeRows = new Map(), watches = new Map();
let picking = false, cancelSearch = false;
let valueHits = [], valuePage = 0, sessionDirectory = "", pendingSaveImport = null;
const valuePageSize = 100;
const consoleRuns = [];

function enqueue(job) {
  const result = jobs.then(job);
  jobs = result.catch(() => {});
  return result;
}
function textIfChanged(element, value) {
  setUIField(element, "textContent", value);
}
function disabledIfChanged(element, value) {
  value = Boolean(value);
  if (element.disabled !== value) element.disabled = value;
}
function iconButton(element, icon, label) {
  if (element.dataset.icon !== icon) element.dataset.icon = icon;
  setUIField(element, "title", label);
  setUIField(element, "aria-label", label);
}

function status(text) {
  textIfChanged($("status"), text);
  setUIField($("status"), "title", text);
}
async function api(command, args = {}) {
  const session = currentSession;
  const response = await fetch("/api", {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({command, args, session})
  });
  const result = await response.json();
  if (session !== currentSession) throw uiError(msg("切り替え前の応答を破棄しました", "Discarded a response from the previous session"));
  if (!result.ok) {
    const error = requestError(command, result);
    if (result.code === "session_lost" || result.code === "outcome_unknown") {
      if (result.recoverable) startRecovery(result, error);
      else disconnect(error);
    }
    throw uiError(error);
  }
  return result.result;
}
function requestError(command, result) {
  const detail = result.error || "";
  const heading = {
    outcome_unknown: "Operation outcome unknown",
    session_lost: "Connection lost",
    stale_session: "The request belongs to a previous session"
  }[result.code] ?? (command === "launch" ? "Could not launch the game" : "Request failed");
  return msg(detail || "操作に失敗しました", detail ? heading + " · " + detail : heading);
}
function buttons() {
  if (typeof practicalButtons === "function") practicalButtons();
  if (typeof timelineButtons === "function") timelineButtons();
  if (typeof signalButtons === "function") signalButtons();
  if (typeof patchButtons === "function") patchButtons();
  if (typeof bookmarkButtons === "function") bookmarkButtons();
  if (typeof resourceButtons === "function") resourceButtons();
  watchButtons();
  const active = connected && selected && !busy;
  for (const id of ["loadMethods", "call", "create", "delete", "undo", "refreshProperties", "evaluate"]) disabledIfChanged($(id), !active);
  disabledIfChanged($("pause"), !connected || (busy && !searching));
  disabledIfChanged($("undoDrop"), !connected || busy);
  for (const id of ["setSpeed", "refreshLogs", "loadSingletons", "inspectId", "pick", "findValues", "pauseKey"]) disabledIfChanged($(id), !connected || busy);
  disabledIfChanged($("reparent"), !active || !selected?.node);
  disabledIfChanged($("inspectResult"), !connected || busy || expressionResult?.type !== "Object" || expressionResult.value === "0");
  disabledIfChanged($("copyProperty"), !active || !property?.editable);
  disabledIfChanged($("pasteProperty"), !active || !property?.editable || copiedType !== property.type);
  disabledIfChanged($("clearClipboard"), !copiedType || busy);
  disabledIfChanged($("transformOpen"), !active);
  disabledIfChanged($("apply"), !active || !property?.editable);
  disabledIfChanged($("reference"), !active || property?.value?.type !== "Object" || property.value.value === "0");
  disabledIfChanged($("watch"), !active || !property);
  disabledIfChanged($("back"), !active || history.length === 0);
  disabledIfChanged($("launch"), busy);
  disabledIfChanged($("appInfoButton"), busy);
  disabledIfChanged($("sessionFolder"), busy);
  disabledIfChanged($("saveImportFolder"), busy);
  disabledIfChanged($("persistSave"), busy);
  disabledIfChanged($("linkedPack"), busy);
  document.querySelectorAll(".toggle").forEach(button => {
    disabledIfChanged(button, !connected || busy || button.dataset.allowed !== "true");
  });
}
async function action(job) {
  if (busy) return;
  busy = true;
  buttons();
  try { await enqueue(job); }
  catch (error) { status(errorCopy(error)); }
  finally { busy = false; buttons(); }
}
function display(value) {
  if (value && typeof value === "object" && "type" in value) {
    return Array.isArray(value.value) ? value.value.map(display).join(", ") : String(value.value);
  }
  return typeof value === "string" ? value : JSON.stringify(value);
}
function clearInspector() {
  if (typeof closeCollection === "function") closeCollection();
  if (typeof clearResourceImage === "function") clearResourceImage();
  $("transformTools").hidden = true;
  selected = null;
  property = null;
  history = [];
  textIfChanged($("title"), msg("ノードを選択", "Select a node"));
  $("properties").replaceChildren();
  $("value").value = "";
  $("methodNames").replaceChildren();
  buttons();
}
function renderTree() {
  const query = $("search").value.toLowerCase();
  const parents = new Map(nodes.map(node => [node[0], node[1]]));
  const included = new Set();
  for (const node of nodes) {
    if ((node[2] + " " + node[3]).toLowerCase().includes(query)) {
      let id = node[0];
      while (id && !included.has(id)) {
        included.add(id);
        id = parents.get(id);
      }
    }
  }
  const children = new Set(nodes.map(node => node[1]));
  const depths = new Map(), hidden = new Set(), existing = new Set();
  let position = 0;
  for (const node of nodes) {
    const [id, parent, name, kind, scene, enabled, allowed, canProcess, visible] = node;
    const depth = (depths.get(parent) ?? -1) + 1;
    depths.set(id, depth);
    if (!query && (hidden.has(parent) || collapsed.has(parent))) hidden.add(id);
    existing.add(id);
    let row = treeRows.get(id);
    if (!row) {
      row = document.createElement("div");
      row.dataset.id = id;
      row.setAttribute("role", "treeitem");
      const fold = document.createElement("button"), label = document.createElement("button"), toggle = document.createElement("button");
      fold.className = "fold";
      label.className = "nodeName";
      fold.onclick = () => {
        if (collapsed.has(id)) collapsed.delete(id); else collapsed.add(id);
        renderTree();
      };
      label.onclick = () => action(async () => {
        history = [];
        await inspect(id, row.node[2], true);
      });
      toggle.dataset.icon = "power";
      toggle.onclick = () => action(async () => {
        await api("toggle", {id});
        await updateSnapshot();
        if (selected?.id === id) await inspect(id, selected.title, selected.node);
      });
      row.append(fold, label, toggle);
      treeRows.set(id, row);
    }
    row.node = node;
    const [fold, label, toggle] = row.children;
    const className = "node" + (selected?.id === id ? " selected" : "");
    if (row.className !== className) row.className = className;
    const hide = !included.has(id) || hidden.has(id);
    if (row.hidden !== hide) row.hidden = hide;
    const padding = depth * 14 + "px";
    if (row.style.paddingLeft !== padding) row.style.paddingLeft = padding;
    textIfChanged(fold, children.has(id) ? (collapsed.has(id) ? "▸" : "▾") : "·");
    textIfChanged(label, name);
    const tooltip = kind + (scene ? " · " + scene : "");
    if (label.title !== tooltip) label.title = tooltip;
    const limited = enabled && (canProcess === false || visible === false);
    const toggleClass = "toggle" + (enabled ? limited ? " limited" : "" : " off");
    const toggleTitle = [
      enabled ? msg("ローカル ON", "Local ON") : msg("ローカル OFF", "Local OFF"),
      canProcess === false ? msg("実効処理の許可なし", "Processing blocked") : canProcess === true ? msg("実効処理を許可", "Processing allowed") : "",
      visible === false ? msg("ツリー上は非表示", "Hidden in tree") : visible === true ? msg("ツリー上は表示", "Visible in tree") : ""
    ].filter(Boolean);
    setUIField(toggle, "title", joinUI(toggleTitle, " · "));
    if (toggle.className !== toggleClass) toggle.className = toggleClass;
    textIfChanged(toggle, enabled ? "ON" : "OFF");
    if (toggle.dataset.allowed !== String(allowed)) toggle.dataset.allowed = String(allowed);
    setUIField(toggle, "aria-label", enabled ? msg(`${name}をOFF`, `Turn off ${name}`) : msg(`${name}をON`, `Turn on ${name}`));
    if (toggle.getAttribute("aria-pressed") !== String(enabled)) toggle.setAttribute("aria-pressed", String(enabled));
    if ($("tree").children[position] !== row) $("tree").insertBefore(row, $("tree").children[position] || null);
    position++;
  }
  for (const [id, row] of treeRows) if (!existing.has(id)) { row.remove(); treeRows.delete(id); }
  buttons();
}
async function inspect(id, title, node = false, resumeEdit = false) {
  const previousId = selected?.id;
  if (previousId !== id) {
    if (typeof closeCollection === "function") closeCollection();
    if (typeof clearResourceImage === "function") clearResourceImage();
  }
  const properties = await api("inspect", {id});
  const previousName = selected?.id === id ? property?.name : null;
  selected = {id, title, node};
  property = null;
  textIfChanged($("title"), title);
  $("value").value = "";
  textIfChanged($("propertyLabel"), msg("新しい値", "New value"));
  $("methodNames").replaceChildren();
  const fragment = document.createDocumentFragment();
  for (const prop of properties) {
    const row = document.createElement("div");
    row.className = "property";
    row.dataset.property = prop.name;
    row.dataset.search = (prop.name + " " + prop.type).toLowerCase();
    const name = document.createElement("span");
    name.textContent = prop.name;
    const type = document.createElement("small");
    type.textContent = prop.type;
    name.append(type);
    const value = document.createElement("span");
    value.textContent = display(prop.value);
    value.title = value.textContent;
    row.append(name, value);
    row.tabIndex = 0;
    row.setAttribute("role", "button");
    const select = focus => {
      if (property?.name !== prop.name && typeof closeCollection === "function") closeCollection();
      $("properties").querySelector(".selected")?.classList.remove("selected");
      row.classList.add("selected");
      property = prop;
      $("value").value = display(prop.value);
      textIfChanged($("propertyLabel"), prop.name);
      buttons();
      if (focus && prop.editable) {
        $("value").focus();
        $("value").select();
      }
    };
    row.onclick = () => select(true);
    row.onkeydown = event => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        select(true);
      }
    };
    if (prop.name === previousName) select(resumeEdit && activeTab === "properties");
    fragment.append(row);
  }
  const fields = node ? transformNames.filter(name => properties.some(prop => prop.name === name && prop.editable)) : [];
  $("transformField").replaceChildren(...fields.map(name => {
    const option = document.createElement("option");
    option.value = option.textContent = name;
    return option;
  }));
  $("transformTools").hidden = fields.length === 0;
  if (!property && typeof closeCollection === "function") closeCollection();
  $("properties").replaceChildren(fragment);
  filterProperties();
  renderTree();
  if (activeTab === "signals" && previousId !== id && typeof loadSignals === "function") await loadSignals();
}
function filterProperties() {
  const query = $("propertySearch").value.toLowerCase();
  for (const row of $("properties").children) row.hidden = !row.dataset.search.includes(query);
}
async function updateState() {
  const state = await api("state");
  paused = state.paused;
  textIfChanged($("consoleState"), paused ? msg("⏸ 停止中", "⏸ Paused") : msg("▶ 実行中", "▶ Running"));
  if (state.pause_key && $("pauseKey").value !== state.pause_key) $("pauseKey").value = state.pause_key;
  textIfChanged($("pause"), paused ? msg("再開", "Resume") : msg("一時停止", "Pause"));
  iconButton($("pause"), paused ? "play" : "pause", paused ? msg("ゲームを再開", "Resume the game") : msg("ゲームを一時停止", "Pause the game"));
  setUIField($("speed"), "title", msg(`現在の速度: ${state.time_scale}`, `Current speed: ${state.time_scale}`));
}
async function updateSnapshot() {
  const result = await api("snapshot");
  const text = JSON.stringify(result);
  if (text === snapshotText) return;
  nodes = result;
  snapshotText = text;
  if (selected?.node && !nodes.some(node => node[0] === selected.id)) {
    clearInspector();
    status(msg("シーン変更により選択ノードが消失しました", "The selected node left the scene"));
  }
  if (selected?.node) {
    const current = nodes.find(node => node[0] === selected.id);
    if (current) { selected.title = current[2]; textIfChanged($("title"), current[2]); }
  }
  const ids = new Set(nodes.map(node => node[0]));
  collapsed = new Set([...collapsed].filter(id => ids.has(id)));
  textIfChanged($("count"), nodes.length + " nodes");
  renderTree();
}
$("browse").onclick = () => action(async () => {
  const response = await fetch("/choose", {method: "POST"});
  if (!response.ok) throw new Error(await response.text());
  const path = await response.json();
  if (path) $("path").value = path;
});
async function chooseDirectory() {
  const response = await fetch("/choose-session", {method: "POST"});
  const result = await response.json();
  if (!result.ok) throw new Error(result.error);
  return result.path;
}
$("sessionFolder").onclick = () => action(async () => {
  const path = await chooseDirectory();
  if (!path) return;
  sessionDirectory = path;
  iconButton($("sessionFolder"), "disk", msg(`セッション保存先 · ${sessionDirectory}`, `Session storage · ${sessionDirectory}`));
  status(msg(`次回の保存先 · ${sessionDirectory}`, `Storage for next launch · ${sessionDirectory}`));
});
$("saveImportFolder").onclick = () => action(async () => {
  if (pendingSaveImport) {
    pendingSaveImport = null;
    iconButton($("saveImportFolder"), "folder", msg("初回起動時にセーブをコピー", "Import saves on first launch"));
    return;
  }
  const game = $("path").value.trim();
  if (!game) throw uiError(msg("先にゲームの実行ファイルを選択してください", "Select the game executable first"));
  const path = await chooseDirectory();
  if (!path) return;
  pendingSaveImport = {game, path};
  $("persistSave").checked = true;
  iconButton($("saveImportFolder"), "folder", msg(`取り込み予定 · 再クリックで解除 · ${path}`, `Import pending · Click again to clear · ${path}`));
  status(msg(`初回起動時にセーブをコピー · ${path}`, `Import saves on first launch · ${path}`));
});
async function launchGame(droppedPath) {
  const game = droppedPath ?? $("path").value.trim(), persistSave = $("persistSave").checked === true;
  if (persistSave && pendingSaveImport && pendingSaveImport.game !== game) {
    throw uiError(msg("ゲームが変わりました · セーブ取り込みを一度解除してください", "The selected game changed · Clear the pending save import"));
  }
  if (droppedPath) $("path").value = game;
  connected = false;
  currentSession = null;
  recovering = null;
  picking = false;
  $("pick").setAttribute("aria-pressed", "false");
  $("pickResults").replaceChildren(); $("pickResults").hidden = true;
  valueHits = []; valuePage = 0;
  renderValuePage();
  textIfChanged($("valueProgress"), msg("現在のシーン内を検索", "Search the current scene"));
  copiedType = null; $("clipboardLabel").textContent = $("clipboardLabel").title = "";
  watches.clear(); renderWatches();
  expressionResult = null;
  if (typeof practicalReset === "function") practicalReset();
  if (typeof resetBookmarks === "function") resetBookmarks();
  textIfChanged($("expressionResult"), msg("実行結果", "Result"));
  $("singletons").replaceChildren();
  textIfChanged($("logs"), msg("ログなし", "No log output"));
  clearInspector();
  nodes = [];
  snapshotText = "";
  renderTree();
  status(msg("ゲーム起動・ランタイム接続中…", "Launching the game and connecting…"));
  const embedded = $("launchMode").value === "embedded";
  const pane = typeof gamePaneController === "undefined" ? null : gamePaneController;
  pane?.prepare(embedded);
  let result;
  try {
    result = await api("launch", {path: game, embedded, bounds: pane?.bounds(),
      session_dir: sessionDirectory, persist_save: persistSave, save_import: persistSave ? pendingSaveImport?.path : undefined,
      launch_method: $("linkedPack").checked ? "linked" : "copy"});
    if (persistSave && pendingSaveImport) {
      pendingSaveImport = null;
      iconButton($("saveImportFolder"), "folder", msg("初回起動時にセーブをコピー", "Import saves on first launch"));
    }
    currentSession = result.session;
    if (embedded) pane.activate(result.pid);
  } catch (error) {
    pane?.prepare(false);
    throw error;
  }
  connected = true;
  if (typeof resetTimeline === "function") resetTimeline();
  if (typeof resetPatchWorkspace === "function") resetPatchWorkspace();
  textIfChanged($("connection"), "Godot " + result.version);
  await updateSnapshot();
  await updateState();
  status(result.launch_method === "linked" ? msg("接続済み · 元PCKを読み取り中", "Connected · Original PCK") :
    msg("接続済み · 隔離コピー", "Connected · Session copy"));
  if (typeof loadBookmarks === "function") await loadBookmarks();
}
$("launch").onclick = () => action(() => launchGame());

function launchDroppedGame({path, error}) {
  if (error) {
    status(msg(error, "Could not open the dropped file · " + error));
    return;
  }
  if (!path) return;
  if (busy || $("confirm").open || $("appInfo").open) {
    status(msg("操作が終わってからEXEをドロップしてください", "Wait for the current action to finish before dropping an EXE"));
    return;
  }
  return action(() => launchGame(path));
}

$("search").oninput = renderTree;
$("propertySearch").oninput = filterProperties;
$("refreshProperties").onclick = () => action(() => inspect(selected.id, selected.title, selected.node));
$("appInfoButton").onclick = () => action(async () => {
  if ($("confirm").open || $("appInfo").open) return;
  const response = await fetch("/app-info");
  if (!response.ok) throw uiError(msg("バージョン情報を取得できません", "Could not load app information"));
  const info = await response.json();
  textIfChanged($("appVersion"), info.version);
  $("altiveilGitHub").href = info.github;
  const pane = typeof gamePaneController === "undefined" ? null : gamePaneController;
  try {
    await pane?.suspendForModal();
    $("appInfo").showModal();
  } catch (error) {
    pane?.resumeAfterModal();
    throw error;
  }
});
$("appInfo").onclose = () => {
  if (typeof gamePaneController !== "undefined") gamePaneController.resumeAfterModal();
  $("appInfoButton").focus();
};
$("altiveilGitHub").onclick = event => {
  event.preventDefault();
  action(async () => {
    const response = await fetch("/open-altiveil", {method: "POST"});
    if (!response.ok) throw uiError(msg("ブラウザーを開けませんでした", "Could not open the browser"));
  });
};
async function setGamePaused(next) {
  await api("pause", {paused: next});
  await updateState();
  status(paused ? msg("ゲームを一時停止しました · Inspectorは操作できます", "Game paused · The Inspector is available") : msg("ゲームを再開しました", "Game resumed"));
}
$("pause").onclick = () => {
  if (searching) {
    pauseAfterSearch = true;
    cancelSearch = true;
    status(msg("検索を中断しています · 現在のバッチ後に停止", "Stopping the search after the current batch"));
    return;
  }
  return action(() => setGamePaused(!paused));
};
$("setSpeed").onclick = () => action(async () => {
  await api("time_scale", {value: Number($("speed").value)});
  await updateState();
  status(msg("ゲーム速度を変更しました", "Game speed updated"));
});
$("transformOpen").onclick = () => {
  const row = [...$("properties").children].find(item => item.dataset.property === $("transformField").value);
  if (!row) return;
  $("propertySearch").value = "";
  filterProperties();
  row.click();
  row.scrollIntoView({block: "nearest"});
};
$("copyProperty").onclick = () => action(async () => {
  const {id, title} = selected, {name} = property;
  const result = await api("clipboard_copy", {id, name});
  copiedType = result.type;
  const label = title + " / " + name + " · " + display(result.value);
  $("clipboardLabel").textContent = label.slice(0, 100);
  $("clipboardLabel").title = label.slice(0, 2048);
});
$("pasteProperty").onclick = () => action(async () => {
  const {id, title, node} = selected, {name} = property;
  const value = await api("clipboard_paste", {id, name});
  await inspect(id, title, node);
  status(name + " = " + display(value));
});
$("clearClipboard").onclick = () => action(async () => {
  await api("clipboard_clear");
  copiedType = null;
  $("clipboardLabel").textContent = $("clipboardLabel").title = "";
});
$("editForm").onsubmit = event => {
  event.preventDefault();
  if (!selected || !property?.editable) return;
  const {id, title, node} = selected, name = property.name, text = $("value").value;
  action(async () => {
    const value = await api("edit", {id, name, text});
    await inspect(id, title, node, true);
    status(name + " = " + display(value));
  });
};
$("undo").onclick = () => action(async () => {
  const entry = await api("undo_info");
  if (!entry) throw uiError(msg("戻せる編集がありません", "No edit to undo"));
  if (entry.id !== selected?.id && !window.confirm(msg(`Object #${entry.id} の「${entry.name}」を復元しますか`,
    `Restore “${entry.name}” on object #${entry.id}?`))) return;
  await api("undo", {revision: entry.revision});
  if (entry.id === selected?.id) await inspect(selected.id, selected.title, selected.node);
  status(msg(`プロパティ値を復元 · ${entry.name}`, `Restored property · ${entry.name}`));
});
$("undoDrop").onclick = () => action(async () => {
  const entry = await api("undo_info");
  if (!entry) throw uiError(msg("戻せる編集がありません", "No edit to undo"));
  if (!window.confirm(msg(`「${entry.name}」のUndo履歴を破棄しますか`, `Discard the undo entry for “${entry.name}”?`))) return;
  await api("undo_drop", {revision: entry.revision});
  status(msg("Undo履歴を1件破棄しました", "Discarded one undo entry"));
});
$("reference").onclick = () => action(async () => {
  const previous = selected;
  await inspect(property.value.value, property.name);
  history.push(previous);
});
$("back").onclick = () => action(async () => {
  const previous = history.at(-1);
  await inspect(previous.id, previous.title, previous.node);
  history.pop();
});
$("watch").onclick = watchSelectedProperty;
function watchSelectedProperty() {
  if (!connected || !selected || !property) return;
  const key = selected.id + ":" + property.name;
  if (watches.get(key)?.active) {
    const {label} = watches.get(key);
    return status(msg(`監視中 · ${label}`, `Watching · ${label}`));
  }
  if (!watches.has(key) && watches.size >= 16) return status(msg("同時監視は16項目まで", "You can watch up to 16 properties at a time"));
  watches.set(key, {id: selected.id, target: selected.title, name: property.name, label: selected.title + " / " + property.name, active: true, value: property.value});
  renderWatches();
}
$("stopWatch").onclick = () => {
  watches.clear(); renderWatches();
};
function watchButtons() {
  const entries = [...watches.values()];
  disabledIfChanged($("sampleWatches"), busy || !connected || !entries.some(entry => entry.active && !entry.frozen));
  disabledIfChanged($("exportWatches"), busy || !entries.some(entry => entry.samples?.length));
  disabledIfChanged($("stopWatch"), busy || !entries.length);
}
function updateWatchRow(entry) {
  const latest = entry.samples?.at(-1);
  const value = latest ? latest.value + (latest.truncated ? "…" : "") : display(entry.value);
  const description = entry.error ? joinUI([msg("監視終了", "Watch ended"), entry.error], " · ") :
    entry.frozen ? msg(`一時停止 · ${value}`, `Paused · ${value}`) : value;
  textIfChanged(entry.output, joinUI([entry.label, description], " · "));
  disabledIfChanged(entry.freeze, !entry.active);
  iconButton(entry.freeze, entry.frozen ? "play" : "pause", entry.frozen ?
    msg(`${entry.label} の監視を再開`, `Resume watching ${entry.label}`) :
    msg(`${entry.label} の監視を一時停止`, `Pause watch for ${entry.label}`));
}
function renderWatches() {
  watchButtons();
  $("watchValue").replaceChildren();
  if (!watches.size) return textIfChanged($("watchValue"), msg("監視対象なし", "No watched properties"));
  textIfChanged($("watchValue"), "");
  for (const [key, entry] of watches) {
    const row = document.createElement("div"), value = document.createElement("span");
    const remove = document.createElement("button"), freeze = document.createElement("button");
    row.className = "watch-entry";
    iconButton(remove, "close", msg(`${entry.label} の監視を解除`, `Stop watching ${entry.label}`));
    remove.onclick = () => { watches.delete(key); renderWatches(); };
    freeze.onclick = () => {
      if (!entry.active) return;
      entry.frozen = !entry.frozen;
      updateWatchRow(entry);
      watchButtons();
    };
    entry.output = value;
    entry.freeze = freeze;
    updateWatchRow(entry);
    row.append(value, remove, freeze); $("watchValue").append(row);
    if (typeof attachWatchHistory === "function") attachWatchHistory(entry, row);
  }
}
$("loadMethods").onclick = () => action(async () => {
  const methods = await api("methods", {id: selected.id});
  $("methodNames").replaceChildren();
  for (const method of methods) {
    const option = document.createElement("option");
    option.value = display(method.name);
    $("methodNames").append(option);
  }
  status(msg(`${methods.length} メソッドを取得`, `Methods loaded: ${methods.length}`));
});
$("call").onclick = () => action(async () => {
  const result = await api("call", {id: selected.id, method: $("method").value, arguments: JSON.parse($("arguments").value)});
  textIfChanged($("result"), display(result));
  await updateSnapshot();
});
$("create").onclick = () => action(async () => {
  const id = await api("create", {id: selected.id, class: $("class").value, name: $("name").value});
  await updateSnapshot();
  await inspect(id, $("name").value, true);
});
let deleteTarget = null;
$("delete").onclick = async () => {
  if (!selected || deleteTarget) return;
  const target = {id: selected.id, title: selected.title, session: currentSession};
  const pane = typeof gamePaneController === "undefined" ? null : gamePaneController;
  deleteTarget = target;
  try {
    await pane?.suspendForModal();
    if (currentSession !== target.session) {
      deleteTarget = null;
      pane?.resumeAfterModal();
      return;
    }
    textIfChanged($("confirmText"), msg(`${target.title} と子ノードを削除しますか？`, `Delete ${target.title} and its children?`));
    $("confirm").returnValue = "";
    $("confirm").showModal();
  } catch (error) {
    deleteTarget = null;
    pane?.resumeAfterModal();
    status(errorCopy(error));
  }
};
$("confirm").onclose = () => {
  const target = deleteTarget;
  deleteTarget = null;
  if (typeof gamePaneController !== "undefined") gamePaneController.resumeAfterModal();
  if (target && target.session === currentSession && $("confirm").returnValue === "delete") action(async () => {
    await api("delete", {id: target.id});
    if (selected?.id === target.id) clearInspector();
    await updateSnapshot();
  });
};
function tab(name) {
  activeTab = name;
  for (const [key, panel] of [["properties", "propertyPanel"], ["methods", "methodPanel"], ["signals", "signalsPanel"], ["console", "consolePanel"], ["objects", "objectsPanel"], ["values", "valuesPanel"], ["diagnostics", "diagnosticsPanel"], ["timeline", "timelinePanel"], ["patch", "patchPanel"]]) {
    $(panel).hidden = name !== key;
    $(key + "Tab").classList.toggle("active", name === key);
  }
  if (name === "console") $("expression").focus();
}
for (const name of ["properties", "methods", "console", "objects", "values"]) $(name + "Tab").onclick = () => tab(name);
function matchesValue(prop, query, mode) {
  if (mode === "name") return prop.name.toLowerCase().includes(query.toLowerCase());
  if (prop.value?.type === "Object" || ["Array", "Dictionary"].includes(prop.type) || prop.type.startsWith("Packed")) return false;
  const value = display(prop.value) ?? "";
  return mode === "exact" ? value === query : value.toLowerCase().includes(query.toLowerCase());
}
function renderValuePage() {
  const pages = Math.max(1, Math.ceil(valueHits.length / valuePageSize));
  $("valuePages").hidden = pages === 1;
  $("valuePageLabel").textContent = (valuePage + 1) + " / " + pages;
  $("valuePagePrev").disabled = valuePage === 0;
  $("valuePageNext").disabled = valuePage + 1 >= pages;
  const fragment = document.createDocumentFragment();
  const start = valuePage * valuePageSize;
  for (const {node, name, text} of valueHits.slice(start, start + valuePageSize)) {
    const button = document.createElement("button");
    button.className = "search-result";
    button.textContent = node[2] + " / " + name + " = " + text;
    button.title = node[3] + " · ID " + node[0];
    button.onclick = () => action(async () => {
      $("propertySearch").value = name;
      await inspect(node[0], node[2], true);
      tab("properties");
      const row = [...$("properties").children].find(row => row.dataset.property === name);
      if (row) row.onclick();
    });
    fragment.append(button);
  }
  $("valueResults").replaceChildren(fragment);
}
$("valuePagePrev").onclick = () => { if (valuePage > 0) { valuePage--; renderValuePage(); } };
$("valuePageNext").onclick = () => { if ((valuePage + 1) * valuePageSize < valueHits.length) { valuePage++; renderValuePage(); } };
$("cancelValues").onclick = () => { cancelSearch = true; };
$("findValues").onclick = () => action(async () => {
  const query = $("valueQuery").value, mode = $("valueMode").value;
  if (!query.trim()) throw uiError(msg("検索する値を入力してください", "Enter a value to search for"));
  cancelSearch = false;
  valueHits = []; valuePage = 0;
  renderValuePage();
  searching = true;
  pauseAfterSearch = false;
  buttons();
  let scanned = 0, skipped = 0, targets = [];
  try {
    targets = await api("snapshot");
    while (scanned < targets.length && !cancelSearch) {
      const ids = targets.slice(scanned, scanned + 32).map(node => node[0]);
      const batch = await api("inspect_batch", {ids, names_only: mode === "name"});
      for (const properties of batch) {
        const node = targets[scanned++];
        if (!properties) { skipped++; continue; }
        for (const prop of properties) {
          if (!matchesValue(prop, query, mode)) continue;
          const value = mode === "name" ? prop.type : String(display(prop.value) ?? "");
          const text = value.length > 512 ? value.slice(0, 512) + "…" : value;
          valueHits.push({node, name: prop.name, text});
        }
        if (cancelSearch) break;
      }
      textIfChanged($("valueProgress"), searchProgress(scanned, targets.length));
    }
  } finally {
    searching = false;
    renderValuePage();
    if (pauseAfterSearch && connected) await setGamePaused(true);
    pauseAfterSearch = false;
  }
  const end = cancelSearch ? msg("停止", "Stopped") : msg("完了", "Complete");
  const progress = [end, searchProgress(scanned, targets.length)];
  if (skipped) progress.push(msg(`未取得 ${skipped}`, `Skipped ${skipped}`));
  textIfChanged($("valueProgress"), joinUI(progress, " · "));
});
$("pick").onclick = () => action(async () => {
  await api("pick_arm", {armed: !picking});
  picking = !picking;
  $("pick").setAttribute("aria-pressed", String(picking));
  $("pickResults").replaceChildren(); $("pickResults").hidden = true;
  status(picking ? msg("ゲーム画面を左クリック · Escで解除 · ゲームにもクリックが届きます", "Click the game view · Esc cancels · The game also receives the click") : msg("画面選択を解除", "Picking cancelled"));
});
async function updatePick() {
  const result = await api("pick_status");
  if (!result.ready) return;
  picking = false;
  $("pick").setAttribute("aria-pressed", "false");
  $("pickResults").replaceChildren(...result.hits.map(hit => {
    const button = document.createElement("button");
    button.className = "search-result";
    button.textContent = hit.name + " · " + hit.kind;
    button.title = hit.path;
    button.onclick = () => action(async () => {
      $("propertySearch").value = "";
      await inspect(hit.id, hit.name, true); tab("properties");
    });
    return button;
  }));
  $("pickResults").hidden = !result.hits.length;
  status(result.hits.length ? msg(`${result.hits.length}候補 · 対象を選択`, `Candidates: ${result.hits.length} · Select a node`) :
    msg("候補なし · 選択解除", "No candidates · Picking ended"));
}
$("autoRefresh").onclick = () => {
  autoRefresh = !autoRefresh;
  const state = autoRefresh ? "ON" : "OFF";
  textIfChanged($("autoRefresh"), msg(`自動更新 ${state}`, `Auto-refresh ${state}`));
  iconButton($("autoRefresh"), "sync", autoRefresh ? msg("自動更新を停止", "Disable auto-refresh") : msg("自動更新を開始", "Enable auto-refresh"));
  $("autoRefresh").setAttribute("aria-pressed", String(autoRefresh));
};
$("reparent").onclick = () => action(async () => {
  const path = await api("reparent", {id: selected.id, path: $("parentPath").value});
  await updateSnapshot(); status(msg(`移動先 ${path}`, `Reparented to ${path}`));
});
function searchProgress(scanned, total) {
  return msg(`${scanned}/${total} ノード · ${valueHits.length} 件`,
    `${scanned}/${total} nodes · Matches: ${valueHits.length}`);
}
async function refreshLogs() {
  textIfChanged($("logs"), (await api("logs")).join("\n") || msg("ログなし", "No log output"));
}
$("refreshLogs").onclick = () => action(refreshLogs);
$("pauseKey").onchange = () => action(async () => {
  await api("pause_key", {key: $("pauseKey").value});
  await updateState();
});
$("expression").onkeydown = event => {
  if (event.ctrlKey && event.key === "Enter") { event.preventDefault(); if (connected && selected && !busy) $("evaluate").onclick(); }
};
function renderConsoleHistory() {
  $("consoleHistory").replaceChildren(...consoleRuns.map((run, index) => {
    const details = document.createElement("details"), summary = document.createElement("summary"), code = document.createElement("pre"), output = document.createElement("pre");
    details.open = index === 0;
    textIfChanged(summary, joinUI([`${run.ok ? "✓" : run.uncertain ? "?" : "!"} ${run.time}`,
      run.mode, run.target, `${run.elapsed}ms`], " · "));
    code.textContent = run.code;
    textIfChanged(output, run.output);
    details.className = run.ok ? "console-run" : "console-run failed";
    details.append(summary, code, output); return details;
  }));
  const blank = document.createElement("option"); blank.value = "";
  textIfChanged(blank, msg("履歴から入力", "Recall from history"));
  $("expressionHistory").replaceChildren(blank, ...consoleRuns.map((run, index) => {
    const option = document.createElement("option"); option.value = String(index); option.textContent = run.code.split("\n")[0].slice(0, 70); return option;
  }));
}
$("expressionHistory").onchange = () => {
  if ($("expressionHistory").value === "") return;
  const run = consoleRuns[Number($("expressionHistory").value)];
  if (run) { $("expression").value = run.code; $("consoleMode").value = run.mode; }
};
$("clearConsole").onclick = () => { consoleRuns.length = 0; renderConsoleHistory(); };
$("evaluate").onclick = () => action(async () => {
  const expression = $("expression").value;
  const mode = $("consoleMode").value === "exec" ? "exec" : "evaluate";
  const started = Date.now(), run = {code: expression, mode, target: joinUI([selected.title, " #" + selected.id]),
    time: new Date().toLocaleTimeString(), ok: false, output: ""};
  expressionResult = null;
  try {
    const result = await api(mode, mode === "exec" ? {id: selected.id, code: expression} : {id: selected.id, expression});
    run.ok = mode === "evaluate" || result.success;
    run.uncertain = Boolean(result.uncertain);
    expressionResult = run.ok ? result.value : null;
    const output = [
      result.output_source === "console-print-only" ? msg("コンソール内のprintのみ取得 · ゲーム内部の出力は含みません", "Captured console print output only") : "",
      ...(result.output || []),
      result.message,
      run.ok ? "→ " + display(result.value) : run.uncertain ? msg("null返却 · 判定保留", "Returned null · Outcome uncertain") : msg("実行エラー", "Execution error"),
      result.output_truncated ? msg("出力上限で省略 · 最大200行・各2048文字", "Output truncated · Up to 200 lines of 2,048 characters") : "",
      result.output_complete === false ? msg("出力取得が未完了 · ゲームログも確認してください", "Output incomplete · Check the game log") : ""
    ];
    run.output = joinUI(output.filter(Boolean), "\n");
  } catch (error) { run.output = errorCopy(error); status(run.output); }
  run.elapsed = Date.now() - started;
  consoleRuns.unshift(run); consoleRuns.splice(30);
  renderConsoleHistory();
  textIfChanged($("expressionResult"), run.ok ? "✓ " + display(expressionResult) : run.uncertain ?
    msg("? null返却 · 詳細は履歴を確認", "? Returned null · See history") :
    msg("! 実行エラー · 履歴を確認", "! Execution error · See history"));
  await updateSnapshot();
  await updateState();
});
$("inspectResult").onclick = () => action(async () => {
  if (selected) history.push(selected);
  await inspect(expressionResult.value, msg("式の結果", "Expression result")); tab("properties");
});
$("inspectId").onclick = () => action(async () => {
  const id = $("objectId").value.trim();
  if (!/^\d+$/.test(id)) throw uiError(msg("Object IDは整数で入力してください", "Enter an integer object ID"));
  if (selected) history.push(selected);
  await inspect(id, "Object " + id, nodes.some(node => node[0] === id)); tab("properties");
});
$("loadSingletons").onclick = () => action(async () => {
  const result = await api("singletons");
  $("singletons").replaceChildren(...result.map(([name, id, kind]) => {
    const button = document.createElement("button"); button.textContent = name; button.title = kind;
    button.onclick = () => action(async () => {
      if (selected) history.push(selected);
      await inspect(id, name); tab("properties");
    });
    return button;
  }));
});
async function sampleWatches(background = false) {
  let count = 0;
  for (const [key, entry] of [...watches]) {
    if (background && busy) break;
    if (!entry.active || entry.frozen || watches.get(key) !== entry) continue;
    try {
      const value = await api("get", {id: entry.id, name: entry.name, watch: typeof timelineRecording !== "undefined" && timelineRecording});
      if (entry.frozen || watches.get(key) !== entry) continue;
      entry.value = value;
      if (typeof sampleWatch === "function") sampleWatch(entry);
      count++;
    } catch (error) {
      if (recovering) break;
      if (entry.frozen || watches.get(key) !== entry) continue;
      entry.active = false;
      entry.error = error.message;
    }
    updateWatchRow(entry);
  }
  watchButtons();
  return count;
}
$("sampleWatches").onclick = () => action(async () => {
  const count = await sampleWatches();
  status(count ? msg(`${count} 項目を取得`, `Watches sampled: ${count}`) :
    msg("取得できる監視項目がありません", "No watches available to sample"));
});
function startRecovery(result, error) {
  if (!currentSession) return;
  recovering = {unknown: result.code === "outcome_unknown" ? error : "", deadline: Date.now() + 30000};
  connected = false;
  textIfChanged($("connection"), msg("再接続中", "Reconnecting"));
  textIfChanged($("consoleState"), msg("再接続中", "Reconnecting"));
  status(error);
  buttons();
}

async function recoverConnection() {
  const pending = recovering;
  const result = await api("reconnect");
  if (recovering !== pending) return;
  if (result.state === "exited" || Date.now() >= pending.deadline && result.state !== "connected") {
    disconnect(pending.unknown || (result.state === "exited" ? msg("ゲームが終了しました", "The game closed") : msg("再接続の待機時間を超えました", "The connection could not be restored in time")));
    return;
  }
  if (result.state !== "connected") return;
  recovering = null;
  connected = true;
  textIfChanged($("connection"), "Godot " + result.version);
  await updateSnapshot();
  await updateState();
  if (selected) {
    try { await inspect(selected.id, selected.title, selected.node); }
    catch (error) { if (recovering) throw error; clearInspector(); }
  }
  status(pending.unknown ? joinUI([msg("接続復帰", "Reconnected"), pending.unknown], " · ") :
    msg("接続が復帰しました", "Connection restored"));
  buttons();
}

function disconnect(message) {
  connected = false;
  currentSession = null;
  recovering = null;
  if (typeof endTimeline === "function") endTimeline();
  if (typeof gamePaneController !== "undefined") gamePaneController.prepare(false);
  picking = false;
  $("pick").setAttribute("aria-pressed", "false");
  for (const entry of watches.values()) {
    entry.active = false;
    entry.error ||= msg("接続切断", "Disconnected");
    updateWatchRow(entry);
  }
  textIfChanged($("connection"), msg("接続切断", "Disconnected"));
  textIfChanged($("consoleState"), msg("接続切断", "Disconnected"));
  status(message);
  buttons();
}
async function poll() {
  if (recovering && !busy) {
    const attempt = recovering;
    try { await enqueue(recoverConnection); }
    catch (error) {
      if (recovering === attempt) disconnect(attempt.unknown || errorCopy(error));
      else if (!recovering && connected) disconnect(errorCopy(error));
    }
  } else if (connected && !busy && (autoRefresh || picking || (typeof timelineRecording !== "undefined" && timelineRecording) || (typeof practicalNeedsPoll === "function" && practicalNeedsPoll()))) {
    try { await enqueue(async () => {
      if (!connected) return;
      if (picking) await updatePick();
      if (typeof practicalPoll === "function") await practicalPoll();
      if (!busy && typeof pollTimeline === "function") await pollTimeline();
      if (!autoRefresh || busy) return;
      await updateSnapshot();
      if (busy) return;
      await updateState();
      if (busy) return;
      await sampleWatches(true);
      if (!busy && activeTab === "console") await refreshLogs();
    });
    } catch (error) {
      if (!recovering) disconnect(errorCopy(error));
    }
  }
  setTimeout(poll, Number($("refreshInterval").value) || 500);
}
for (const [id, icon, label] of [
  ["pick", "crosshair", msg("ゲーム画面から選択 · 再クリックで解除", "Pick from the game view · Click again to cancel")],
  ["valuesTab", "search", msg("シーン内の値を検索", "Find values in the scene")], ["findValues", "search", msg("シーンツリーのプロパティを検索", "Search properties in the scene tree")],
  ["cancelValues", "close", msg("検索を停止", "Stop search")],
  ["valuePagePrev", "back", msg("前の検索結果", "Previous page of results")], ["valuePageNext", "forward", msg("次の検索結果", "Next page of results")],
  ["clearConsole", "trash", msg("実行履歴を消去", "Clear console history")],
  ["sessionFolder", "disk", msg("セッション保存先を選択", "Choose session storage")],
  ["saveImportFolder", "folder", msg("初回起動時にセーブをコピー", "Import saves on first launch")],
  ["browse", "folder", msg("実行ファイルを選択", "Select the game executable")], ["launch", "play", msg("ゲームを起動", "Launch the game")],
  ["pause", "pause", msg("ゲームを一時停止", "Pause the game")], ["setSpeed", "gauge", msg("入力したゲーム速度を適用", "Apply the game speed")],
  ["autoRefresh", "sync", msg("自動更新を停止", "Disable auto-refresh")], ["back", "back", msg("参照元へ戻る", "Back to previous object")],
  ["propertiesTab", "sliders", msg("プロパティ", "Properties")], ["methodsTab", "bolt", msg("メソッド・ノード操作", "Methods and node actions")],
  ["consoleTab", "terminal", msg("コンソール", "Console")], ["objectsTab", "cube", msg("オブジェクト", "Objects")],
  ["undo", "undo", msg("最後のプロパティの値を戻す", "Undo the last property edit")], ["undoDrop", "trash", msg("最後のUndo履歴を破棄", "Discard the last undo entry")], ["refreshProperties", "sync", msg("プロパティを再取得", "Refresh properties")],
  ["apply", "check", msg("値を適用", "Apply value")], ["reference", "external", msg("参照先のObjectを開く", "Open the referenced object")],
  ["watch", "eye", msg("このプロパティを監視", "Watch this property")], ["loadMethods", "list", msg("メソッド一覧を取得", "List methods")],
  ["call", "play", msg("メソッドを呼び出す", "Call the method")], ["create", "plus", msg("子ノードを作成", "Create a child node")],
  ["reparent", "move", msg("親を変更 · Transformを維持 · Undo対象外", "Reparent and keep the transform · Undo unavailable")],
  ["delete", "trash", msg("選択ノードと子ノードを削除", "Delete the selected node and its children")], ["evaluate", "play", msg("コードを実行 · Ctrl+Enter · 副作用はUndo対象外", "Run code · Ctrl+Enter · Side effects cannot be undone")],
  ["inspectResult", "external", msg("実行結果のObjectを調査", "Inspect the returned object")], ["refreshLogs", "sync", msg("ゲームログを再取得", "Refresh the game log")],
  ["inspectId", "search", msg("Object IDを調査", "Inspect object by ID")], ["loadSingletons", "list", msg("シングルトン一覧を取得", "List singletons")],
  ["sampleWatches", "sync", msg("監視中の項目を今すぐ取得", "Sample watched properties now")],
  ["exportWatches", "export", msg("監視履歴をCSVに保存", "Save watch history as CSV")],
  ["stopWatch", "close", msg("すべての監視を解除", "Stop all watches")]
]) iconButton($(id), icon, label);
$("autoRefresh").setAttribute("aria-pressed", "true");
buttons();
poll();
