/** Draws messages. A live reply and a saved one go through the same code. */

import { copyButton, copyFormatted } from "./copy.js";
import { el, icon } from "./dom.js";
import { Prose } from "./markdown.js";
import { patch, setText } from "./patch.js";

/** These only move the checklist, which is drawn by itself. */
const SILENT_TOOLS = ["make_plan", "finish_step"];
const LONG_MESSAGE = 1200;
const LIVE_OUTPUT = 20000; // Characters, as on the server.
const TOOL_ICONS = {
  run_command: "terminal",
  web_search: "globe",
  read_page: "globe",
  search_github: "code",
  search_github_code: "code",
  read_github: "code",
  search_files: "search",
  edit_file: "edit",
  write_file: "edit",
  list_files: "folder",
};

export const textOf = (message) =>
  message.parts.filter((part) => part.type === "text").map((part) => part.text).join("\n\n");

export const imagesOf = (message) => message.parts.filter((part) => part.type === "image").map(({ id }) => id);

/**
 * Where the answer starts: after the last tool call, past any “I'll look at…”.
 * Ticking off the plan does not count, as that often comes after the answer.
 */
const answerStart = ({ parts }) => {
  const start = parts.findLastIndex((part) => part.type === "tool" && part.name !== "finish_step") + 1;
  return parts.slice(start).some((part) => part.type === "text") ? start : 0;
};

export function userMessage(message, { onEdit }) {
  const text = textOf(message);
  const images = message.parts.filter((part) => part.type === "image");
  const node = el("article", { class: "message user", "aria-label": "You", "data-id": message.id });
  if (images.length) {
    node.append(el("div", { class: "images" },
      ...images.map(({ id }) => el("img", { src: `/images/${id}`, alt: "Attached image" }))));
  }
  const actions = el("div", { class: "actions" });
  if (text) {
    const long = text.length > LONG_MESSAGE || text.split("\n").length > 14;
    const bubble = el("div", { class: long ? "bubble long" : "bubble" }, text);
    node.append(bubble);
    if (long) {
      const toggle = el("button", { type: "button", class: "text-button show-all" }, "Show all");
      toggle.addEventListener("click", () => {
        toggle.textContent = bubble.classList.toggle("long") ? "Show all" : "Show less";
      });
      node.append(toggle);
    }
    actions.append(copyButton(() => navigator.clipboard.writeText(text)));
  }
  actions.append(el("button", { type: "button", class: "text-button", onclick: () => onEdit(message) }, "Edit"));
  node.append(actions);
  return node;
}

/**
 * An assistant message that can grow. Feed it events while it is live, then
 * `finish` it; for a saved message, `finish` is called straight away.
 */
export class AssistantMessage {
  constructor(message, handlers) {
    this.message = message;
    this.handlers = handlers;
    this.views = [];
    this.body = el("div");
    this.footer = el("div", { class: "footer" });
    this.plan = el("div", { class: "plan", hidden: true });
    this.node = el("article", { class: "message assistant", "aria-label": "Reply", "data-id": message.id },
      this.plan, this.body, this.footer);
    this.dirty = new Set();
    this.drawPlan();
    message.parts.forEach((_, index) => this.draw(index));
  }

  apply(event) {
    const { parts, meta } = this.message;
    if (event.type === "status") return this.showStatus(event);
    if (event.type === "plan") {
      meta.plan = event.plan;
      return this.drawPlan();
    }
    if (event.type === "part") {
      parts[event.index] = event.part;
      this.footer.replaceChildren();
    } else if (event.type === "delta") {
      parts[event.index].text += event.text;
    } else if (event.type === "output") {
      const part = parts[event.index];
      part.result = (part.result + event.text).slice(-LIVE_OUTPUT);
    }
    this.schedule(event.index);
  }

  /** Many words can arrive between two frames; draw each part once per frame. */
  schedule(index) {
    if (!this.dirty.size) requestAnimationFrame(() => this.flush());
    this.dirty.add(index);
  }

