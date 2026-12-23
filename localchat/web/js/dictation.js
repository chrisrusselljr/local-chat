/**
 * Dictation: your words appear in the message box as you speak. When you stop, the
 * model rewords them into a clearer message. You can always go back to your own
 * words, and nothing is sent until you send it.
 */

import { api } from "./api.js";
import { $, dress } from "./dom.js";
import { openMenu } from "./menu.js";
import { dictation } from "./native.js";
import { markQuestions } from "./question.js";

const rewords = {
  get: () => localStorage.getItem("reword") !== "no",
  set: (on) => localStorage.setItem("reword", on ? "yes" : "no"),
};

export class Dictation {
  /** `chat()` is the open chat or null. `notify(text, label, action)` offers a way back. */
  constructor({ composer, chat, notify, warn }) {
    Object.assign(this, { composer, chat, notify, warn });
    this.state = "off"; // off, listening, or rewording
    this.session = ""; // Names one dictation, so that nothing late from another gets in.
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

  /** Start, or stop and reword. Returns the session. */
  toggle() {
    if (this.listening) return dictation?.stop(this.session);
    this.session = crypto.randomUUID();
    this.before = this.composer.prompt.value.trimEnd();
    this.shown = this.composer.prompt.value;
    this.show("listening");
    dictation?.start(this.session, this.terms());
    return this.session;
  }

  /** Leave the message box as it is, and ignore whatever still arrives. */
  cancel() {
    if (this.listening) dictation?.stop(this.session);
    this.session = "";
    this.show("off");
  }

  /** Return ends a dictation. While it is being reworded, it sends your own words. */
  finish() {
    if (this.listening) return this.toggle(), true;
    this.cancel();
    return false;
  }

  /** You typed since the last words were filled in, and that counts for more. */
  get edited() {
    return this.composer.prompt.value !== this.shown;
  }

  /** Names from this chat that speech recognition would not know. */
  terms() {
    const text = (this.chat()?.messages ?? []).slice(-12)
      .flatMap(({ parts }) => parts.map((part) => part.text ?? "")).join(" ");
    const unusual = text.match(/\b(?:[A-Z]\w*[A-Z0-9]\w*|[a-z]+[A-Z]\w*|\w+[_.]\w+)\b/g) ?? [];
    return [...new Set(unusual)].slice(-100);
  }

  /** Called by the Mac app with everything said so far. */
  heard({ session, text, done, problem }) {
    if (!this.listening || session !== this.session) return;
    if (this.edited) return this.cancel();
    const words = done ? markQuestions(text) : text;
    if (words) this.fill(words);
    if (!done) return;
    this.show("off");
    if (problem) return this.warn(problem);
    if (words && rewords.get()) this.reword(words);
  }

  async reword(words) {
    const { session } = this;
    this.show("rewording");
    // If it fails, your own words are still there, and good enough to send.
    const { text } = await api.reword(this.chat()?.id ?? "", words).catch(() => ({ text: words }));
    if (session !== this.session) return;
    this.show("off");
    if (this.edited || text === words) return;
    this.fill(text);
    this.notify("Reworded to be clearer.", "Use my words", () => this.fill(words));
  }

  fill(text) {
    this.composer.write([this.before, text].filter(Boolean).join(" "));
    this.shown = this.composer.prompt.value;
  }

  show(state) {
    this.state = state;
    $("composer").dataset.dictation = state;
    $("mic").setAttribute("aria-pressed", String(this.listening));
    $("mic").title = this.listening ? "Stop dictating (⌘D)" : "Dictate (⌘D). Right-click for options";
    this.composer.listen(this.listening);
  }
}
