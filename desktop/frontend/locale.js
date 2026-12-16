const languageStorageKey = "godotprobe.language";
let uiLanguage = "ja";
try {
  if (localStorage.getItem(languageStorageKey) === "en") uiLanguage = "en";
} catch {}

class UIMessage {
  constructor(ja, en) {
    this.ja = ja;
    this.en = en;
  }
  toString() {
    return this[uiLanguage];
  }
}

const msg = (ja, en) => new UIMessage(ja, en);
const joinUI = (parts, separator = "") => msg(
  parts.map(part => part instanceof UIMessage ? part.ja : part).join(separator),
  parts.map(part => part instanceof UIMessage ? part.en : part).join(separator)
);
const uiBindings = new WeakMap();

function uiError(message) {
  return Object.assign(new Error(String(message)), {uiMessage: message});
}

const errorCopy = error => error.uiMessage ?? error.message;

function renderUIField(element, field, message) {
  const value = String(message);
  if (field === "textContent" || field === "title") {
    if (element[field] !== value) element[field] = value;
  } else if (element.getAttribute(field) !== value) {
    element.setAttribute(field, value);
  }
}

// Bind only app-authored messages. Ordinary game values and diagnostics stay literal.
function setUIField(element, field, value) {
  let fields = uiBindings.get(element);
  if (value instanceof UIMessage) {
    if (!fields) uiBindings.set(element, fields = new Map());
    fields.set(field, value);
  } else {
    fields?.delete(field);
  }
  renderUIField(element, field, value);
}

function setUILanguage(language) {
  uiLanguage = language;
  document.documentElement.lang = language;
  for (const element of document.querySelectorAll("*")) {
    const fields = uiBindings.get(element);
    if (fields) for (const [field, message] of fields) renderUIField(element, field, message);
  }
  try {
    localStorage.setItem(languageStorageKey, language);
  } catch {}
}

for (const [attribute, field] of [
  ["data-en", "textContent"], ["data-en-title", "title"],
  ["data-en-placeholder", "placeholder"], ["data-en-aria-label", "aria-label"]
]) {
  for (const element of document.querySelectorAll("[" + attribute + "]")) {
    const japanese = field === "textContent" ? element.textContent : element.getAttribute(field);
    setUIField(element, field, msg(japanese, element.getAttribute(attribute)));
  }
}

const languageSwitch = document.getElementById("languageSwitch");
setUIField(languageSwitch, "textContent", msg("English", "日本語"));
setUIField(languageSwitch, "title", msg("Switch to English", "日本語に切り替える"));
setUIField(languageSwitch, "aria-label", msg("Switch to English", "日本語に切り替える"));
languageSwitch.onclick = () => setUILanguage(uiLanguage === "ja" ? "en" : "ja");
document.documentElement.lang = uiLanguage;
