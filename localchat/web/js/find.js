/** Mark the words you searched for inside a message. */

/** Returns where the first match is, or null when formatting splits the words up. */
export function mark(node, words) {
  CSS.highlights.delete("found");
  const ranges = matches(node, words.toLowerCase());
  if (!ranges.length) return null;
  CSS.highlights.set("found", new Highlight(...ranges));
  return ranges[0].getBoundingClientRect();
}

export const unmark = () => CSS.highlights.delete("found");

function matches(node, words) {
  const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
  const starts = [];
  let text = "";
  while (walker.nextNode()) {
    starts.push([text.length, walker.currentNode]);
    text += walker.currentNode.data.toLowerCase();
  }
  const spot = (at) => {
    const [start, found] = starts.findLast(([start]) => start <= at);
    return [found, at - start];
  };
  const ranges = [];
  for (let at = text.indexOf(words); at >= 0; at = text.indexOf(words, at + words.length)) {
    const range = document.createRange();
    range.setStart(...spot(at));
    const [last, offset] = spot(at + words.length - 1);
    range.setEnd(last, offset + 1);
    ranges.push(range);
  }
  return ranges;
}
