/** Wires everything together: which chat is open, what it is doing, shortcuts. */

import { api, watch } from "./api.js";
import { chip, Composer } from "./composer.js";
import { Dictation } from "./dictation.js";
import { $, dress, el, icon } from "./dom.js";
import { ask, isMenuOpen, openMenu, tell } from "./menu.js";
import { AssistantMessage, imagesOf, textOf, userMessage } from "./messages.js";
import { mark, unmark } from "./find.js";
import { ModelPicker } from "./models.js";
import { appVersion, checkForUpdates, getAttention, newerVersion, saveFile } from "./native.js";
import { Follower, places } from "./scroll.js";
import { Sidebar } from "./sidebar.js";

const PAGE = 40; // Messages drawn at once; earlier ones load as you scroll up.
const NEW = "new";
const SLOW = 5; // Tokens a second. Slower than most people read.
const READ_AHEAD_AFTER = 700; // ms in a chat before the model reads it: not while you browse.
const narrow = matchMedia("(max-width: 720px)");

let chat = null; // The open chat, or null for a new one that is not saved yet.
let live = null; // The reply being streamed into the open chat.
let stopWatching = () => {};
let firstShown = 0;
let readAhead;
let model = { state: "starting" };
let hasSearchKey = true; // Until told otherwise.
let shared = false; // Whether AI apps may use every chat.
let problem = ""; // Why models cannot run on this Mac.
let download = null; // The model being downloaded, if any.

const remembered = {
  get: () => ({ web: true, thinking: model.small ? "off" : "brief", ...JSON.parse(localStorage.getItem("options") ?? "{}") }),
  // Permission to act without asking is never carried over to a new chat.
  set: ({ auto, ...options }) => localStorage.setItem("options", JSON.stringify(options)),
};

const suggests = {
  get: () => localStorage.getItem("suggest") !== "no",
  set: (on) => localStorage.setItem("suggest", on ? "yes" : "no"),
};
const suggestions = new Map(); // Reply id → what you may write next.

const follower = new Follower($("scroller"), $("thread"), {
  onChange: (following) => ($("to-bottom").hidden = following),
  onRest: (place) => chat && places.set(chat.id, place),
});

const sidebar = new Sidebar({
  onOpen: (id, found) => open(id, { found: found.message && found }),
  onArchive: guard(archive),
  onUnarchive: guard((ids) => archive(ids, false)),
  onDelete: guard(remove),
  onRestore: guard(restore),
  onErase: erase,
});

const composer = new Composer({
  onSend: guard(send),
  onHurry: guard(async () => {
    const item = live && chat.queue.find(({ hurry }) => !hurry);
    if (item) await hurry(item);
  }),
  onAllow: () => live?.node.querySelector(".allow")?.click(),
  onFinishDictation: () => dictation.finish(),
  onStop: guard(() => api.stop(chat.id)),
  onOptions: guard(setOptions),
  onError: (text) => warn(text),
  onEditLast: () => {
    const last = chat?.messages.findLast((message) => message.role === "user");
    if (last && !live) editMessage(last);
  },
});

const dictation = new Dictation({ composer, chat: () => chat, notify, warn: (text) => warn(text) });

const handlers = {
  onEdit: editMessage,
  onRetry: guard(retry),
  onContinue: guard(() => send({ text: "Continue", images: [] })),
  onDecide: guard(async (callId, allow, always) => {
    const { id } = chat;
    if (always) await setOptions({ auto: true });
    await api.decide(id, callId, allow);
    composer.prompt.focus();
  }),
};

/** The model leaves memory when idle. The first words you type bring it back. */
let lastTyped = 0;
$("prompt").addEventListener("input", () => {
  if (!live && Date.now() - lastTyped > 60_000) haveItRead(true);
  lastTyped = Date.now();
});

// -- Opening chats ----------------------------------------------------------

let opening = 0; // Counts up, so that a slow chat does not replace one opened later.
let leaving = 0; // The turn of a chat you clicked that has not arrived yet.

