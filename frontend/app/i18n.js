import { gatewayErrors, messages } from "../i18n/messages.ts";

export function gatewayMessage(code) {
  if (Object.hasOwn(gatewayErrors, code)) return tr(gatewayErrors[code]);
  // Responses from a gateway running the previous release.
  if (Object.hasOwn(messages, code)) return tr(code);
}
const languageKey = "rexLanguage";
export function tr(key) {
  return document.documentElement.lang === "en" && Object.hasOwn(messages, key)
    ? messages[key]
    : key;
}
export function countLabel(count, unit) {
  const quantity = Number(count).toLocaleString(document.documentElement.lang);
  return document.documentElement.lang === "en"
    ? quantity + " " + tr(unit) + (Number(count) === 1 ? "" : "s")
    : quantity + unit;
}

// Dynamic status labels opt in. Compound labels are rendered by their owning view.
export function setMessage(el, key) {
  el.dataset.msg = key;
  el.textContent = tr(key);
}
export function localizeTemplate(root) {
  for (const el of root.querySelectorAll("[data-msg]")) {
    if (
      el.dataset.part === "route" &&
      el.closest("article")?.querySelector(".terminalSurface")
    )
      continue;
    const text = [...el.childNodes].find(
      (n) => n.nodeType === Node.TEXT_NODE && n.data.trim(),
    );
    if (text) text.data = tr(el.dataset.msg);
  }
  for (const attr of ["title", "aria-label", "placeholder"]) {
    const key = "data-msg-" + attr;
    for (const el of root.querySelectorAll("[" + key + "]")) {
      el.setAttribute(attr, tr(el.getAttribute(key)));
      if (
        attr === "title" &&
        (el.dataset.icon || el.hasAttribute("aria-label"))
      )
        el.setAttribute("aria-label", el.title);
    }
  }
}
function applyLanguage(value) {
  const lang = value === "zh-CN" ? value : "en";
  document.documentElement.lang = lang;
  for (const select of document.querySelectorAll("[data-language]"))
    select.value = lang;
  localizeTemplate(document);
  document.getElementById("recent").dataset.caption = tr("最近关闭的视图");
}

export function initI18n() {
  // Only bind the original UI template. Cloned panes inherit the same bindings.
  // Session names, file paths, document contents and terminal output are never scanned.
  for (const el of document.querySelectorAll("title, #login *, main *")) {
    for (const attr of ["title", "aria-label", "placeholder"]) {
      const key = el.getAttribute(attr);
      if (key && Object.hasOwn(messages, key))
        el.setAttribute("data-msg-" + attr, key);
    }
    for (const node of el.childNodes) {
      if (node.nodeType !== Node.TEXT_NODE) continue;
      const key = node.data.trim().replace(/\s+/g, " ");
      if (Object.hasOwn(messages, key)) el.dataset.msg = key;
    }
  }
  applyLanguage(localStorage.getItem(languageKey));
  for (const select of document.querySelectorAll("[data-language]")) {
    select.onchange = () => {
      const previous = document.documentElement.lang;
      applyLanguage(select.value);
      localStorage.setItem(languageKey, document.documentElement.lang);
      if (previous !== document.documentElement.lang)
        window.dispatchEvent(new Event("portico-language"));
    };
  }
}
