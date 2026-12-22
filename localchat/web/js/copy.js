/**
 * Copying that pastes well everywhere. Documents and mail get formatted text;
 * plain boxes (Messages, terminals, spreadsheets) get clean text without
 * Markdown symbols. Selecting and pressing ⌘C goes through the same code.
 */

import { el, icon } from "./dom.js";
import { isNative, writeClipboard } from "./native.js";

/** Copy drawn Markdown: one or more `.prose` nodes. */
export async function copyFormatted(nodes) {
  const root = el("div", {}, ...nodes.map((node) => node.cloneNode(true)));
  const { html, text } = portable(root);
  await writeClipboard(html, text);
}

export function copyButton(copy, label = "Copy") {
  const button = el("button", { type: "button", class: "text-button copy" }, icon("copy"), label);
  const show = (name, text) => button.replaceChildren(icon(name), text);
  button.addEventListener("click", async () => {
    try {
      await copy(button);
      show("check", "Copied");
    } catch {
      show("close", "Couldn’t copy");
    }
    setTimeout(() => show("copy", label), 1200);
  });
  return button;
}

/** Without this, ⌘C would carry the app's colours and fonts into your document. */
document.addEventListener("copy", (event) => {
  const selection = getSelection();
  if (selection.isCollapsed || !selection.rangeCount) return;
  const range = selection.getRangeAt(0);
  const start = range.commonAncestorContainer;
  const around = start.nodeType === Node.TEXT_NODE ? start.parentElement : start;
  if (!around.closest("#thread")) return;
  event.preventDefault();
  const drawn = around.closest(".prose") || [...around.querySelectorAll(".prose")].some((prose) => range.intersectsNode(prose));
  if (!drawn || around.closest("pre")) {
    return event.clipboardData.setData("text/plain", selection.toString());
  }
  const { html, text } = portable(el("div", {}, withSurroundings(range, around)));
  event.clipboardData.setData("text/html", html);
  event.clipboardData.setData("text/plain", text);
  if (isNative) setTimeout(() => writeClipboard(html, text)); // After WebKit has written its own version.
});

/** Several bullets or rows need their list or table around them. A few words from one do not. */
function withSurroundings(range, around) {
  let content = range.cloneContents();
  for (let node = around; node.matches("ul, ol, table, thead, tbody, tr"); node = node.parentElement) {
    const copy = node.cloneNode();
    if (node.matches("ol")) copy.start = node.start + [...node.children].findIndex((item) => range.intersectsNode(item));
    copy.append(content);
    content = copy;
  }
  return content;
}

/** Strip everything that only makes sense in this app. Changes `root`. */
function portable(root) {
  root.querySelectorAll("button, svg, .code header, .actions, .step, .plan").forEach((node) => node.remove());
  root.querySelectorAll("pre code").forEach((code) => (code.textContent = code.textContent));
  root.querySelectorAll("*").forEach((node) => {
    for (const { name } of [...node.attributes]) if (name !== "href" && name !== "start") node.removeAttribute(name);
  });
  return { html: root.innerHTML, text: toText(root) };
}

/** Readable plain text: bullets, numbers, untouched code, tab-separated tables. */
export const toText = (root) => blocks(root).join("\n\n");

const isBlock = (node) => /^(ARTICLE|BLOCKQUOTE|DIV|H[1-6]|HR|LI|OL|P|PRE|SECTION|TABLE|UL)$/.test(node.nodeName);

/** The paragraphs, lists, tables and code inside `node`, each as one string. */
function blocks(node) {
  const found = [];
  let line = "";
  const endLine = () => {
    line = line.replace(/ *\n */g, "\n").trim();
    if (line) found.push(line);
    line = "";
  };
  for (const child of node.childNodes) {
    if (!isBlock(child)) {
      line += inline(child);
      continue;
    }
    endLine();
    if (child.nodeName === "PRE") found.push(child.textContent.trimEnd());
    else if (child.nodeName === "TABLE") found.push(table(child));
    else if (/^[OU]L$/.test(child.nodeName)) found.push(list(child));
    else found.push(...blocks(child));
  }
  endLine();
  return found;
}

function inline(node) {
  if (node.nodeName === "BR") return "\n";
  if (node.nodeType === Node.TEXT_NODE) return node.textContent.replace(/\s+/g, " ");
  const text = [...node.childNodes].map(inline).join("");
  const url = node.nodeName === "A" && node.getAttribute("href");
  return !url || url.replace(/^(https?:\/\/|mailto:)/, "") === text.replace(/^https?:\/\//, "") ? text : `${text} (${url})`;
}

function list(node) {
  let number = Number(node.getAttribute("start") ?? 1);
  return [...node.children].map((item) => {
    const marker = node.nodeName === "OL" ? `${number++}. ` : "• ";
    return marker + blocks(item).join("\n").replaceAll("\n", "\n    ");
  }).join("\n");
}

const table = (node) => [...node.querySelectorAll("tr")]
  .map((row) => [...row.children].map((cell) => blocks(cell).join(" ")).join("\t")).join("\n");