/** With `found`, a search result, go to the words in it. */
async function open(id, { found, again = false } = {}) {
  if (id && id === chat?.id && !found && !again) return composer.prompt.focus();
  if ($("title").isContentEditable) $("title").blur(); // Saves the name you were typing.
  follower.rest(); // Keep the place in the chat being left.
  if (!again) dictation.cancel();
  const turn = ++opening;
  leaving = again ? 0 : turn;
  let next = null;
  if (id) {
    try {
      next = await api.chat(id);
    } catch (error) {
      if (turn === opening) {
        leaving = 0;
        if (live && !again) await reopen(); // It may have moved on meanwhile.
        warn(error.message);
      }
      return sidebar.refresh();
    }
  }
  if (turn !== opening) return;
  leaving = 0;
  const watched = again && live ? chat.messages.at(-1).id : null;
  stopWatching();
  live = null;
  chat = next;
  localStorage.setItem("open", id ?? "");
  hideNotice();
  const options = chat?.options ?? remembered.get();
  if (again) composer.setOptions(options); // Images and the cursor stay where they are.
  else composer.open(id ?? NEW, options);
  drawThread(found?.message);
  if (found) showFound(found);
  sidebar.update({ selected: id });
  if (!again) {
    if (narrow.matches) showSidebar(false);
    composer.prompt.focus();
  }
  offerNext();
  readAheadSoon();
  const ended = !live && watched && chat.messages.find((message) => message.id === watched);
  if (ended) afterReply(ended); // It was done before the page could follow it.
}

function readAheadSoon() {
  clearTimeout(readAhead);
  readAhead = setTimeout(() => !live && haveItRead(false), READ_AHEAD_AFTER);
}

/** The chat on screen, or for a new one the instructions that every chat starts with. */
function haveItRead(typing) {
  if (model.state === "missing") return;
  (chat ? api.readAhead(chat.id, typing) : api.readAhead(NEW, typing, composer.options)).catch(() => {});
}

/** Draws the end of the chat, and as far back as `reach` or your last place in it. */
function drawThread(reach) {
  const messages = chat?.messages ?? [];
  const place = chat && places.get(chat.id);
  const target = messages.findIndex(({ id }) => id === (reach ?? place?.id));
  firstShown = Math.max(0, messages.length - PAGE);
  if (target >= 0) firstShown = Math.max(0, Math.min(firstShown, target - PAGE / 4));
  unmark();
  shown.clear();
  $("thread").replaceChildren(...messages.slice(firstShown).map(drawMessage));
  drawEarlierButton();
  $("welcome").hidden = messages.length > 0;
  drawHeader();
  setLive(messages.at(-1)?.meta.status === "running" ? shown.get(messages.at(-1).id) : null);
  if (!place || !follower.goTo(place)) follower.toBottom();
  if (live) follow();
  else handBack();
}

function showFound({ message, words }) {
  const node = $("thread").querySelector(`[data-id="${message}"]`);
  if (node.querySelector(".bubble.long")) node.querySelector(".show-all").click();
  const { top } = mark(node, words) ?? node.getBoundingClientRect();
  follower.moveTo(top - $("scroller").clientHeight / 3);
}

const shown = new Map(); // Message id → its AssistantMessage.

function drawMessage(message) {
  if (message.role === "user") return userMessage(message, handlers);
  const view = new AssistantMessage(message, handlers);
  shown.set(message.id, view);
  if (message.meta.status !== "running") view.finish();
  return view.node;
}

function drawEarlierButton() {
  if (!firstShown) return;
  const button = el("button", { type: "button", id: "earlier", class: "text-button" }, "Show earlier messages");
  button.addEventListener("click", showEarlier);
  $("thread").prepend(button);
}

function showEarlier() {
  const { scrollHeight, scrollTop } = $("scroller");
  const from = Math.max(0, firstShown - PAGE);
  $("earlier").remove();
  $("thread").prepend(...chat.messages.slice(from, firstShown).map(drawMessage));
  firstShown = from;
  drawEarlierButton();
  $("scroller").scrollTop = scrollTop + $("scroller").scrollHeight - scrollHeight;
}

