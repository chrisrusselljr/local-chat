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

/** Bounce the Dock icon once if you are in another app. */
export const getAttention = () => bridge?.postMessage({ action: "attention" });

/** Let empty title bar space move and zoom the window. */
if (isNative) {
  document.documentElement.classList.add("native");
  document.addEventListener("mousedown", (event) => {
    const bar = event.target.closest("[data-drag]");
    if (!bar || event.button || event.target.closest("button, [contenteditable=true]")) return;
    bridge.postMessage({ action: event.detail === 2 ? "zoom" : "drag" });
  });
}
