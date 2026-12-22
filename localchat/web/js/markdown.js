/**
 * Markdown that streams smoothly.
 *
 * While a reply grows, only its last block can still change. `Prose` freezes
 * every finished block and patches just the tail, so the cost of a new word
 * does not depend on how long the reply already is, and nothing you are
 * selecting or scrolling is replaced under your hands.
 */

import { copyButton } from "./copy.js";
import { el } from "./dom.js";
import { fence, isProse } from "./fence.js";
import { patch } from "./patch.js";

// Line breaks are kept, as models mean them: sign-offs, addresses, verse.
const markdown = window.markdownit({ html: false, breaks: true, linkify: true, highlight });
markdown.block.ruler.at("fence", fence, { alt: ["paragraph", "reference", "blockquote", "list"] });
markdown.linkify.set({ fuzzyLink: false, fuzzyEmail: false });
// Images in a reply would make the app fetch remote addresses. Show a link instead.
markdown.renderer.rules.image = (tokens, index) => {
  const { attrs, content } = tokens[index];
  const url = markdown.utils.escapeHtml(attrs.find(([name]) => name === "src")[1]);
  return `<a href="${url}">${markdown.utils.escapeHtml(content || url)}</a>`;
};

const HIGHLIGHT_LIMIT = 30000; // Characters in one stretch of code.
const REMEMBERED = 5000; // Stretches of code already coloured.
// Languages highlight.js left out of its common set, drawn like a close relative.
const RELATIVES = {
  bash: ["dockerfile", "docker", "fish", "powershell", "ps1", "nginx"],
  xml: ["vue", "svelte", "astro"],
  json: ["json5", "jsonl"],
  ini: ["env", "dotenv", "hcl", "terraform", "tf", "properties"],
  java: ["dart", "scala", "groovy", "gradle"],
  typescript: ["prisma", "proto", "protobuf"],
  ruby: ["elixir", "ex"],
};
for (const [languageName, names] of Object.entries(RELATIVES)) window.hljs.registerAliases(names, { languageName });

function highlight(code, language) {
  if (!window.hljs.getLanguage(language)) return "";
  const stretches = code.split(STRETCH);
  const growing = colour(stretches.pop(), language);
  return stretches.map((stretch) => remember(stretch, language)).join("") + growing;
}

/**
 * Code grows at its end, so stretches seen before are not coloured again. One ends
 * where an unindented line follows a gap, which is rarely inside a string or comment.
 */
const STRETCH = /(?<=\n\n)(?=[^\s])/;
const coloured = new Map();

function remember(code, language) {
  const key = `${language}\n${code}`;
  if (!coloured.has(key)) {
    if (coloured.size > REMEMBERED) coloured.clear();
    coloured.set(key, colour(code, language));
  }
  return coloured.get(key);
}

function colour(code, language) {
  if (code.length > HIGHLIGHT_LIMIT) return markdown.utils.escapeHtml(code);
  return window.hljs.highlight(code, { language, ignoreIllegals: true }).value;
}

const HALF_A_NUMBER = /(^|\n)[ \t]*\d{1,9}[.)]?[ \t]*$/; // It may become the next list item.
const LINK_ADDRESS = /^ {0,3}\[[^\]\n]+\]:/m; // “[1]: https://…”, used by links anywhere above it.

export class Prose {
  constructor() {
    this.node = el("div", { class: "prose" });
    this.source = "";
    this.frozen = 0; // Characters already drawn for good.
    this.tail = el("div");
    this.node.append(this.tail);
  }

  /** Show `source`. It must extend the previous one; otherwise redraw. */
  update(source, { final = false } = {}) {
    const whole = final && LINK_ADDRESS.test(source);
    if (whole || !source.startsWith(this.source)) {
      this.frozen = 0;
      this.tail = el("div");
      this.node.replaceChildren(this.tail);
    }
    this.source = source;
    const shown = final ? source : source.replace(HALF_A_NUMBER, "$1");
    if (!whole) this.freezeFinishedBlocks(shown);
    const rest = shown.slice(this.frozen);
    draw(this.tail, final ? rest : completeInline(rest), { final });
  }

  freezeFinishedBlocks(source) {
    const rest = source.slice(this.frozen);
    const start = lastBlockStart(rest);
    if (!start) return;
    draw(this.tail, rest.slice(0, start));
    this.tail = el("div");
    this.node.append(this.tail);
    this.frozen += start;
  }
}

function draw(node, source, env = {}) {
  const fresh = el("div");
  fresh.innerHTML = markdown.render(source, env);
  decorate(fresh);
  patch(node, fresh);
}

/** Offset of the last top-level block; everything before it is settled. */
function lastBlockStart(source) {
  const starts = markdown.parse(source, {})
    .filter((token) => token.level === 0 && token.map && token.nesting >= 0)
    .map((token) => token.map[0]);
  const line = starts.at(-1);
  if (!line) return 0;
  let offset = 0;
  for (let i = 0; i < line; i++) offset = source.indexOf("\n", offset) + 1;
  return offset;
}

/** Hide or close half-typed bold, code, links and table rows so raw symbols never flash by. */
function completeInline(source) {
  source = source.replace(/(^|\n)[ >\t]*(`{1,2}|~{1,2}|(`{3,}|~{3,})[^\n`]*)$/, "$1"); // A fence.
  if (markdown.parse(source, {}).some(({ meta }) => meta?.open)) return source; // Inside code.
  const cut = source.lastIndexOf("\n\n") + 1;
  let last = source.slice(cut);
  last = last.replace(/(^|\n)\|[^\n]*[^|\n]$/, "$1"); // A table row arrives whole or not at all.
  last = last.replace(/(^|\n)\|[^\n]*\|\n?$/, (row, start, at) => // Its heading waits for a second row.
    /(^|\n)\|[^\n]*$/.test(last.slice(0, at)) ? row : start);
  last = last.replace(/(^|\n)[ >\t]*(-+|=+)[ \t]*$/, "$1"); // A list item, not an underlined heading.
  last = last.replace(/!?\[([^\]\n]*)(\]\([^)\s]*)?$/, "$1");
  if ((last.match(/`/g) ?? []).length % 2) return source.slice(0, cut) + last + "`";
  last = last.replace(/(^|\s)(\*{1,3}|_{1,3}|~~)$/, "$1");
  if ((last.match(/\*\*/g) ?? []).length % 2) last = last.replace(/\*?$/, "") + "**";
  return source.slice(0, cut) + last;
}

function decorate(root) {
  for (const link of root.querySelectorAll("a")) {
    link.target = "_blank";
    link.rel = "noopener noreferrer";
  }
  for (const table of root.querySelectorAll("table")) {
    const frame = el("div", { class: "table" });
    table.replaceWith(frame);
    frame.append(table);
  }
  for (const pre of root.querySelectorAll("pre")) {
    const code = pre.firstElementChild;
    const language = /language-(\S+)/.exec(code.className)?.[1] ?? "";
    // No last line break: pasted into a terminal, it would run the command.
    const copy = (button) => navigator.clipboard.writeText(
      button.closest(".code").querySelector("pre").textContent.replace(/\n$/, ""));
    const frame = el("div", { class: isProse(language) ? "code wraps" : "code" },
      el("header", {}, language, copyButton(copy)));
    pre.replaceWith(frame);
    frame.append(pre);
  }
}
