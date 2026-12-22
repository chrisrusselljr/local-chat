/** The chat list: grouped by day, searchable, with live activity. */

import { api } from "./api.js";
import { $, dress, el } from "./dom.js";

export class Sidebar {
  constructor({ onOpen, onDelete }) {
    this.handlers = { onOpen, onDelete };
    this.chats = [];
    this.active = {};
    this.selected = null;
    let timer;
    $("search").addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(() => this.refresh(), 120);
    });
    $("search").addEventListener("keydown", (event) => {
      if (event.key === "Escape") this.clearSearch();
      if (event.key === "Enter" && this.chats[0]) this.open(this.chats[0]);
    });
  }

  get query() {
    return $("search").value.trim();
  }

  clearSearch() {
    $("search").value = "";
    this.refresh();
  }

  async refresh() {
    const request = (this.request = {});
    const { chats } = await api.chats(this.query);
    if (request !== this.request) return; // A newer answer is on its way.
    this.chats = chats;
    this.draw();
  }

  /** Whether a chat is listed by name. During a search the list is not complete. */
  knows(id) {
    return Boolean(this.query) || this.chats.some((chat) => chat.id === id && chat.title !== "New chat");
  }

  update({ selected = this.selected, active = this.active }) {
    const changed = selected !== this.selected || JSON.stringify(active) !== JSON.stringify(this.active);
    this.selected = selected;
    this.active = active;
    if (changed) this.draw();
  }

  draw() {
    const rows = [];
    let group = "";
    for (const chat of this.chats) {
      const label = this.query ? "" : ageGroup(chat.updated);
      if (label !== group) rows.push(el("h2", {}, (group = label)));
      rows.push(this.row(chat));
    }
    if (!rows.length) rows.push(el("p", {}, this.query ? "No matches." : "Your chats will appear here."));
    $("chats").replaceChildren(...rows);
  }

  /** A search result opens at the words that were found. */
  open({ id, message }) {
    this.handlers.onOpen(id, { message, words: this.query });
  }

  row(chat) {
    const { id, title, snippet } = chat;
    const current = id === this.selected;
    const remove = el("button", { type: "button", class: "icon-button", title: `Delete “${title}”` });
    dress(remove, "trash");
    remove.addEventListener("click", () => this.handlers.onDelete(id));
    const link = el("a", { href: `#${id}`, title, "aria-current": current && "page" },
      el("span", {}, title), snippet ? el("small", {}, snippet) : null);
    link.addEventListener("click", (event) => {
      event.preventDefault();
      this.open(chat);
    });
    const activity = this.active[id];
    return el("div", { class: current ? "chat-row selected" : "chat-row" }, link,
      activity ? el("span", {
        class: `activity ${activity}`,
        role: "img",
        "aria-label": activity === "waiting" ? "Needs your answer" : "Replying",
      }) : null,
      remove);
  }
}

function ageGroup(timestamp) {
  const midnight = new Date().setHours(0, 0, 0, 0);
  const days = Math.ceil((midnight - timestamp * 1000) / 86400000);
  if (days <= 0) return "Today";
  if (days === 1) return "Yesterday";
  if (days <= 7) return "Last 7 days";
  if (days <= 30) return "Last 30 days";
  return "Older";
}
