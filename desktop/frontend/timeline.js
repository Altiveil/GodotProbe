let timelineRecording = false, traceInterrupted = false;
let traceEvents = [], traceCursor = 0, traceDropped = 0, traceSelection = null, traceLimit = 60;
const traceCapacity = 1500;
const traceRows = new Map();
const traceLabels = {
  enter: msg("ツリーに追加", "Added to tree"), exit: msg("ツリーから離脱", "Left tree"), rename: msg("名前変更", "Renamed"), watch: msg("監視", "Watch"),
  operation: msg("操作", "Action"), overwrite: msg("編集後の変化", "Change after edit"), pause: msg("停止状態", "Pause state"), condition: msg("条件停止", "Conditional pause")
};
const traceKinds = {enter: "lifecycle", exit: "lifecycle", rename: "lifecycle", pause: "stop", condition: "stop"};

function timelineButtons() {
  disabledIfChanged($("timelineRecord"), !connected || busy);
  disabledIfChanged($("timelineExport"), !traceEvents.length || busy);
  disabledIfChanged($("timelineOpen"), !connected || busy || !treeRows.has(traceSelection?.id));
}

function resetTimeline() {
  timelineRecording = false; traceInterrupted = false;
  traceEvents = []; traceCursor = 0; traceDropped = 0; traceLimit = 60; traceSelection = null;
  traceRows.clear(); $("timelineEntries").replaceChildren();
  $("timelineSearch").value = ""; $("timelineKind").value = "";
  renderTimeline();
}

function endTimeline() {
  if (!timelineRecording) return;
  timelineRecording = false; traceInterrupted = true;
  if (activeTab === "timeline") renderTimeline();
}

function appendTrace(page) {
  if (!page.events.length && !page.dropped) return;
  traceCursor = page.cursor;
  traceEvents.push(...page.events);
  const overflow = Math.max(0, traceEvents.length - traceCapacity);
  if (overflow) traceEvents.splice(0, overflow);
  traceDropped += page.dropped + overflow;
  if (traceSelection && traceSelection.seq < traceEvents[0]?.seq) traceSelection = null;
  if (activeTab === "timeline") renderTimeline();
}

async function pollTimeline() {
  if (timelineRecording) appendTrace(await api("trace_read", {cursor: traceCursor}));
}

function matchingTrace() {
  const kind = $("timelineKind").value;
  const query = $("timelineSearch").value.trim().toLowerCase();
  return traceEvents.filter(event =>
    (!kind || (traceKinds[event.kind] ?? event.kind) === kind) &&
    (!query || [event.id, event.title, event.before, event.after, traceLabels[event.kind]]
      .some(value => String(value ?? "").toLowerCase().includes(query))));
}

function selectTrace(event) {
  traceSelection = event;
  $("timelineDetail").hidden = !event;
  if (!event) return;
  $("timelineTitle").textContent = event.title;
  const values = [
    event.before && msg(`前  ${event.before}`, `Before  ${event.before}`),
    event.after && msg(`後  ${event.after}`, `After  ${event.after}`)
  ].filter(Boolean);
  textIfChanged($("timelineValues"), values.length ? joinUI(values, "\n") : traceLabels[event.kind] ?? event.kind);
  timelineButtons();
}

function renderTimeline() {
  iconButton($("timelineRecord"), timelineRecording ? "stop" : "play", timelineRecording ? msg("記録停止", "Stop recording") : msg("記録開始", "Start recording"));
  const matches = matchingTrace();
  const phase = timelineRecording ? msg("● 記録中", "● Recording") : traceInterrupted ? msg("接続切断", "Disconnected") :
    traceEvents.length ? msg("記録停止", "Recording stopped") : msg("記録なし", "No events recorded");
  const counts = `${matches.length}/${traceEvents.length}`;
  const state = [phase, msg(`${counts} 件`, `${counts} events`)];
  if (traceDropped) state.push(msg(`保持範囲外 ${traceDropped} 件`, `Events dropped: ${traceDropped}`));
  textIfChanged($("timelineStatus"), joinUI(state, " · "));
  $("timelineMore").hidden = matches.length <= traceLimit;
  const list = $("timelineEntries"), visible = new Set();
  const latest = matches.slice(-traceLimit).reverse();
  for (const [index, event] of latest.entries()) {
    visible.add(event.seq);
    let button = traceRows.get(event.seq);
    if (!button) {
      button = document.createElement("button");
      const time = document.createElement("span"), kind = document.createElement("span"), title = document.createElement("span");
      button.className = "timeline-event";
      time.textContent = (event.ms / 1000).toFixed(3) + " s";
      textIfChanged(kind, traceLabels[event.kind] ?? event.kind);
      title.textContent = event.title;
      button.title = event.title;
      button.append(time, kind, title);
      button.onclick = () => selectTrace(event);
      traceRows.set(event.seq, button);
    }
    if (list.children[index] !== button) list.insertBefore(button, list.children[index] ?? null);
  }
  for (const [seq, row] of traceRows) if (!visible.has(seq)) { row.remove(); traceRows.delete(seq); }
  $("timelineDetail").hidden = !traceSelection;
  timelineButtons();
}

$("timelineTab").onclick = () => { tab("timeline"); renderTimeline(); };
$("timelineRecord").onclick = () => action(async () => {
  if (timelineRecording) {
    const finalPage = await api("trace_stop", {cursor: traceCursor});
    timelineRecording = false;
    appendTrace(finalPage);
  } else {
    await api("trace_start");
    resetTimeline();
    timelineRecording = true;
    await pollTimeline();
  }
  renderTimeline();
});
$("timelineOpen").onclick = () => action(async () => {
  const row = treeRows.get(traceSelection?.id);
  if (row) { await inspect(row.node[0], row.node[2], true); tab("properties"); }
});
$("timelineMore").onclick = () => { traceLimit += 60; renderTimeline(); };
$("timelineKind").onchange = $("timelineSearch").oninput = () => { traceLimit = 60; renderTimeline(); };
$("timelineExport").onclick = () => action(async () => {
  const events = matchingTrace();
  if (!events.length) return status(msg("保存できる記録がありません", "No events to export"));
  const response = await fetch("/timeline-export", {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({version: 1, dropped: traceDropped, interrupted: traceInterrupted, events})
  });
  const result = await response.json();
  if (!result.ok) throw new Error(result.error);
  if (result.path) status(msg(`記録を保存 · ${result.path}`, `Timeline saved · ${result.path}`));
});
iconButton($("timelineTab"), "list", msg("ランタイムのタイムライン", "Runtime timeline"));
iconButton($("timelineExport"), "export", msg("表示条件に一致するイベントをJSON保存", "Save filtered events as JSON"));
iconButton($("timelineOpen"), "external", msg("生存中のノードをインスペクタで開く", "Open the live node in the Inspector"));
renderTimeline();