  flush() {
    const indexes = [...this.dirty];
    this.dirty.clear();
    indexes.forEach((index) => this.draw(index));
  }

  draw(index) {
    const part = this.message.parts[index];
    if (!this.views[index]) {
      if (SILENT_TOOLS.includes(part.name)) return;
      const View = { text: TextView, thinking: ThinkingView, tool: ToolView }[part.type];
      this.views[index] = new View(this.handlers);
      this.body.append(this.views[index].node);
    }
    this.views[index].update(part, this.live);
  }

  /** The checklist stays in view at the top while its reply is on screen. */
  drawPlan() {
    const steps = this.message.meta.plan;
    this.plan.hidden = !steps || this.message.meta.carried_on; // Then the next part shows it.
    if (this.plan.hidden) return;
    // The model sometimes ticks steps out of order, so look after the last one it finished.
    const last = steps.findLastIndex((step) => step.done);
    const next = steps.findIndex((step, index) => index > last && !step.done);
    const current = this.live ? next : -1;
    const done = steps.filter((step) => step.done).length;
    const open = this.plan.firstElementChild?.open ?? true;
    patch(this.plan, el("div", {}, el("details", { open },
      el("summary", {},
        el("strong", { class: "when-open" }, "Plan"),
        el("strong", { class: "when-closed" }, steps[current]?.text ?? "Plan"),
        el("small", {}, `${done} of ${steps.length} done`)),
      el("ol", {}, ...steps.map((step, index) => {
        const state = step.done ? "done" : index === current ? "current" : "todo";
        return el("li", { class: state, "aria-current": state === "current" && "step" },
          state === "done" ? icon("check") : el("i"), step.text);
      })))));
  }

  get live() {
    return this.message.meta.status === "running";
  }

  showStatus({ text, progress }) {
    // Patched, as a new element would start its pulse again.
    patch(this.footer, el("div", {},
      el("div", { class: "status" }, el("span", { class: "name" }, text),
        typeof progress === "number" ? el("progress", { max: 1, value: progress }) : null)));
  }

  finish(message = this.message) {
    this.message = message;
    this.dirty.clear();
    this.drawPlan();
    message.parts.forEach((_, index) => this.draw(index));
    const { status, error, finish, carried_on } = message.meta;
    const retry = (label) =>
      el("button", { type: "button", class: "button", onclick: this.handlers.onRetry }, label);
    const more = () =>
      el("button", { type: "button", class: "button", onclick: this.handlers.onContinue }, "Continue");
    this.footer.replaceChildren();
    if (status === "error") {
      this.footer.append(el("div", { class: "outcome error", role: "alert" }, error, retry("Try again")));
    } else if (status === "stopped") {
      this.footer.append(el("div", { class: "outcome" }, "Stopped"));
    } else if (finish && finish !== "stop" && !carried_on) {
      const reason = finish === "stuck" ? "Paused, as it kept trying the same thing" : "Paused at the length limit";
      this.footer.append(el("div", { class: "outcome" }, reason, more()));
    }
    this.footer.append(this.actions());
  }

  actions() {
    const { speed, seconds } = this.message.meta;
    const stats = [seconds && duration(seconds), speed && `${Math.round(speed)} tokens/s`];
    return el("div", { class: "actions" },
      ...this.copyButtons(),
      el("button", { type: "button", class: "text-button retry", onclick: this.handlers.onRetry }, "Retry"),
      el("span", { class: "stats" }, stats.filter(Boolean).join(" · ")));
  }

  copyButtons() {
    const start = answerStart(this.message);
    const parts = this.message.parts.slice(start);
    if (!textOf({ parts })) return [];
    const nodes = this.views.slice(start).filter((view) => view instanceof TextView).map((view) => view.node);
    return [
      copyButton(() => copyFormatted(nodes)),
      copyButton(() => navigator.clipboard.writeText(textOf({ parts })), "Copy Markdown"),
    ];
  }
}

