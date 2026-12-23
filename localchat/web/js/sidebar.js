/**
 * The chat list: grouped by day, searchable, with live activity.
 *
 * ⌘-click and ⇧-click pick several chats to archive or delete together. The
 * shelf is the other list: archived chats, and deleted ones for 30 days.
 */

import { api } from "./api.js";
import { $, dress, el } from "./dom.js";
import { openMenu } from "./menu.js";

export class Sidebar {
  /** handlers: onOpen(id, found), and onArchive, onUnarchive, onDelete, onRestore, onErase(ids). */
  constructor(handlers) {
    this.handlers = handlers;
    this.chats = [];
    this.rows = new Map(); // Chat id → its row.
    this.active = {};
    this.selected = null;
    this.picked = new Set();
    this.onShelf = false;
    let timer;
    $("search").addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(() => this.refresh(), 120);
    });
    $("search").addEventListener("keydown", async (event) => {
      if (event.key === "Escape") this.clearSearch();
      if (event.key !== "Enter") return;
      const [first] = await this.find(); // The list on screen can still be the one for fewer letters.
      if (first && !first.deleted) this.open(first);
    });
    $("chats").addEventListener("keydown", (event) => this.onKey(event));
    $("shelf").addEventListener("click", () => this.showShelf(!this.onShelf));
  }

  get query() {
    return $("search").value.trim();
  }

  clearSearch() {
    $("search").value = "";
    this.refresh();
  }

  showShelf(shown) {
    this.onShelf = shown;
    $("search").value = "";
    this.picked.clear();
    $("chats").scrollTop = 0;
    return this.refresh();
  }

  /** The chats that belong in the list now. */
  async find() {
    const shelf = this.onShelf && !this.query;
    return (await (shelf ? api.shelf() : api.chats(this.query))).chats;
  }

  async refresh() {
    const request = (this.request = {});
    const chats = await this.find();
    if (request !== this.request) return; // A newer answer is on its way.
    this.chats = chats;
    const listed = new Set(chats.map(({ id }) => id));
    this.picked = new Set([...this.picked].filter((id) => listed.has(id)));
    this.draw();
  }

  /** Whether a chat is listed by name. The shelf and search results are not the full list. */
  knows(id) {
    return this.onShelf || Boolean(this.query)
      || this.chats.some((chat) => chat.id === id && chat.title !== "New chat");
  }

  update({ selected = this.selected, active = this.active }) {
    const before = this.active;
    const changed = Object.keys({ ...before, ...active }).filter((id) => before[id] !== active[id]);
    if (selected !== this.selected) changed.push(this.selected, selected);
    this.selected = selected;
    this.active = active;
    this.redraw(changed);
  }

  /** Only these rows: with a thousand chats, drawing the whole list is slow. */
  redraw(ids) {
    for (const id of new Set(ids)) {
      const old = this.rows.get(id);
      if (!old) continue;
      const row = this.row(this.chats.find((chat) => chat.id === id));
      old.replaceWith(row);
      this.rows.set(id, row);
    }
  }

  // -- Picking several --------------------------------------------------------

  pick(id, range) {
    const ids = this.chats.map((chat) => chat.id);
    const from = ids.indexOf(this.lastPicked ?? this.selected);
    if (range && from >= 0) {
      const [start, end] = [from, ids.indexOf(id)].sort((a, b) => a - b);
      ids.slice(start, end + 1).forEach((other) => this.picked.add(other));
    } else if (!this.picked.delete(id)) {
      this.picked.add(id);
    }
    this.lastPicked = id;
    this.draw();
    this.rows.get(id).firstElementChild.focus(); // So that Backspace and Escape work.
  }

  unpick() {
    const before = [...this.picked];
    this.picked.clear();
    this.lastPicked = null;
    this.redraw(before);
    this.drawPicked();
  }

  onKey(event) {
    if (event.key === "Escape" && this.picked.size) {
      event.stopPropagation();
      this.unpick();
    }
    if (event.key === "Backspace" && this.picked.size) this.act("onDelete", [...this.picked]);
  }

  act(name, ids) {
    this.unpick();
    this.handlers[name](ids);
  }

  /** What can be done with these chats, as [icon, label, handler]. */
  actions(chats) {
    if (chats.every((chat) => chat.deleted)) return [["restore", "Restore", "onRestore"], ["trash", "Delete now", "onErase"]];
    const archived = chats.every((chat) => chat.archived);
    const move = archived ? ["restore", "Move to chats", "onUnarchive"] : ["archive", "Archive", "onArchive"];
    return [move, ["trash", "Delete", "onDelete"]];
  }

  // -- Drawing ----------------------------------------------------------------

  draw() {
    const list = [];
    let group = "";
    this.rows = new Map();
    for (const chat of this.chats) {
      const label = this.groupOf(chat);
      if (label !== group) list.push(el("h2", {}, (group = label)));
      this.rows.set(chat.id, this.row(chat));
      list.push(this.rows.get(chat.id));
    }
    if (!list.length) list.push(el("p", {}, this.emptyText()));
    $("chats").replaceChildren(...list);
    this.drawPicked();
    $("shelf").textContent = this.onShelf ? "‹ Back to chats" : "Archived and deleted";
  }

  groupOf({ updated, deleted }) {
    if (this.query) return "";
    if (this.onShelf) return deleted ? "Deleted, kept for 30 days" : "Archived";
    return ageGroup(updated);
  }

  emptyText() {
    if (this.query) return "No matches.";
    return this.onShelf ? "Archived and recently deleted chats are kept here." : "Your chats will appear here.";
  }

  drawPicked() {
    const chats = this.chats.filter(({ id }) => this.picked.has(id));
    $("picked").hidden = !chats.length;
    if (!chats.length) return;
    $("picked").replaceChildren(
      el("span", {}, chats.length === 1 ? "1 chat" : `${chats.length} chats`),
      ...this.actions(chats).map(([, label, name]) =>
        el("button", { type: "button", class: "text-button", onclick: () => this.act(name, chats.map(({ id }) => id)) }, label)));
  }

  /** A search result opens at the words that were found. */
  open({ id, message }) {
    this.unpick();
    this.handlers.onOpen(id, { message, words: this.query });
  }

  onClick(event, chat) {
    event.preventDefault();
    if (event.metaKey || event.shiftKey) this.pick(chat.id, event.shiftKey);
    else if (!chat.deleted) this.open(chat);
  }

  onContextMenu(event, chat) {
    event.preventDefault();
    const several = this.picked.has(chat.id);
    const chats = several ? this.chats.filter(({ id }) => this.picked.has(id)) : [chat];
    openMenu(event.currentTarget, this.actions(chats).map(([, label, name]) => ({
      label: chats.length > 1 ? `${label} (${chats.length})` : label,
      action: () => this.act(name, chats.map(({ id }) => id)),
    })));
  }

  row(chat) {
    const { id, title, snippet, archived, deleted } = chat;
    const current = id === this.selected;
    const detail = [this.query && archived && "Archived", snippet].filter(Boolean).join(" · ");
    const link = el("a", { href: `#${id}`, title, "aria-current": current && "page", "aria-disabled": deleted && "true" },
      el("span", {}, title), detail ? el("small", {}, detail) : null);
    link.addEventListener("click", (event) => this.onClick(event, chat));
    const buttons = this.actions([chat]).map(([icon, label, name]) => {
      const button = el("button", { type: "button", class: "icon-button", title: `${label}: “${title}”` });
      dress(button, icon);
      button.addEventListener("click", () => this.act(name, [id]));
      return button;
    });
    const activity = this.active[id];
    const classes = ["chat-row", current && "selected", this.picked.has(id) && "picked"].filter(Boolean).join(" ");
    const row = el("div", { class: classes }, link,
      activity ? el("span", {
        class: `activity ${activity}`,
        role: "img",
        "aria-label": activity === "waiting" ? "Needs your answer" : "Replying",
      }) : null,
      ...buttons);
    row.addEventListener("contextmenu", (event) => this.onContextMenu(event, chat));
    return row;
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
