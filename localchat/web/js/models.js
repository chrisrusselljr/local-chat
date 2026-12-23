/** Getting a model: one button for the one that suits this Mac, the rest behind a link. */

import { api } from "./api.js";
import { $, el } from "./dom.js";

const gigabytes = (bytes) => (bytes / 1e9).toFixed(1);

/** Whose terms you accept by downloading it. */
const terms = ({ license, page }) =>
  el("small", {}, "Licence: ", el("a", { href: page, target: "_blank" }, license ? license.replace("apache-2.0", "Apache 2.0") : "see its page"));

function timeLeft(seconds) {
  if (seconds < 60) return "less than a minute left";
  const minutes = Math.round(seconds / 60);
  return minutes < 90 ? `about ${minutes} min left` : `about ${Math.round(minutes / 60)} hours left`;
}

/** Draws itself in `root`, and follows the download that `update` tells it about. */
export class ModelPicker {
  constructor(root, { onError, onChange }) {
    Object.assign(this, { root, onError, onChange, drawn: "" });
  }

  /** Redraw only when the kind of thing to show changes, so nothing loses focus. */
  update(download, problem = "") {
    const busy = download && download.state !== "done";
    const kind = problem || (busy ? download.state + download.detail : "choose");
    if (kind !== this.drawn) {
      this.drawn = kind;
      if (problem) this.root.replaceChildren(el("p", { class: "problem", role: "alert" }, problem));
      else if (busy) this.drawProgress(download);
      else this.drawChoice().catch(this.onError);
    }
    if (busy && !problem) this.moveBar(download);
  }

  async drawChoice() {
    const { models } = await api.suggestedModels();
    if (this.drawn !== "choose") return; // A download has started meanwhile.
    const best = models.find((model) => model.best);
    const link = el("input", { placeholder: "Hugging Face link", "aria-label": "Hugging Face link", autocomplete: "off", spellcheck: "false" });
    const sizes = el("div", { class: "sizes" });
    this.root.replaceChildren(
      this.row(best, true),
      el("details", {},
        el("summary", {}, "Other models"),
        ...models.filter((model) => model !== best).map((model) => this.row(model)),
        el("form", { onsubmit: (event) => (event.preventDefault(), this.look(link.value, sizes)) },
          link, el("button", { class: "button" }, "Find")),
        sizes,
        el("p", {}, "Have a .gguf file already? Put it in the ",
          el("button", { type: "button", class: "text-button", onclick: () => api.showModelsFolder().catch(this.onError) }, "models folder"), ".")));
  }

  row(model, primary = false) {
    const { name, size, detail, link, fits, warning } = model;
    return el("div", { class: "model-row" },
      el("div", {}, el("strong", {}, name), el("small", {}, [primary && "Best for this Mac", size, detail].filter(Boolean).join(" · ")),
        terms(model),
        warning ? el("small", { class: "warning" }, warning) : null),
      el("button", { type: "button", class: primary ? "button primary" : "button", disabled: !fits && !primary, onclick: () => this.start(link) }, "Download"));
  }

  async look(link, sizes) {
    sizes.replaceChildren(el("p", {}, "Looking…"));
    try {
      const found = await api.modelSizes(link);
      const select = el("select", { "aria-label": "Size" }, ...found.sizes.map(({ label, size, usual, fits }) =>
        el("option", { value: label, selected: usual, disabled: !fits }, `${size} · ${label}${fits ? "" : " · too large for this Mac"}`)));
      sizes.replaceChildren(el("div", { class: "model-row" }, el("div", {}, el("strong", {}, found.name), terms(found), select),
        el("button", { type: "button", class: "button", onclick: () => this.start(link, select.value) }, "Download")));
    } catch (error) {
      sizes.replaceChildren(el("p", { class: "problem" }, error.message));
    }
  }

  async start(link, label) {
    const buttons = this.root.querySelectorAll("button:enabled");
    for (const button of buttons) button.disabled = true;
    try {
      const { download } = await api.download(link, label);
      this.update(download);
      this.onChange(download);
    } catch (error) {
      for (const button of buttons) button.disabled = false;
      this.onError(error);
    }
  }

  drawProgress({ name, state, detail }) {
    const stopped = state === "paused" || state === "failed";
    this.root.replaceChildren(
      el("div", { class: "model-row" },
        el("div", {}, el("strong", {}, name), el("small", { class: "amount" })),
        stopped ? el("button", { type: "button", class: "button primary", onclick: () => this.start() }, "Continue") : null,
        el("button", { type: "button", class: "button", onclick: () => this.cancel() }, "Cancel")),
      el("progress", { max: 1, "aria-label": `Downloading ${name}` }),
      detail ? el("p", { class: "problem", role: "alert" }, detail) : el("p", {}, "You can close this and keep using the app."));
    if (!detail && !$("welcome").hidden) this.root.lastChild.textContent = "Chat starts when this is done. If you quit, it continues when you reopen the app.";
  }

  moveBar({ received, size, state }) {
    this.root.querySelector("progress").value = received / size;
    const now = performance.now();
    if (state !== "downloading" || received < this.since?.received) this.since = null;
    else this.since ??= { now, received };
    const seconds = this.since && (now - this.since.now) / 1000;
    const rate = seconds > 3 && (received - this.since.received) / seconds;
    const amount = `${state === "paused" ? "Paused at " : ""}${gigabytes(received)} of ${gigabytes(size)} GB`;
    this.root.querySelector(".amount").textContent = [amount, rate && timeLeft((size - received) / rate)].filter(Boolean).join(" · ");
  }

  async cancel() {
    try {
      await api.cancelDownload();
      this.update(null);
      this.onChange(null);
    } catch (error) {
      this.onError(error);
    }
  }
}