class TextView {
  constructor() {
    this.prose = new Prose();
    this.node = this.prose.node;
  }

  update(part, live) {
    this.prose.update(part.text, { final: !live });
  }
}

class ThinkingView {
  constructor() {
    this.name = el("span", { class: "name" });
    this.peek = el("span", { class: "peek" });
    this.body = el("div", { class: "body" });
    this.node = el("details", { class: "step thinking" },
      el("summary", {}, icon("think"), this.name, this.peek), this.body);
  }

  update(part, live) {
    const thinking = live && part.seconds === undefined;
    this.node.classList.toggle("live", thinking);
    this.name.textContent = thinking ? "Thinking" : `Thought for ${duration(part.seconds ?? 0)}`;
    this.peek.textContent = thinking ? latestThought(part.text) : "";
    setText(this.body, part.text);
  }
}

/** The newest complete sentence, so the one-line peek is always readable. */
function latestThought(text) {
  const sentences = text.replace(/[*#`]/g, "").match(/[^.!?\n]+[.!?\n]+(?=\s|$)/g);
  return (sentences?.at(-1) ?? text).trim();
}

class ToolView {
  constructor(handlers) {
    this.handlers = handlers;
    this.node = el("div", { class: "step" });
  }

  update(part) {
    const { status, result } = part;
    if (status !== this.status) {
      this.status = status;
      this.node.replaceChildren(status === "waiting" ? this.approval(part) : this.record(part));
    }
    if (this.output && this.output.textContent !== result) {
      const atEnd = this.output.scrollHeight - this.output.scrollTop - this.output.clientHeight < 30;
      setText(this.output, result);
      if (atEnd && status === "running") this.output.scrollTop = this.output.scrollHeight;
    }
    if (this.name) this.name.textContent = part.title;
  }

  record(part) {
    const { status, name, detail, seconds } = part;
    const note = { denied: "Not allowed", stopped: "Stopped", error: "Failed" }[status];
    this.name = el("span", { class: "name" });
    this.output = el("pre", { class: "output" });
    const time = seconds >= 1 ? duration(seconds) : "";
    const open = this.node.firstElementChild?.open; // It stays folded, or as you left it.
    return el("details", { class: `step ${status === "running" ? "live" : status}`, open },
      el("summary", {}, icon(TOOL_ICONS[name] ?? "file"), this.name,
        el("small", {}, [note, time].filter(Boolean).join(" · "))),
      el("div", { class: "body" }, detail ? preview(part) : null, this.output));
  }

  approval(part) {
    this.name = this.output = null;
    const { onDecide } = this.handlers;
    const command = part.name === "run_command";
    const yes = { run_command: "Run", read_page: "Open" }[part.name] ?? "Save";
    const choice = (label, style, ...decision) =>
      el("button", { type: "button", class: style, onclick: () => onDecide(part.id, ...decision) }, label);
    return el("div", { class: "approval", role: "group", "aria-label": "Permission needed" },
      el("strong", {}, command ? "Run this command?" : `${part.title}?`),
      preview(part),
      el("div", { class: "choices" },
        choice(yes, "button primary allow", true),
        choice("Don’t allow", "button deny", false),
        choice("Allow everything in this chat", "text-button", true, true)));
  }
}

/** What a tool will do or did: a command, or a coloured diff. */
function preview({ name, detail }) {
  if (name === "run_command") return el("pre", { class: "output" }, detail);
  const kinds = { "+": "added", "-": "removed", "@": "hunk" };
  return el("pre", { class: "output diff" },
    ...detail.split("\n").map((line) => el("span", { class: kinds[line[0]] }, line)));
}

function duration(seconds) {
  if (seconds < 10) return `${Number(seconds).toFixed(1)}s`;
  if (seconds < 60) return `${Math.round(seconds)}s`;
  return `${Math.floor(seconds / 60)}m ${Math.round(seconds % 60)}s`;
}