$("scroller").addEventListener("scroll", () => {
  if ($("scroller").scrollTop < 300 && !follower.following && $("earlier")) showEarlier();
}, { passive: true });

function drawHeader() {
  const title = chat?.title ?? "New chat";
  $("title").textContent = title;
  document.title = title;
  $("chat-menu").hidden = !chat;
  drawContext();
}

function drawContext() {
  const used = chat?.messages.findLast((message) => message.meta.context)?.meta.context ?? 0;
  const percent = Math.min(100, Math.round((used / (model.context || 65536)) * 100));
  $("context").hidden = percent < 10;
  $("context").style.setProperty("--used", percent);
  $("context").title = `${percent}% of the model’s memory for this chat is in use. Older messages are summarised when it fills up.`;
  $("context").setAttribute("aria-label", $("context").title);
}

// -- Sending ----------------------------------------------------------------

let line = Promise.resolve();

/** One at a time, so that messages sent quickly arrive in the order you sent them. */
function inTurn(work) {
  const result = line.then(work);
  line = result.catch(() => {});
  return result;
}

/** While a reply is being written, a message waits its turn, or goes `first`. */
function send(message, first = false) {
  hideNotice();
  dictation.cancel();
  const [here, turn] = [chat, opening]; // You may go to another chat while this waits.
  return inTurn(() => deliver(message, first, here, turn));
}

async function deliver(message, first, here, turn) {
  if (turn === opening) here ??= chat; // The message before this one made the chat.
  const last = chat?.messages.at(-1)?.id;
  let sent, reply, queue;
  try {
    if (!here) {
      here = { ...(await api.createChat(composer.options)), messages: [] };
      if (turn === opening) {
        chat = here;
        localStorage.setItem("open", chat.id);
        composer.open(chat.id, chat.options);
        sidebar.selected = chat.id;
      }
    }
    const when = first ? "first" : "next";
    ({ message: sent, reply, queue } = await api.send(here.id, { ...message, when }));
  } catch (error) { // Nothing you wrote is lost.
    if (chat === here) {
      const text = [composer.prompt.value, message.text].filter(Boolean).join("\n\n");
      composer.edit(text, [...composer.images.map(({ id }) => id), ...message.images], message.replace);
    }
    else composer.keep(here?.id ?? NEW, message.text);
    throw error;
  }
  if (chat !== here) return catchUp(here);
  if (queue && live && chat.messages.at(-1).id === last) {
    chat.queue = queue;
    return drawQueue();
  }
  if (queue || live) return reopen(); // The reply ended just as you sent this.
  if (message.replace) dropFrom(message.replace);
  addMessage(sent);
  addMessage(reply);
  $("welcome").hidden = true;
  begin(reply);
}

async function retry() {
  if (live || !chat) return;
  hideNotice();
  const here = chat;
  const { reply } = await api.retry(here.id);
  if (chat !== here) return catchUp(here);
  const last = chat.messages.at(-1);
  if (last.role === "assistant") dropFrom(last.id);
  addMessage(reply);
  begin(reply);
}

/** Something changed in `here`, which is no longer what the page shows. */
function catchUp(here) {
  return chat?.id === here.id ? reopen() : sidebar.refresh();
}

function begin(reply) {
  setLive(shown.get(reply.id));
  follower.toBottom();
  follow();
  sidebar.refresh();
  refreshState(); // Marks the chat as replying, so its end is noticed from anywhere.
}

function addMessage(message) {
  chat.messages.push(message);
  $("thread").append(drawMessage(message));
}

function dropFrom(id) {
  const index = chat.messages.findIndex((message) => message.id === id);
  const extra = chat.messages.length - index;
  chat.messages.length = index;
  [...$("thread").children].slice(-extra).forEach((node) => node.remove());
}

