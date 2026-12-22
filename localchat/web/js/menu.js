/** The one pop-up menu and the one text dialog, used all over the app. */

import { $, el } from "./dom.js";

const menu = $("menu");
let opener = null;
let before = null; // What had the focus, usually the message box.

export const isMenuOpen = () => !menu.hidden;

/** items: [{label, detail, checked, action}], drawn next to `anchor`. */
export function openMenu(anchor, items) {
  if (isMenuOpen() && opener === anchor) return closeMenu();
  opener = anchor;
  before = document.activeElement;
  menu.replaceChildren(...items.map(({ label, detail, checked, action }) =>
    el("button", {
      type: "button",
      role: checked === undefined ? "menuitem" : "menuitemradio",
      "aria-checked": checked === undefined ? undefined : String(checked),
      // After a click, typing continues where it was. After a key press, the button keeps the focus.
      onclick: (event) => (closeMenu(event.detail ? before : opener), action()),
    }, label, detail ? el("small", {}, detail) : null)));
  menu.hidden = false;
  const box = anchor.getBoundingClientRect();
  const below = box.bottom + 4 + menu.offsetHeight < innerHeight;
  menu.style.top = `${below ? box.bottom + 4 : box.top - 4 - menu.offsetHeight}px`;
  menu.style.left = `${Math.max(8, Math.min(box.left, innerWidth - menu.offsetWidth - 8))}px`;
  (menu.querySelector("[aria-checked=true]") ?? menu.firstElementChild).focus();
}

function closeMenu(focus = opener) {
  if (menu.hidden) return;
  menu.hidden = true;
  focus?.focus();
}

document.addEventListener("pointerdown", (event) => {
  if (!menu.contains(event.target) && !opener?.contains(event.target)) menu.hidden = true;
});

menu.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    event.stopPropagation();
    return closeMenu();
  }
  const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
  if (!step) return;
  event.preventDefault();
  const items = [...menu.children];
  items.at((items.indexOf(document.activeElement) + step) % items.length).focus();
});

/** Show something to read, with one thing to do about it. */
export function tell({ label, body, confirm, action }) {
  const dialog = $("dialog");
  const done = (run) => () => (dialog.close(), run?.());
  dialog.replaceChildren(
    el("section", { "aria-label": label }, el("h2", {}, label), ...body,
      el("div", { class: "actions" },
        el("button", { type: "button", class: "button", onclick: done() }, "Close"),
        confirm ? el("button", { type: "button", class: "button primary", onclick: done(action) }, confirm) : null)));
  dialog.showModal();
}

/** Ask for one line of text. Resolves to it, or null when cancelled. */
export function ask({ label, detail = [], placeholder, confirm, secret = false }) {
  const dialog = $("dialog");
  const input = el("input", {
    id: "answer", placeholder, type: secret ? "password" : "text",
    autocomplete: "off", spellcheck: "false", required: true,
  });
  dialog.replaceChildren(
    el("form", { method: "dialog" },
      el("label", { for: "answer" }, label),
      detail.length ? el("p", {}, ...detail) : null,
      input,
      el("div", { class: "actions" },
        el("button", { type: "button", class: "button", onclick: () => dialog.close("") }, "Cancel"),
        el("button", { class: "button primary", value: "ok" }, confirm))));
  dialog.returnValue = "";
  dialog.showModal();
  input.focus();
  return new Promise((resolve) => {
    const finish = () => resolve(dialog.returnValue === "ok" ? input.value.trim() || null : null);
    dialog.addEventListener("close", finish, { once: true });
  });
}
