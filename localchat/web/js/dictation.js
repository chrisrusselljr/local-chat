/**
 * Dictation: your words appear in the message box as you speak. When you stop, the
 * model rewords them into a clearer message. You can always go back to your own
 * words, and nothing is sent until you send it.
 */

import { api } from "./api.js";
import { $, dress } from "./dom.js";
import { openMenu } from "./menu.js";
import { dictation } from "./native.js";

const rewords = {
  get: () => localStorage.getItem("reword") !== "no",
  set: (on) => localStorage.setItem("reword", on ? "yes" : "no"),
};

export class Dictation {
  /** `chat()` is the open chat or null. `notify(text, label, action)` offers a way back. */
  constructor({ composer, chat, notify, warn }) {
    Object.assign(this, { composer, chat, notify, warn });
    this.state = "off"; // off, listening, or rewording
    dress($("mic"), "mic");
    $("mic").hidden = !dictation;
    $("mic").addEventListener("click", () => this.toggle());
    $("mic").addEventListener("contextmenu", (event) => {
      event.preventDefault();
      openMenu($("mic"), [
        { label: "Reword what I say", detail: "Clearer for the model", checked: rewords.get(), action: () => rewords.set(true) },
        { label: "Keep my exact words", checked: !rewords.get(), action: () => rewords.set(false) },
      ]);
    });
  }

  get listening() {
    return this.state === "listening";
  }

  toggle() {
    if (this.listening) return dictation?.stop();
    if (this.state !== "off") return;
    this.before = this.composer.prompt.value.trimEnd();
    this.show("listening");
    dictation?.start(this.terms());
  }

  /** You went to another chat. */
  cancel() {
    if (this.listening) dictation?.stop();
    this.show("off");
  }

  /** Names from this chat that speech recognition would not know. */
  terms() {
    const text = (this.chat()?.messages ?? []).slice(-12)
      .flatMap(({ parts }) => parts.map((part) => part.text ?? "")).join(" ");
    const unusual = text.match(/\b(?:[A-Z]\w*[A-Z0-9]\w*|[a-z]+[A-Z]\w*|\w+[_.]\w+)\b/g) ?? [];
    return [...new Set(unusual)].slice(-100);
  }

  /** Called by the Mac app with everything said so far. */
  heard({ text, done, problem }) {
    if (!this.listening) return;
    if (text) this.fill(text);
    if (!done) return;
    this.show("off");
    if (problem) return this.warn(problem);
    if (text && rewords.get()) this.reword(text);
  }

  async reword(words) {
    this.show("rewording");
    const shown = this.composer.prompt.value;
    try {
      const { text } = await api.reword(this.chat()?.id ?? "", words);
      if (this.composer.prompt.value !== shown || text === words) return; // You went on typing.
      this.fill(text);
      this.notify("Reworded to be clearer.", "Use my words", () => this.fill(words));
    } catch {
      // Your own words are still there, and good enough to send.
    } finally {
      this.show("off");
    }
  }

  fill(text) {
    this.composer.write([this.before, text].filter(Boolean).join(" "));
  }

  show(state) {
    this.state = state;
    $("composer").dataset.dictation = state;
    $("mic").setAttribute("aria-pressed", String(this.listening));
    $("mic").title = this.listening ? "Stop dictating (⌘D)" : "Dictate (⌘D). Right-click for options";
    $("prompt").placeholder = this.listening ? "Listening…" : "Ask anything";
  }
}