function editMessage(message) {
  if (live) return notify("Stop the reply before editing.");
  composer.edit(textOf(message), imagesOf(message), message.id);
  const later = chat.messages.length - 1 - chat.messages.indexOf(message);
  if (later > 1) notify("Sending this edit replaces everything after that message.", "Cancel", () => composer.edit(""));
}

// -- Following a reply --------------------------------------------------------

function setLive(view) {
  live = view ?? null;
  composer.setBusy(Boolean(live));
  drawQueue();
}

function follow() {
  const id = chat.id;
  const onEvent = (event) => {
    if (event.type === "snapshot") {
      showTitle(event.title);
      return resume(event.message);
    }
    if (event.type === "title") return showTitle(event.title);
    if (event.type === "done") return finish(event);
    live.apply(event);
    if (event.part?.status === "waiting") getAttention();
  };
  stopWatching = watch(id, onEvent, () => chat?.id === id && reopen());
}

/** Catch up with the chat on screen, unless you are on your way to another. */
const reopen = () => leaving || open(chat.id, { again: true });

function showTitle(title) {
  if (title === chat.title) return;
  chat.title = title;
  drawHeader();
  sidebar.refresh();
}

/** Start again from everything so far; what is on screen may be behind. */
function resume(message) {
  if (message.id !== chat.messages.at(-1).id) return reopen(); // It has moved on to the next.
  const view = new AssistantMessage(message, handlers);
  live.node.replaceWith(view.node);
  shown.set(message.id, view);
  chat.messages[chat.messages.length - 1] = message;
  setLive(view);
}

function finish({ message, next }) {
  chat.messages[chat.messages.length - 1] = message;
  live.finish(message);
  if (next) return carryOn(next);
  setLive(null);
  drawContext();
  handBack();
  afterReply(message);
}

function afterReply(message) {
  getAttention();
  refreshState();
  explainSlowness(message.meta.speed);
  offerSearchKey(message);
  suggestNext(message);
}

/** Guess your next message while the model still has the chat in mind. */
async function suggestNext({ id, meta }) {
  if (meta.finish !== "stop" || !suggests.get() || !composer.empty) return;
  const { text } = await api.suggest(chat.id).catch(() => ({ text: "" }));
  suggestions.set(id, text);
  offerNext();
}

/** It belongs to one reply, so it is still there when you come back to the chat. */
function offerNext() {
  if (!live) composer.suggest((suggests.get() && suggestions.get(chat?.messages.at(-1)?.id)) || "");
}

/** Once per model: it is the model that is too heavy for this Mac, and there is a way out. */
function explainSlowness(speed) {
  if (!speed || speed >= SLOW || localStorage.getItem("slow") === model.name) return;
  localStorage.setItem("slow", model.name);
  notify(`${model.name} is heavy for this Mac, so replies are slow. A smaller model will be quicker.`, "Choose one", guard(addModel));
}

/** The app has already started on the next message in the queue, or on several, or it
 * carries on with a long reply. */
function carryOn({ earlier, message, reply, queue }) {
  chat.queue = queue;
  [...earlier, message].filter(Boolean).forEach(addMessage);
  addMessage(reply);
  setLive(shown.get(reply.id));
  follow();
}

/** The reply was stopped or failed, so give back what was waiting for it. */
async function handBack() {
  if (!chat?.queue.length) return;
  const here = chat;
  const taken = await each(here.queue, ({ id }) => api.unqueue(here.id, id));
  const waiting = taken.map(({ item }) => item).filter(Boolean); // The rest is being answered.
  here.queue = [];
  const text = waiting.map(textOf).filter(Boolean).join("\n\n");
  if (chat !== here) return composer.keep(here.id, text);
  drawQueue();
  if (waiting.length < taken.length) reopen();
  if (!waiting.length) return;
  const images = [...waiting.flatMap(imagesOf), ...composer.images.map(({ id }) => id)];
  composer.edit([text, composer.prompt.value].filter(Boolean).join("\n\n"), images);
}

