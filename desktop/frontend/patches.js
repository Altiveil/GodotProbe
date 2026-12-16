let patchRows = [], patchReports = [], patchToken = null, patchUndoCount = 0, patchNames = [];
let patchControls = [];
const patchStates = {
  ready: msg("適用可", "Ready"), same: msg("変更済み", "Already changed"), missing: msg("対象なし", "Target missing"), identity: msg("対象が一致しない", "Target mismatch"),
  type: msg("型・プロパティが一致しない", "Type or property mismatch"), conflict: msg("現在値が変化", "Current value changed"), skipped: msg("未適用", "Not applied"),
  applied: msg("適用済み", "Applied"), target_lost: msg("編集後に対象が消失", "Target disappeared after edit"), adjusted: msg("読み戻しが異なる", "Read-back differs")
};
const patchIdentityFields = ["name", "filename", "scene_file_path", "owner", "unique_name_in_owner"];

function patchDocument() {
  return {format: "godot-probe-patch", version: 1, operations: patchRows};
}

function patchButtons() {
  const live = connected && !busy;
  disabledIfChanged($("patchPick"), !live || !selected?.node || !property?.editable || patchIdentityFields.includes(property?.name));
  for (const id of ["patchSave", "patchExport", "patchPreview"]) disabledIfChanged($(id), !live || !patchRows.length);
  for (const id of ["patchImport", "patchLibrary", "patchName"]) disabledIfChanged($(id), !live);
  disabledIfChanged($("patchClear"), !live || !patchRows.length);
  disabledIfChanged($("patchRemove"), !live || !patchNames.includes($("patchName").value.trim()));
  disabledIfChanged($("patchApply"), !live || !patchToken);
  disabledIfChanged($("patchUndo"), !live || !patchUndoCount);
  for (const control of patchControls) disabledIfChanged(control, !live);
}

function setPatchReports(reports = []) {
  patchReports = reports;
  for (const [index, row] of [...$("patchRows").children].entries()) {
    const report = reports[index];
    const output = row.children[2];
    if (!report) {
      textIfChanged(output, "");
      output.dataset.state = "";
    } else {
      textIfChanged(output, joinUI([patchStates[report.state] ?? report.state, report.current].filter(value => value !== undefined), " · "));
      output.dataset.state = report.state;
    }
  }
}

function patchChanged() {
  patchToken = null;
  setPatchReports();
  textIfChanged($("patchStatus"), patchRows.length ?
    msg(`${patchRows.length} 件 · 適用前チェック待ち`, `Draft rows: ${patchRows.length} · Check before applying`) :
    msg("Inspectorで変更したい値を入力し、＋でパッチに追加", "Enter a value in the Inspector and use + to add it to the patch"));
  patchButtons();
}

function renderPatchRows() {
  patchControls = [];
  const fragment = document.createDocumentFragment();
  for (const row of patchRows) {
    const entry = document.createElement("div"), heading = document.createElement("div");
    const target = document.createElement("strong"), remove = document.createElement("button");
    const fields = document.createElement("div"), result = document.createElement("output");
    entry.className = "patch-entry";
    heading.className = "row patch-row-heading";
    fields.className = "patch-fields";
    target.textContent = row.path + " · " + row.property;
    target.title = [row.class, row.type, row.scene].filter(Boolean).join(" · ");
    iconButton(remove, "close", msg("この変更を下書きから外す", "Remove this change from the draft"));
    remove.onclick = () => {
      patchRows = patchRows.filter(other => other !== row);
      renderPatchRows();
      patchChanged();
    };
    patchControls.push(remove);
    heading.append(target, remove);
    for (const [key, title] of [["before", msg("適用条件", "Expected value")], ["after", msg("適用する値", "New value")]]) {
      const label = document.createElement("label"), caption = document.createElement("span");
      const input = document.createElement("textarea");
      textIfChanged(caption, joinUI([title, row.type], " · "));
      input.rows = 1;
      input.value = row[key];
      setUIField(input, "aria-label", joinUI([title, row.property], " "));
      input.oninput = () => { row[key] = input.value; patchChanged(); };
      patchControls.push(input);
      label.append(caption, input);
      fields.append(label);
    }
    entry.append(heading, fields, result);
    fragment.append(entry);
  }
  $("patchRows").replaceChildren(fragment);
  setPatchReports(patchReports);
  patchButtons();
}

