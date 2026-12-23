/** The Mac app's extras, with plain-browser fallbacks. */

import { el } from "./dom.js";
import { ask } from "./menu.js";

const bridge = window.webkit?.messageHandlers?.app;
export const isNative = Boolean(bridge);

/** Ask for a folder. Resolves to a path, or null when cancelled. */
export function chooseFolder() {
  if (isNative) return bridge.postMessage({ action: "chooseFolder" });
  return ask({ label: "Folder path", placeholder: "/Users/you/project", confirm: "Use folder" });
}

export function saveFile(name, text) {
  if (isNative) return bridge.postMessage({ action: "saveFile", name, text });
  const url = URL.createObjectURL(new Blob([text], { type: "text/markdown" }));
  el("a", { href: url, download: name }).click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

/**
 * Put formatted and plain text on the clipboard. WebKit would rewrite the HTML
 * with this window's colours, so in dark mode it would paste as white text.
 */
export function writeClipboard(html, text) {
  if (isNative) return bridge.postMessage({ action: "copy", html, text });
  const blob = (type, content) => new Blob([content], { type });
  return navigator.clipboard.write([
    new ClipboardItem({ "text/html": blob("text/html", html), "text/plain": blob("text/plain", text) }),
  ]);
}

/** Speech to text, by macOS. What it hears arrives at `localChat.heard`. */
export const dictation = isNative ? {
  start: (session, terms) => bridge.postMessage({ action: "startDictation", session, terms: terms.join("\n") }),
  stop: (session) => bridge.postMessage({ action: "stopDictation", session }),
} : null;

/** Bounce the Dock icon once if you are in another app. */
export const getAttention = () => bridge?.postMessage({ action: "attention" });

/** The app's own version. A browser has none. */
export const appVersion = async () => bridge?.postMessage({ action: "version" });

/** The version to update to, if the app found one. A browser has nothing to update. */
export const newerVersion = async () => bridge?.postMessage({ action: "newerVersion" });
export const checkForUpdates = () => bridge.postMessage({ action: "checkForUpdates" });

/** Let empty title bar space move and zoom the window. */
if (isNative) {
  document.documentElement.classList.add("native");
  document.addEventListener("mousedown", (event) => {
    const bar = event.target.closest("[data-drag]");
    if (!bar || event.button || event.target.closest("button, [contenteditable=true]")) return;
    bridge.postMessage({ action: event.detail === 2 ? "zoom" : "drag" });
  });
}