/** Answer a queued message now. */
async function hurry(item) {
  const here = chat;
  item.hurry = true;
  const { reply } = await inTurn(() => api.sendFirst(here.id, item.id)).catch((error) => {
    item.hurry = false;
    throw error;
  });
  if (reply) catchUp(here); // The reply had just ended, so this one began by itself.
}

function drawQueue() {
  $("queue").replaceChildren(...(chat?.queue ?? []).map((item, index) => {
    const button = (name, title, action) => {
      const node = el("button", { type: "button", class: "icon-button", title, onclick: guard(action) });
      dress(node, name);
      return node;
    };
    const now = button("arrowUp", "Send now, instead of waiting", () => hurry(item));
    if (!index) now.prepend("Send now", el("kbd", {}, "⌘↩"));
    return el("div", { class: "queued" },
      el("span", {}, `${index ? "Then" : "Next"}: ${textOf(item) || "Image"}`),
      now,
      button("close", "Don’t send", async () => {
        const here = chat;
        await api.unqueue(here.id, item.id);
        here.queue = here.queue.filter(({ id }) => id !== item.id);
        drawQueue();
      }));
  }));
}

// -- Chat options and actions -------------------------------------------------

async function setOptions(changes) {
  let options = { ...composer.options, ...changes };
  const here = chat;
  if (here) {
    ({ options } = await api.updateChat(here.id, { options: changes }));
    here.options = options;
    if (chat !== here) return;
  }
  remembered.set(options);
  composer.setOptions(options);
}

const each = (ids, action) => Promise.all(ids.map(action));
const count = (ids) => (ids.length === 1 ? "Chat" : `${ids.length} chats`);

async function archive(ids, archived = true) {
  await each(ids, (id) => api.updateChat(id, { archived }));
  await putAway(ids, archived);
  toast(archived ? `${count(ids)} archived` : `${count(ids)} moved back`, "Undo", async () => {
    await each(ids, (id) => api.updateChat(id, { archived: !archived }));
    await sidebar.refresh();
  });
}

async function remove(ids) {
  await each(ids, api.deleteChat);
  await putAway(ids);
  toast(`${count(ids)} deleted`, "Undo", () => restore(ids));
}

async function restore(ids) {
  await each(ids, api.restoreChat);
  await sidebar.refresh();
  if (ids.length === 1) await open(ids[0]);
}

function erase(ids) {
  tell({
    label: ids.length === 1 ? "Delete this chat for good?" : `Delete ${ids.length} chats for good?`,
    body: [el("p", {}, "This cannot be undone.")],
    confirm: "Delete now",
    action: guard(async () => {
      await each(ids, api.eraseChat);
      await sidebar.refresh();
    }),
  });
}

/** These chats left the list, so do not keep one of them open. */
async function putAway(ids, gone = true) {
  if (chat && ids.includes(chat.id)) {
    if (gone) await open(null);
    else chat.archived = null;
  }
  await sidebar.refresh();
}

function rename() {
  const title = $("title");
  const here = chat;
  title.contentEditable = "true";
  title.focus();
  getSelection().selectAllChildren(title);
  const finishRename = async () => {
    title.contentEditable = "false";
    title.removeEventListener("keydown", onKey);
    const text = title.textContent.trim();
    if (text && text !== here.title) {
      ({ title: here.title } = await api.updateChat(here.id, { title: text }));
      sidebar.refresh();
    }
    drawHeader();
  };
  const onKey = (event) => {
    if (event.key !== "Enter" && event.key !== "Escape") return;
    event.preventDefault();
    event.stopPropagation();
    if (event.key === "Escape") title.textContent = here.title;
    title.blur();
  };
  title.addEventListener("keydown", onKey);
  title.addEventListener("blur", guard(finishRename), { once: true });
}

