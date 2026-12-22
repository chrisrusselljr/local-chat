/**
 * Follows new words at the bottom, and lets go the moment you scroll up.
 *
 * Every automatic move lands exactly at the bottom, so an upward move can only
 * come from the reader. Coming back near the bottom resumes following.
 */

const NEAR = 40;

export class Follower {
  constructor(scroller, content, onChange) {
    this.scroller = scroller;
    this.following = true;
    this.onChange = onChange;
    this.lastTop = 0;
    this.lastHeight = 0;
    scroller.addEventListener("scroll", () => this.onScroll(), { passive: true });
    const observer = new ResizeObserver(() => this.following && this.toBottom());
    observer.observe(content);
    observer.observe(scroller);
  }

  get distance() {
    const { scrollHeight, scrollTop, clientHeight } = this.scroller;
    return scrollHeight - scrollTop - clientHeight;
  }

  onScroll() {
    const { scrollTop, scrollHeight } = this.scroller;
    // Shrinking content pulls the view up too; only a real scroll lets go.
    const movedUp = scrollTop < this.lastTop - 2 && scrollHeight >= this.lastHeight;
    this.lastTop = scrollTop;
    this.lastHeight = scrollHeight;
    if (movedUp && this.distance > 2) this.set(false);
    else if (this.distance < NEAR) this.set(true);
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
}
