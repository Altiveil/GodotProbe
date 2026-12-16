const gamePaneController = (() => {
  const pane = $("gamePane");
  const viewport = $("gameViewport");
  const resumeButton = $("resumeGameInput");
  const inputButton = $("gameInputMode");
  let pid = null, previous = "", pending = null, inputAction = null;
  let refreshRequested = false, modalSuspended = false;
  function bounds() {
    const r = viewport.getBoundingClientRect();
    return [r.left / innerWidth, r.top / innerHeight, r.right / innerWidth, r.bottom / innerHeight];
  }
  function prepare(enabled) {
    pid = null;
    previous = "";
    inputAction = null;
    modalSuspended = false;
    renderMode("game");
    pane.hidden = !enabled;
    inputButton.hidden = !enabled;
    $("workspace").classList.toggle("game-layout", enabled);
  }
  function renderMode(mode) {
    const inspector = mode === "inspector";
    textIfChanged(inputButton, mode === "game" ? msg("F9 Inspector操作", "F9 Inspector input") : msg("F9 ゲーム操作", "F9 Game input"));
    const pressed = String(inspector);
    if (inputButton.getAttribute("aria-pressed") !== pressed) inputButton.setAttribute("aria-pressed", pressed);
    const hideResume = mode !== "hidden";
    if (resumeButton.hidden !== hideResume) resumeButton.hidden = hideResume;
  }
  function sync(refresh = false) {
    if (!pid) return;
    if (pending) {
      refreshRequested ||= refresh;
      return pending;
    }
    const owner = pid;
    const nextInput = inputAction;
    inputAction = null;
    const rect = bounds();
    const visible = !document.hidden && !modalSuspended && !$("confirm").open
      && rect[2] > rect[0] && rect[3] > rect[1];
    const key = JSON.stringify([rect, visible, innerWidth, innerHeight, devicePixelRatio]);
    pending = (async () => {
      try {
        const state = await api("game_pane", {pid: owner, bounds: rect, visible, move: previous !== key, input_action: nextInput});
        if (pid !== owner) return;
        if (!state) {
          prepare(false);
          return;
        }
        previous = key;
        renderMode(state.input_mode);
        if (state.focus_target && visible && !modalSuspended && !document.hidden && !$("confirm").open) {
          await fetch("/focus-embedded-game", {
            method: "POST", headers: {"Content-Type": "application/json"},
            body: JSON.stringify({hwnd: state.focus_target, pid: owner})
          });
        }
        return state;
      } catch (error) {
        if (pid === owner) status(errorCopy(error));
      }
    })().finally(() => {
      pending = null;
      const again = refreshRequested;
      refreshRequested = false;
      if (pid && (pid !== owner || inputAction || again)) sync();
    });
    return pending;
  }
  async function suspendForModal() {
    modalSuspended = true;
    if (pending) await pending;
    for (let attempt = 0; attempt < 6 && pid; attempt++) {
      const state = await sync();
      if (!pid || state?.visible === false) return;
      if (!state) break;
      await new Promise(resolve => setTimeout(resolve, 40));
    }
    if (pid) throw uiError(msg("ゲーム画面を一時的に隠せませんでした", "Could not temporarily hide the game view"));
  }
  function resumeAfterModal() {
    modalSuspended = false;
    sync(true);
  }
  inputButton.onclick = () => { inputAction = "toggle"; sync(); };
  resumeButton.onclick = () => { inputAction = "resume"; sync(); };
  new ResizeObserver(() => sync(true)).observe(viewport);
  window.addEventListener("resize", () => sync(true));
  document.addEventListener("visibilitychange", () => sync(true));
  setInterval(sync, 500);
  return {bounds, prepare, suspendForModal, resumeAfterModal, activate(value) { pid = value; sync(); }};
})();