/** What you most likely want from the last reply: its last code block, or all of it. */
function copyLast() {
  const reply = $("thread").querySelector(".assistant:last-child");
  const button = [...(reply?.querySelectorAll(".code .copy") ?? [])].at(-1) ?? reply?.querySelector(".actions .copy:nth-of-type(2)");
  if (!button) return;
  button.click();
  toast(button.closest(".code") ? "Copied the last code block" : "Copied the reply as Markdown");
}

function transcript() {
  const names = { user: "You", assistant: "Local Chat" };
  const body = chat.messages.map((message) => `## ${names[message.role]}\n\n${textOf(message)}`);
  return [`# ${chat.title}`, ...body].join("\n\n") + "\n";
}

/** Let AI apps connected to Local Chat use every chat, or only those they started. */
async function share(all) {
  await api.shareWithAgents(all);
  shared = all;
}

function openChatMenu() {
  const item = (label, action) => ({ label, action: guard(action) });
  openMenu($("chat-menu"), [
    item("Rename", rename),
    item("Copy as Markdown", () => navigator.clipboard.writeText(transcript()).then(() => toast("Copied"))),
    item("Export…", () => saveFile(`${chat.title.replace(/[/:]/g, "-")}.md`, transcript())),
    chat.archived ? item("Move to chats", () => archive([chat.id], false)) : item("Archive", () => archive([chat.id])),
    item("Delete", () => remove([chat.id])),
    item(suggests.get() ? "Stop suggesting messages" : "Suggest what to write next", () => {
      suggests.set(!suggests.get());
      offerNext();
    }),
    item(shared ? "Keep my chats from AI apps" : "Let AI apps use all my chats", async () => {
      await share(!shared);
      if (shared) notify("AI apps you connected can now read and use all your chats.", "Undo", guard(() => share(false)));
      else toast("AI apps only see chats they started");
    }),
  ]);
}

async function addSearchKey() {
  const key = await ask({
    label: "Better web search",
    detail: ["Tavily gives you 1,000 free searches a month, no card needed. ",
      el("a", { href: "https://app.tavily.com", target: "_blank" }, "Get a key"),
      ", then paste it here. It is kept only on this Mac."],
    placeholder: "tvly-…",
    confirm: "Save",
    secret: true,
  });
  if (!key) return;
  await api.saveSearchKey(key);
  hideNotice();
  toast("Web search is ready");
}

// -- Messages to the user -----------------------------------------------------

/** Wrap an async action so a failure is shown instead of lost. */
function guard(action) {
  return async (...args) => {
    try {
      return await action(...args);
    } catch (error) {
      warn(error.message);
    }
  };
}

const warn = (...args) => {
  notify(...args);
  $("notice").classList.add("problem");
};

function notify(text, label = "Dismiss", action = () => {}) {
  const button = el("button", { type: "button", class: "text-button" }, label);
  button.addEventListener("click", () => (hideNotice(), action()));
  $("notice").replaceChildren(el("span", {}, text), button);
  $("notice").classList.remove("problem");
  $("notice").hidden = false;
}

function hideNotice() {
  $("notice").hidden = true;
}

