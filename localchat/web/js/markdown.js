/**
 * Markdown that streams smoothly.
 *
 * While a reply grows, only its last block can still change. `Prose` freezes
 * every finished block and redraws just the tail, so the cost of a new word
 * does not depend on how long the reply already is.
 */

import { copyButton } from "./copy.js";
import { el } from "./dom.js";
import { fence, isProse } from "./fence.js";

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

const HIGHLIGHT_LIMIT = 30000;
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
  if (!window.hljs.getLanguage(language) || code.length > HIGHLIGHT_LIMIT) return "";
  return window.hljs.highlight(code, { language, ignoreIllegals: true }).value;
}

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
    if (!source.startsWith(this.source)) {
      this.frozen = 0;
      this.node.replaceChildren(this.tail);
    }
    this.source = source;
    this.freezeFinishedBlocks();
    const rest = source.slice(this.frozen);
    this.tail.innerHTML = markdown.render(final ? rest : completeInline(rest));
    decorate(this.tail);
  }

  freezeFinishedBlocks() {
    const rest = this.source.slice(this.frozen);
    const start = lastBlockStart(rest);
    if (!start) return;
    const block = el("div");
    block.innerHTML = markdown.render(rest.slice(0, start));
    decorate(block);
    this.tail.before(block);
    this.frozen += start;
  }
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
  if (markdown.parse(source, {}).some(({ meta }) => meta?.open)) return source; // Inside code.
  const cut = source.lastIndexOf("\n\n") + 1;
  let last = source.slice(cut);
  last = last.replace(/(^|\n)\|[^\n]*[^|\n]$/, "$1"); // A table row arrives whole or not at all.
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
    const copy = () => navigator.clipboard.writeText(code.textContent.replace(/\n$/, ""));
    const frame = el("div", { class: isProse(language) ? "code wraps" : "code" },
      el("header", {}, language, copyButton(copy)));
    pre.replaceWith(frame);
    frame.append(pre);
  }
}