function renderPatchLibrary(names) {
  patchNames = names;
  const select = $("patchLibrary"), first = document.createElement("option");
  first.value = "";
  textIfChanged(first, msg("保存済みパッチ", "Saved patches"));
  select.replaceChildren(first, ...names.map(name => {
    const option = document.createElement("option");
    option.value = option.textContent = name;
    return option;
  }));
  const name = $("patchName").value.trim();
  select.value = names.includes(name) ? name : "";
  patchButtons();
}

function resetPatchWorkspace() {
  patchRows = [];
  patchUndoCount = 0;
  $("patchName").value = "";
  patchChanged();
  renderPatchRows();
  renderPatchLibrary([]);
}

function setPatchDocument(document) {
  patchRows = document.operations;
  patchChanged();
  renderPatchRows();
}

async function refreshAfterPatch() {
  await updateSnapshot();
  if (selected) await inspect(selected.id, selected.title, selected.node);
}

$("patchPick").onclick = () => action(async () => {
  const selection = await api("patch_pick", {id: selected.id, name: property.name, after: $("value").value});
  const previous = patchRows.find(row => row.path === selection.path && row.property === selection.property);
  if (previous) {
    if (previous.class !== selection.class || previous.scene !== selection.scene || previous.type !== selection.type)
      throw uiError(msg("下書きの対象と一致しません · この行を削除して追加し直してください", "Draft target mismatch · Remove this row and add it again"));
    previous.after = selection.after;
  } else {
    if (patchRows.length >= 64) throw uiError(msg("状態パッチは64件まで", "A patch can contain up to 64 changes"));
    patchRows.push(selection);
  }
  patchChanged();
  renderPatchRows();
  status(msg(`パッチに追加 · ${selection.property}`, `Added to patch · ${selection.property}`));
});
$("patchTab").onclick = () => {
  tab("patch");
  if (connected) action(async () => renderPatchLibrary(await api("patch_list")));
};
$("patchPreview").onclick = () => action(async () => {
  patchChanged();
  const result = await api("patch_preview", {patch: patchDocument()});
  patchToken = result.token;
  setPatchReports(result.reports);
  const count = result.reports.filter(item => item.state === "ready").length;
  textIfChanged($("patchStatus"), patchToken ? msg(`${count} 件を適用可能`, `Ready to apply: ${count}`) :
    msg("適用できる変更がありません · 各行を確認", "No changes ready to apply · Review each row"));
});
$("patchApply").onclick = () => action(async () => {
  if (!patchToken) return;
  const token = patchToken;
  patchToken = null;
  const result = await api("patch_apply", {token});
  if (result.undoable) patchUndoCount = result.undoable;
  setPatchReports(result.reports);
  const count = result.reports.filter(item => item.state === "applied").length;
  const needsReview = result.reports.some(item => !["applied", "same"].includes(item.state));
  const summary = msg(`${count} 件を適用`, `Applied: ${count}`);
  textIfChanged($("patchStatus"), needsReview ? joinUI([summary, msg("残りの結果を確認", "Review the remaining rows")], " · ") : summary);
  if (count || result.undoable) await refreshAfterPatch();
});
$("patchUndo").onclick = () => action(async () => {
  const result = await api("patch_undo");
  patchUndoCount = result.pending;
  patchChanged();
  const restored = msg(`${result.restored} 件を復元`, `Restored: ${result.restored}`);
  textIfChanged($("patchStatus"), result.error ? joinUI([restored, result.error], " · ") : restored);
  await refreshAfterPatch();
});
$("patchName").oninput = patchButtons;
$("patchLibrary").onchange = () => action(async () => {
  const name = $("patchLibrary").value;
  if (!name) return;
  if (patchRows.length && !window.confirm(msg("下書きを保存済みパッチに置き換えますか", "Replace the draft with the saved patch?"))) {
    $("patchLibrary").value = patchNames.includes($("patchName").value.trim()) ? $("patchName").value.trim() : "";
    return;
  }
  const document = await api("patch_load", {name});
  $("patchName").value = name;
  setPatchDocument(document);
});
$("patchSave").onclick = () => action(async () => {
  const name = $("patchName").value.trim();
  const overwrite = patchNames.includes(name);
  if (overwrite && !window.confirm(msg("同じ名前のパッチを上書きしますか", "Overwrite the patch with the same name?"))) return;
  renderPatchLibrary(await api("patch_save", {name, patch: patchDocument(), overwrite}));
  status(msg(`パッチを保存 · ${name}`, `Patch saved · ${name}`));
});
$("patchRemove").onclick = () => action(async () => {
  const name = $("patchName").value.trim();
  if (!window.confirm(msg(`保存済みパッチを削除しますか · ${name}`, `Delete saved patch “${name}”?`))) return;
  renderPatchLibrary(await api("patch_remove", {name}));
  status(msg(`保存済みパッチを削除 · ${name}`, `Deleted saved patch · ${name}`));
});
$("patchClear").onclick = () => action(async () => {
  if (!window.confirm(msg("下書きの全行を消去しますか", "Clear all draft rows?"))) return;
  patchRows = [];
  patchChanged();
  renderPatchRows();
});
$("patchImport").onclick = () => $("patchFile").click();
$("patchFile").onchange = () => {
  const file = $("patchFile").files?.[0];
  $("patchFile").value = "";
  if (!file) return;
  action(async () => {
    if (file.size > 512 * 1024) throw uiError(msg("ファイルは512 KiBまで", "The file must be at most 512 KiB"));
    if (patchRows.length && !window.confirm(msg("現在の下書きを読み込んだパッチに置き換えますか", "Replace the current draft with the imported patch?"))) return;
    let document;
    try { document = JSON.parse(await file.text()); }
    catch { throw uiError(msg("パッチファイルのJSONを読み込めません", "Could not read the JSON patch")); }
    setPatchDocument(await api("patch_validate", {patch: document}));
    $("patchName").value = "";
    $("patchLibrary").value = "";
  });
};
$("patchExport").onclick = () => action(async () => {
  const document = await api("patch_validate", {patch: patchDocument()});
  const response = await fetch("/patch-export", {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(document)
  });
  const result = await response.json();
  if (!result.ok) throw new Error(result.error);
  if (result.path) status(msg(`パッチを保存 · ${result.path}`, `Patch saved · ${result.path}`));
});
for (const [id, icon, label] of [
  ["patchTab", "check", msg("状態パッチで複数の変更をまとめる", "Group changes in a state patch")], ["patchPick", "plus", msg("入力した値を下書きに追加", "Add this value to the patch draft")],
  ["patchSave", "disk", msg("パッチをゲーム別に保存", "Save the patch for this game")], ["patchRemove", "trash", msg("保存済みパッチを削除", "Delete saved patch")],
  ["patchImport", "folder", msg("状態パッチのJSONを読み込む", "Import patch from JSON")], ["patchExport", "export", msg("状態パッチをJSONに保存", "Export patch as JSON")],
  ["patchUndo", "undo", msg("最新の一括適用を戻す", "Undo the latest batch")], ["patchClear", "trash", msg("下書きの全行を消去", "Clear all draft rows")]
]) iconButton($(id), icon, label);
resetPatchWorkspace();