let toastTimer;
function toast(text, label, action) {
  const button = label && el("button", { type: "button" }, label);
  button?.addEventListener("click", () => {
    $("toast").hidden = true;
    guard(action)();
  });
  $("toast").replaceChildren(text, button ?? "");
  $("toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($("toast").hidden = true), label ? 7000 : 1800);
}

// -- Model status -------------------------------------------------------------

async function refreshState() {
  let state;
  try {
    state = await api.state();
  } catch (error) {
    state = { model: { state: "error", detail: error.message }, active: {} };
  }
  const ended = Object.keys(sidebar.active).some((id) => !state.active[id]); // It may have a title now.
  const unknown = Object.keys(state.active).some((id) => !sidebar.knows(id)); // New, or started by Claude.
  sidebar.update({ active: state.active });
  if (ended || unknown) sidebar.refresh();
  hasSearchKey = state.search;
  shared = state.agents;
  problem = state.problem;
  const before = model.state;
  if (JSON.stringify(state.model) !== JSON.stringify(model)) {
    if (state.model.state === "ready" && model.state !== "ready") {
      hideNotice(); // Its problem is solved.
      readAheadSoon();
    }
    model = state.model;
    drawModel();
    if (!chat && !localStorage.getItem("options")) composer.setOptions(remembered.get()); // A small model starts on Fast.
  }
  const arrived = download && download.state !== "done" && state.download?.state === "done";
  download = state.download ?? null;
  if (arrived) useDownload(before);
  picker?.update(download, problem);
  drawSetup();
}

/** Once only, after a search. */
function offerSearchKey({ parts }) {
  const searched = parts.some((part) => part.name === "web_search");
  if (!searched || hasSearchKey || !$("notice").hidden || localStorage.getItem("search-offered")) return;
  localStorage.setItem("search-offered", "yes");
  notify("Web search is basic until you add a free key.", "Add key", guard(addSearchKey));
}

function drawModel() {
  const { state, name, detail } = model;
  const title = { starting: "Loading…", ready: "Runs on this Mac. Click to switch." }[state] ?? detail;
  chip("model", "chip", state === "missing" ? "No model" : name, null, title);
  $("model").dataset.state = state;
  $("attach").disabled = state === "ready" && !model.vision;
  $("attach").title = $("attach").disabled ? `${name} cannot see images` : "Add an image";
  if (state === "missing" && $("welcome").hidden) notify(detail, "Add a model", guard(addModel));
  drawSetup();
  if (state === "error") {
    warn(detail, "Retry", async () => {
      await api.restartModel();
      refreshState();
    });
  }
  drawContext();
}

async function openModelMenu() {
  const { models } = await api.models();
  openMenu($("model"), [
    ...models.map(({ id, name, detail, chosen }) => ({
      label: name, detail, checked: chosen,
      action: guard(async () => {
        if (chosen) return;
        await api.switchModel(id);
        await refreshState();
      }),
    })),
    { label: download && download.state !== "done" ? "Show the download…" : "Add a model…", action: guard(addModel) },
  ]);
}

let picker; // The one in the open dialog, if any.
const pickerEvents = {
  onError: (error) => warn(error.message),
  onChange: (changed) => {
    download = changed;
    drawModel();
    keepCurrent(); // Now, not at the next slow look.
  },
};

function addModel() {
  const root = el("div", { class: "picker" });
  picker = new ModelPicker(root, pickerEvents);
  picker.update(download, problem);
  tell({ label: "Add a model", body: [root] });
}

/** The model is here. Without one, or with one that does not start, use it at once. */
function useDownload(before) {
  if ($("dialog").open && picker) $("dialog").close();
  const { id, name } = download;
  const use = guard(async () => {
    await api.switchModel(id);
    await refreshState();
  });
  if (before === "error") use();
  else if (before === "ready") toast(`${name} is ready`, "Use it", use);
}

/** Poll quickly while something is changing, slowly otherwise. */
let nextLook;
async function keepCurrent() {
  clearTimeout(nextLook);
  await refreshState();
  const lively = model.state === "starting" || download?.state === "downloading" || Object.keys(sidebar.active).length;
  clearTimeout(nextLook);
  nextLook = setTimeout(keepCurrent, document.hidden ? 5000 : lively ? 700 : 3000);
}

// -- Welcome, shortcuts, start-up ----------------------------------------------

const setup = new ModelPicker($("setup"), pickerEvents);

/** Without a model, the welcome page is where you get one. */
function drawSetup() {
  const missing = model.state === "missing";
  $("setup").hidden = $("maker").hidden = !missing;
  $("starters").hidden = missing;
  $("welcome-title").textContent = missing ? "Welcome to Local Chat" : "What are you working on?";
  $("welcome-text").textContent = missing
    ? "Download a model once, and it runs on this Mac: free, private and offline."
    : "Everything runs on this Mac. Only web and GitHub searches leave it.";
  if (missing) setup.update(download, problem);
  const waiting = $("composer").hidden;
  $("composer").hidden = missing && !$("welcome").hidden; // One thing to do.
  if (waiting && !$("composer").hidden) composer.prompt.focus();
}

function drawWelcome() {
  const starter = (iconName, title, detail, action) =>
    el("li", {}, el("button", { type: "button", onclick: action }, icon(iconName),
      el("div", {}, title, " ", el("span", {}, detail))));
  $("starters").append(
    starter("folder", "Open a folder", "to read, edit and run a project", () => composer.pickFolder()),
    starter("image", "Add an image", "to ask about a screenshot or photo", () =>
      $("attach").disabled ? notify($("attach").title) : $("file").click()),
    starter("code", "Find what already exists", "on GitHub and the web", guard(async () => {
      await setOptions({ web: true });
      composer.edit("Find the best public GitHub projects for ");
    })));
}

function showSidebar(shown) {
  document.body.classList.toggle("no-sidebar", !shown);
}

function toggleSidebar() {
  const shown = document.body.classList.contains("no-sidebar");
  showSidebar(shown);
  if (!narrow.matches) localStorage.setItem("sidebar", shown ? "shown" : "hidden");
}

const restoreSidebar = () => showSidebar(!narrow.matches && localStorage.getItem("sidebar") !== "hidden");
narrow.addEventListener("change", restoreSidebar);

const shortcuts = {
  "meta+n": () => open(null),
  "meta+k": () => {
    showSidebar(true);
    $("search").select();
  },
  "ctrl+meta+s": toggleSidebar,
  "meta+d": () => dictation.toggle(),
  "meta+shift+c": copyLast,
  "ctrl+meta+a": () => chat && guard(archive)([chat.id]),
  Escape: () => {
    if (dictation.state !== "off") dictation.finish();
    else if (sidebar.picked.size) sidebar.unpick();
    else if (live) composer.onStop();
  },
};

document.addEventListener("keydown", (event) => {
  const { ctrlKey, metaKey, shiftKey, key } = event;
  const keys = [ctrlKey && "ctrl", metaKey && "meta", metaKey && shiftKey && "shift", metaKey ? key.toLowerCase() : key].filter(Boolean).join("+");
  if (!shortcuts[keys] || event.isComposing) return;
  if (keys === "Escape" && (isMenuOpen() || $("dialog").open || document.activeElement === $("search"))) return;
  event.preventDefault();
  shortcuts[keys]();
});

for (const [id, name, action] of [
  ["hide-sidebar", "sidebar", toggleSidebar],
  ["show-sidebar", "sidebar", toggleSidebar],
  ["new-chat", "compose", () => open(null)],
  ["chat-menu", "more", openChatMenu],
  ["to-bottom", "arrowDown", () => follower.toBottom()],
]) {
  dress($(id), name);
  $(id).addEventListener("click", action);
}
$("model").addEventListener("click", guard(openModelMenu));
$("title").addEventListener("dblclick", () => chat && rename());

/** A quiet line in the sidebar when there is a newer version. */
async function lookForUpdate() {
  const version = await newerVersion();
  $("update").hidden = !version;
  $("update").textContent = version ? `Local Chat ${version} is available` : "";
}
for (const id of ["update", "version"]) $(id).addEventListener("click", checkForUpdates);
appVersion().then((version) => {
  $("version").hidden = !version;
  $("version").textContent = version ?? "";
});
setInterval(lookForUpdate, 60 * 60 * 1000);
lookForUpdate();

/** What the Mac app's menus call. */
window.localChat = {
  newChat: shortcuts["meta+n"],
  search: shortcuts["meta+k"],
  toggleSidebar,
  lookForUpdate,
  addSearchKey: guard(addSearchKey),
  dictate: () => dictation.toggle(),
  heard: (words) => dictation.heard(words),
  isReplying: async () => Object.keys((await api.state()).active).length > 0,
};

restoreSidebar();
drawWelcome();
await sidebar.refresh();
const last = localStorage.getItem("open");
if (last) await open(last);
if (!chat) await open(null);
keepCurrent();
