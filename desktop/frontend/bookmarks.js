let bookmarks = [], bookmarksReady = false;

function nodeBookmark(id, name = "") {
  const node = treeRows.get(id)?.node;
  if (!node || node[1] === "0") return null;

  const names = [];
  let scene = "";
  let current = node;
  while (current) {
    names.unshift(current[2]);
    scene ||= current[4];
    if (current[1] === "0") return {path: "/" + names.join("/"), kind: node[3], scene: scene || "", property: name};
    current = treeRows.get(current[1])?.node;
  }
  return null;
}

function isBookmarked(bookmark) {
  return Boolean(bookmark && bookmarks.some(saved =>
    saved.path === bookmark.path && saved.kind === bookmark.kind &&
    saved.scene === bookmark.scene && saved.property === bookmark.property
  ));
}

function bookmarkButtons() {
  $("bookmarks").hidden = !connected || !bookmarks.length;
  const node = nodeBookmark(selected?.id);
  const item = property && node ? {...node, property: property.name} : null;
  disabledIfChanged($("locateNode"), !connected || busy || !selected?.node || !treeRows.has(selected.id));
  for (const [id, bookmark, label, english] of [
    ["bookmarkNode", node, "ノード", "node"],
    ["bookmarkProperty", item, "プロパティ", "property"]
  ]) {
    const button = $(id), pinned = isBookmarked(bookmark);
    disabledIfChanged(button, !connected || busy || !bookmarksReady || !bookmark);
    iconButton(button, "pin", pinned ?
      msg(`${label}のピン留めを解除`, `Unpin ${english}`) : msg(`${label}をピン留め`, `Pin ${english}`));
    if (button.getAttribute("aria-pressed") !== String(pinned)) button.setAttribute("aria-pressed", String(pinned));
  }
}

function resetBookmarks() {
  bookmarksReady = false;
  $("bookmarks").open = false;
  renderBookmarks([]);
}

async function loadBookmarks() {
  const saved = await api("bookmarks");
  bookmarksReady = true;
  renderBookmarks(saved);
}

function revealNode(id, focus = false) {
  const row = treeRows.get(id);
  if (!row) throw uiError(msg("対象ノードは現在のシーンにありません", "The target node is absent from the current scene"));
  if (row.hidden) {
    if ($("search").value) $("search").value = "";
    let parent = treeRows.get(row.node[1]);
    while (parent) {
      collapsed.delete(parent.node[0]);
      parent = treeRows.get(parent.node[1]);
    }
    renderTree();
  }
  row.scrollIntoView({block: "nearest"});
  if (focus) row.children[1].focus();
}

async function openBookmark(saved, watch = false) {
  await updateSnapshot();
  const name = saved.path.split("/").at(-1);
  const node = nodes.find(row => {
    if (row[2] !== name || row[3] !== saved.kind) return false;
    const current = nodeBookmark(row[0]);
    return current?.path === saved.path && current.scene === saved.scene;
  });
  if (!node) throw uiError(msg("ピン留めしたノードは現在のシーンにありません", "The pinned node is absent from the current scene"));

  await inspect(node[0], node[2], true);
  tab("properties");
  revealNode(node[0]);
  if (!saved.property) return;
  const row = [...$("properties").children].find(item => item.dataset.property === saved.property);
  if (!row) throw uiError(msg("ピン留めしたプロパティが見つかりません", "Pinned property not found"));
  if (row.hidden) {
    $("propertySearch").value = "";
    filterProperties();
  }
  row.click();
  row.scrollIntoView({block: "nearest"});
  if (watch) watchSelectedProperty();
}

async function setBookmark(bookmark, pinned) {
  renderBookmarks(await api("bookmark_set", {bookmark, pinned}));
  status(joinUI([pinned ? msg("ピン留め", "Pinned") : msg("ピン留め解除", "Unpinned"), bookmark.property || bookmark.path], " · "));
}

function renderBookmarks(saved) {
  bookmarks = saved;
  textIfChanged($("bookmarkCount"), String(saved.length));
  const fragment = document.createDocumentFragment();
  for (const bookmark of saved) {
    const row = document.createElement("div");
    row.className = "bookmark-row";

    const open = document.createElement("button");
    open.className = "bookmark-open";
    open.textContent = bookmark.path.split("/").at(-1) + (bookmark.property ? " · " + bookmark.property : "");
    open.title = bookmark.path + (bookmark.property ? " · " + bookmark.property : "") + (bookmark.scene ? "\n" + bookmark.scene : "");
    open.onclick = () => action(() => openBookmark(bookmark));
    row.append(open);

    if (bookmark.property) {
      const watch = document.createElement("button");
      iconButton(watch, "eye", msg(`${bookmark.property} の監視を開始`, `Watch ${bookmark.property}`));
      watch.onclick = () => action(() => openBookmark(bookmark, true));
      row.append(watch);
    }

    const remove = document.createElement("button");
    iconButton(remove, "close", msg("ピン留めを解除", "Remove pin"));
    remove.onclick = () => action(() => setBookmark(bookmark, false));
    row.append(remove);
    fragment.append(row);
  }
  $("bookmarkRows").replaceChildren(fragment);
  bookmarkButtons();
}

for (const id of ["bookmarkNode", "bookmarkProperty"]) {
  $(id).onclick = () => {
    const objectId = selected?.id;
    const name = id === "bookmarkProperty" ? property?.name : "";
    if (!bookmarksReady || name === undefined) return;
    action(async () => {
      await updateSnapshot();
      const bookmark = nodeBookmark(objectId, name);
      if (!bookmark) throw uiError(msg("対象ノードは現在のシーンにありません", "The target node is absent from the current scene"));
      const pin = !isBookmarked(bookmark);
      await setBookmark(bookmark, pin);
      if (pin) $("bookmarks").open = true;
    });
  };
}
iconButton($("locateNode"), "crosshair", msg("選択ノードをツリーで表示", "Show selected node in the tree"));
$("locateNode").onclick = () => action(async () => {
  const id = selected?.id;
  await updateSnapshot();
  revealNode(id, true);
});
bookmarkButtons();
