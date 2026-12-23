/**
 * Where the conversation is scrolled to.
 *
 * At the end, the view follows new words. The moment you scroll up it lets go,
 * and that place is kept: through resizing, other chats, and closing the app.
 */

const NEAR = 40;
const KEPT = 200; // Chats whose place is remembered, newest last.

/** Reading places on disk: chat id → {id: message, offset: pixels above its top}. */
export const places = {
  all: () => JSON.parse(localStorage.getItem("places") ?? "{}"),
  get: (chat) => places.all()[chat],
  set(chat, place) {
    const { [chat]: _, ...others } = places.all();
    const kept = Object.entries(others).slice(-KEPT);
    if (place) kept.push([chat, place]);
    localStorage.setItem("places", JSON.stringify(Object.fromEntries(kept)));
  },
};

export class Follower {
  /** `onRest` gets the place each time scrolling stops: null at the end. */
  constructor(scroller, content, { onChange, onRest }) {
    Object.assign(this, { scroller, content, onChange, onRest });
    this.following = true;
    this.place = null;
    this.lastTop = this.lastHeight = this.lastWidth = 0;
    scroller.addEventListener("scroll", () => this.onScroll(), { passive: true });
    scroller.addEventListener("wheel", (event) => this.onWheel(event), { passive: true });
    const observer = new ResizeObserver(() => this.onResize());
    observer.observe(content);
    observer.observe(scroller);
  }

  get distance() {
    const { scrollHeight, scrollTop, clientHeight } = this.scroller;
    return scrollHeight - scrollTop - clientHeight;
  }

  onScroll() {
    this.notice();
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.rest(), 120);
  }

  /** This comes before the page moves, so new words cannot undo the first bit of a scroll. */
  onWheel({ deltaY, deltaX }) {
    if (deltaY < 0 && -deltaY > Math.abs(deltaX) && this.scroller.scrollTop > 0) this.set(false);
  }

  /** Every automatic move lands exactly at the end, so an upward one is the reader's. */
  notice() {
    const { scrollTop, scrollHeight } = this.scroller;
    // Content that shrinks pulls the view up too, even if it has grown again by now. When it
    // is as tall as before, only the distance tells: a line of status is less than NEAR.
    const movedUp = scrollTop < this.lastTop - 2 && scrollHeight === this.lastHeight;
    const movedDown = scrollTop > this.lastTop;
    this.lastTop = scrollTop;
    this.lastHeight = scrollHeight;
    if (movedUp && this.distance >= NEAR) this.set(false);
    else if (movedDown && this.distance < NEAR) this.set(true);
  }

  rest() {
    clearTimeout(this.timer);
    this.place = this.following ? null : this.findPlace();
    this.onRest(this.place);
  }

  onResize() {
    this.notice(); // New words can arrive before the event for your scroll does.
    const reflowed = this.content.clientWidth !== this.lastWidth;
    this.lastWidth = this.content.clientWidth;
    if (this.following) this.toBottom();
    else if (reflowed && this.place) this.goTo(this.place);
  }

  set(following) {
    if (following === this.following) return;
    this.following = following;
    this.onChange(following);
  }

  toBottom() {
    this.scroller.scrollTop = this.scroller.scrollHeight;
    this.lastTop = this.scroller.scrollTop;
    this.lastHeight = this.scroller.scrollHeight;
    this.set(true);
  }

  /** The message at the top of the view, and how far into it the view starts. */
  findPlace() {
    const { top } = this.scroller.getBoundingClientRect();
    for (const node of this.content.children) {
      const box = node.getBoundingClientRect();
      if (node.dataset.id && box.bottom > top) return { id: Number(node.dataset.id), offset: Math.round(top - box.top) };
    }
    return null;
  }

  /** Returns false when that message is no longer there. */
  goTo({ id, offset }) {
    const node = this.content.querySelector(`[data-id="${id}"]`);
    if (!node) return false;
    this.place = { id, offset };
    this.moveTo(node.getBoundingClientRect().top + offset);
    return true;
  }

  /** Put this point of the window (a `clientY`) at the top of the view. */
  moveTo(y) {
    this.set(false);
    this.scroller.scrollTop += y - this.scroller.getBoundingClientRect().top;
    this.lastTop = this.scroller.scrollTop;
    this.lastHeight = this.scroller.scrollHeight;
  }
}
