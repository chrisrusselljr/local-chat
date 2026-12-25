/** The message box: drafts, images, and the options for the current chat. */

import { api } from "./api.js";
import { $, dress, el, icon } from "./dom.js";
import { openMenu } from "./menu.js";
import { chooseFolder } from "./native.js";

const MAX_IMAGE_SIDE = 1600;
const EFFORT = {
  off: ["Fast", "Answers straight away"],
  brief: ["Balanced", "Thinks for a second or two first"],
  deep: ["Deep", "Thinks for longer, for hard problems"],
};
const TOO_SOON = 400; // ms. A Return this soon was meant for something else.
const drafts = {
  get: (id) => localStorage.getItem(`draft:${id}`) ?? "",
  set: (id, text) => text ? localStorage.setItem(`draft:${id}`, text) : localStorage.removeItem(`draft:${id}`),
};

export class Composer {
  constructor({ onSend, onHurry, onAllow, onFinishDictation, onStop, onOptions, onError, onEditLast }) {
    Object.assign(this, { onSend, onStop, onOptions, onError });
    this.images = [];
    this.uploading = 0;
    this.options = {};
    this.busy = false;
    this.suggestion = ""; // What you may want to write next, shown in the empty box.
    this.prompt = $("prompt");

    dress($("attach"), "image");
    $("composer").addEventListener("submit", (event) => {
      event.preventDefault();
      this.submit();
    });
    this.prompt.addEventListener("input", () => this.changed());
    this.prompt.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        if (onFinishDictation()) return;
        const first = event.metaKey || event.ctrlKey;
        if (!this.empty) this.submit(first);
        else if (first) onHurry();
        else if (event.repeat) return;
        else if (!this.offer) onAllow();
        else if (Date.now() - this.suggestedAt > TOO_SOON) this.submit();
      } else if ((event.key === "Tab" || event.key === "ArrowRight") && !event.shiftKey && this.offer) {
        event.preventDefault();
        this.write(this.offer);
      } else if (event.key === "ArrowUp" && this.empty) {
        event.preventDefault();
        onEditLast();
      }
    });

    $("attach").addEventListener("click", () => $("file").click());
    $("file").addEventListener("change", () => {
      this.addFiles($("file").files);
      $("file").value = "";
    });
    this.prompt.addEventListener("paste", (event) => {
      const { files } = event.clipboardData;
      if (!files.length) return;
      event.preventDefault();
      this.addFiles(files);
    });
    this.acceptDrops();

    $("folder").addEventListener("click", () => {
      if (!this.options.folder) return this.pickFolder();
      openMenu($("folder"), [
        { label: "Use another folder…", action: () => this.pickFolder() },
        { label: "Stop using this folder", action: () => onOptions({ folder: "", auto: false }) },
      ]);
    });
    for (const name of ["web", "auto"]) {
      $(name).addEventListener("click", () => onOptions({ [name]: !this.options[name] }));
    }
    $("effort").addEventListener("click", () => openMenu($("effort"),
      Object.entries(EFFORT).map(([value, [label, detail]]) => ({
        label, detail,
        checked: value === (this.options.thinking ?? "off"),
        action: () => onOptions({ thinking: value }),
      }))));
  }

  get empty() {
    return !this.prompt.value.trim() && !this.images.length;
  }

  /** The suggestion, while it is what the box shows. Only then can a key send it. */
  get offer() {
    const shows = !this.prompt.value && !this.images.length && !this.replacing && !this.listening;
    return shows ? this.suggestion : "";
  }

  /** Switch to a chat: its draft, its options. */
  open(id, options) {
    this.id = id;
    this.replacing = null;
    this.images = [];
    this.prompt.value = drafts.get(id);
    this.suggest("");
    this.setOptions(options);
    this.drawImages();
    this.changed();
  }

  setOptions(options) {
    this.options = options;
    const folder = options.folder?.split("/").pop();
    chip("folder", "folder", folder || "Folder", Boolean(folder),
      folder ? `Working in ${options.folder}` : "Read and change files in a folder");
    chip("auto", "hand", options.auto ? "Doesn’t ask" : "Asks first", Boolean(options.auto),
      options.auto ? "Edits and commands run without asking. Click to be asked first."
        : "You approve every edit and command. Click to allow everything in this chat.");
    $("auto").hidden = !folder;
    chip("web", "globe", "Web", Boolean(options.web), "Search the web and GitHub. Only the searches leave this Mac.");
    const [effort, detail] = EFFORT[options.thinking ?? "off"];
    chip("effort", "gauge", effort, null, `Effort: ${detail.toLowerCase()}`);
    this.drawHint();
  }

  setBusy(busy) {
    this.busy = busy;
    if (busy) this.suggest("");
    this.drawSend();
  }

  /** Offer a next message, or none. Typing hides it, and an empty box shows it again. */
  suggest(text) {
    this.suggestion = text;
    this.suggestedAt = Date.now();
    this.drawHint();
    this.drawSend();
  }

  listen(listening) {
    this.listening = listening;
    this.drawHint();
  }

  drawHint() {
    this.prompt.placeholder = this.listening ? "Listening…" : this.offer || "Ask anything";
    $("composer").classList.toggle("suggests", Boolean(this.offer));
    $("keys").textContent = this.options.auto ? "⇥ use" : "↩ send  ⇥ edit";
    this.fit();
  }

  async pickFolder() {
    const folder = await chooseFolder();
    if (folder) this.onOptions({ folder });
    this.prompt.focus();
  }

  /** Replace the text, and nothing else. */
  write(text) {
    this.prompt.value = text;
    this.prompt.scrollTop = this.prompt.scrollHeight;
    this.changed();
  }

  /** Text for a chat you have left, to find when you return. */
  keep(id, text) {
    drafts.set(id, [drafts.get(id), text].filter(Boolean).join("\n\n"));
  }

  /** Put text back for editing. `replacing` is the message it will replace. */
  edit(text, images = [], replacing = null) {
    this.prompt.value = text;
    this.images = images.map((id) => ({ id, url: `/images/${id}` }));
    this.replacing = replacing;
    this.drawImages();
    this.changed();
    this.prompt.focus();
  }

  /** With `first`, it does not wait for the reply in progress. */
  submit(first = false) {
    if (this.busy && this.empty) return this.onStop();
    if (this.uploading) return;
    if (this.empty) {
      if (!this.offer) return;
      this.write(this.offer);
      if (this.options.auto) return; // Nothing would ask you before it acts, so read it first.
    }
    const message = { text: this.prompt.value.trim(), images: this.images.map(({ id }) => id) };
    if (this.replacing) message.replace = this.replacing;
    this.edit("");
    this.suggest("");
    this.onSend(message, first);
  }

  changed() {
    drafts.set(this.id, this.prompt.value);
    this.drawHint();
    this.drawSend();
  }

  /** As tall as what is in it, suggestion included. */
  fit() {
    const box = $("composer"); // Keeps its size while measuring, so the chat above stays put.
    box.style.minHeight = `${box.offsetHeight}px`;
    this.prompt.style.height = "auto";
    this.prompt.style.height = `${this.prompt.scrollHeight}px`;
    box.style.minHeight = "";
  }

  drawSend() {
    const send = $("send");
    const stops = this.busy && this.empty;
    send.disabled = this.empty && !this.busy && !this.offer;
    send.title = stops ? "Stop (Esc)" : this.busy ? "Send after this reply (↩), or now (⌘↩)" : "Send (↩)";
    send.toggleAttribute("data-stops", stops);
    dress(send, stops ? "stop" : "arrowUp");
    // ⌘↩ sends what is in the box. When that is empty, it sends the first message waiting.
    $("dock").classList.toggle("interrupts", this.busy && !this.empty);
  }

  // -- Images ---------------------------------------------------------------

  async addFiles(files) {
    const images = [...files].filter((file) => file.type.startsWith("image/"));
    if (images.length < files.length) this.onError("Only images can be attached. Paste text, or choose a folder.");
    const chat = this.id;
    this.uploading += 1;
    for (const file of images) {
      try {
        const image = await prepareImage(file);
        const { id } = await api.upload(image.type, image.data);
        if (this.id !== chat) break; // You went to another chat, where it does not belong.
        this.images.push({ id, url: `/images/${id}` });
        this.drawImages();
      } catch (error) {
        this.onError(error.message);
      }
    }
    this.uploading -= 1;
    this.changed();
    this.prompt.focus();
  }

  drawImages() {
    $("attachments").replaceChildren(...this.images.map((image) => {
      const remove = el("button", { type: "button", title: "Remove image" });
      dress(remove, "close");
      remove.addEventListener("click", () => {
        this.images = this.images.filter((other) => other !== image);
        this.drawImages();
        this.changed();
      });
      return el("div", { class: "attachment" }, el("img", { src: image.url, alt: "Image to send" }), remove);
    }));
  }

  acceptDrops() {
    const highlight = (on) => $("composer").classList.toggle("dropping", on);
    document.addEventListener("dragover", (event) => {
      event.preventDefault();
      highlight(event.dataTransfer.types.includes("Files"));
    });
    document.addEventListener("dragleave", (event) => event.relatedTarget || highlight(false));
    document.addEventListener("drop", (event) => {
      event.preventDefault();
      highlight(false);
      if (event.dataTransfer.files.length) this.addFiles(event.dataTransfer.files);
    });
  }
}

export function chip(id, iconName, label, pressed, title) {
  const button = $(id);
  button.replaceChildren(icon(iconName), el("span", {}, label));
  if (pressed !== null) button.setAttribute("aria-pressed", pressed);
  button.setAttribute("aria-label", `${label}. ${title}`);
  button.title = title;
}

/** Shrink big pictures: the model sees about 1,000 tokens of detail either way. */
async function prepareImage(file) {
  const bitmap = await createImageBitmap(file).catch(() => {
    throw new Error(`${file.name || "That image"} could not be read.`);
  });
  const scale = Math.min(1, MAX_IMAGE_SIDE / Math.max(bitmap.width, bitmap.height));
  const canvas = el("canvas", {
    width: Math.round(bitmap.width * scale),
    height: Math.round(bitmap.height * scale),
  });
  canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  const type = file.type === "image/jpeg" ? "image/jpeg" : "image/png";
  return { type, data: canvas.toDataURL(type, 0.9).split(",")[1] };
}
