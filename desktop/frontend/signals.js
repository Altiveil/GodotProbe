let signalSnapshot = null;
let signalLimit = 60;
const signalFlags = [[1, msg("遅延", "Deferred")], [2, msg("永続", "Persistent")], [4, msg("1回", "One-shot")], [8, msg("参照カウント", "Reference counted")]];
const signalLabels = {incoming: msg("受信", "Incoming"), outgoing: msg("送信", "Outgoing"), definitions: msg("定義", "Definition")};

function signalButtons() {
  disabledIfChanged($("signalRefresh"), !connected || !selected || busy);
  if (signalSnapshot && (!connected || currentSession !== signalSnapshot.session || selected?.id !== signalSnapshot.id)) {
    signalSnapshot = null;
    renderSignals();
  }
}

async function loadSignals() {
  if (!connected || !selected) return;
  const {id} = selected, session = currentSession;
  const snapshot = await api("signals", {id});
  if (!connected || selected?.id !== id || currentSession !== session) return;
  signalSnapshot = {id, session, snapshot};
  signalLimit = 60;
  renderSignals();
}

function renderSignals() {
  const list = $("signalRows"), output = $("signalStatus");
  list.replaceChildren();
  if (!signalSnapshot) {
    textIfChanged(output, selected ? msg("再取得でシグナルを表示", "Refresh to show signals") : msg("オブジェクトを選択", "Select an object"));
    $("signalMore").hidden = true;
    return;
  }
  const {snapshot} = signalSnapshot;
  const direction = $("signalDirection").value || "both";
  const directions = direction === "both" ? ["outgoing", "incoming"] : [direction];
  const query = $("signalSearch").value.trim().toLowerCase();
  const matches = directions.flatMap(type => snapshot[type]
    .filter(row => !query || [row.name, row.method, row.peer?.label, row.peer?.id, ...(row.arguments ?? [])]
      .some(value => String(value ?? "").toLowerCase().includes(query)))
    .map(row => ({type, row})));
  matches.sort((a, b) => a.row.name.localeCompare(b.row.name) ||
    (a.row.peer?.label ?? "").localeCompare(b.row.peer?.label ?? ""));

  const summary = [matches.length ? msg(`${matches.length} 件`, `Matches: ${matches.length}`) : query ? msg("一致なし", "No matches") : msg("該当する接続なし", "No matching connections")];
  if (snapshot.blocked) summary.push(msg("選択対象のシグナル送信はブロック中", "The selected object blocks outgoing signals"));
  if (directions.some(type => snapshot.partial.includes(type))) summary.push(msg("一部のみ取得", "Partial results"));
  textIfChanged(output, joinUI(summary, " · "));
  $("signalMore").hidden = matches.length <= signalLimit;

  const fragment = document.createDocumentFragment();
  for (const {type, row} of matches.slice(0, signalLimit)) {
    const entry = document.createElement("div"), label = document.createElement("small");
    const details = document.createElement("div"), title = document.createElement("strong");
    entry.className = "signal-entry";
    textIfChanged(label, signalLabels[type]);
    title.textContent = row.name;
    details.append(title);
    if (type === "definitions") {
      const names = row.arguments.filter(Boolean).join(", ");
      details.append(document.createElement("br"));
      const args = document.createElement("span");
      const info = (names ? " · " + names : "") + (row.argument_count > row.arguments.length ? " …" : "");
      textIfChanged(args, msg(`${row.argument_count} 引数${info}`, `Arguments: ${row.argument_count}${info}`));
      details.append(args);
    } else {
      const link = document.createElement("button");
      link.className = "signal-link";
      const endpoint = row.peer?.label ?? msg("対象を取得できないCallable", "Callable target unavailable");
      textIfChanged(link, type === "incoming" ? joinUI([endpoint, " → ", row.method]) : joinUI(["→ ", endpoint, " · ", row.method]));
      setUIField(link, "title", row.peer ? endpoint + " · #" + row.peer.id : endpoint);
      link.disabled = !row.peer || row.peer.id === selected?.id;
      link.onclick = () => action(async () => {
        const origin = selected;
        await inspect(row.peer.id, row.peer.label, row.peer.node);
        if (origin) history.push(origin);
      });
      details.append(link);

      const metadata = (row.flags === null ? [] : signalFlags.filter(([mask]) => row.flags & mask).map(([, name]) => name));
      if (row.bound) metadata.push(row.bound > 0 ? msg(`束縛 +${row.bound}`, `Bound +${row.bound}`) :
        msg(`引数 ${row.bound}`, `Arguments ${row.bound}`));
      if (row.custom) metadata.push(msg("カスタムCallable", "Custom callable"));
      if (metadata.length) {
        const flags = document.createElement("span");
        flags.className = "signal-flags";
        textIfChanged(flags, joinUI(metadata, " · "));
        details.append(flags);
      }
    }
    entry.append(label, details);
    fragment.append(entry);
  }
  list.append(fragment);
}

$("signalsTab").onclick = () => {
  tab("signals");
  if (connected && selected) action(loadSignals);
};
$("signalRefresh").onclick = () => action(loadSignals);
$("signalDirection").onchange = $("signalSearch").oninput = () => { signalLimit = 60; renderSignals(); };
$("signalMore").onclick = () => { signalLimit += 60; renderSignals(); };
iconButton($("signalsTab"), "move", msg("シグナル接続を調べる", "Inspect signal connections"));
iconButton($("signalRefresh"), "sync", msg("シグナル接続を再取得", "Refresh signal connections"));
signalButtons();
