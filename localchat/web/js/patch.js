/**
 * Make `old` look like `fresh`, touching only what differs. Whatever stays is the
 * same element as before, so selected words, sideways scrolling and a button you
 * are pressing survive while a reply is still being written.
 */
export function patch(old, fresh) {
  const wanted = [...fresh.childNodes];
  wanted.forEach((next, index) => {
    const current = old.childNodes[index];
    if (!current) old.append(next);
    else if (current.isEqualNode(next) || current.nodeName === "BUTTON") return;
    else if (!sameKind(current, next)) current.replaceWith(next);
    else if (current.nodeType === Node.TEXT_NODE) write(current, next.data);
    else patch(current, next);
  });
  while (old.childNodes.length > wanted.length) old.lastChild.remove();
}

/** For an element with only text in it. */
export function setText(element, text) {
  if (!element.firstChild) element.append("");
  if (element.firstChild.data !== text) write(element.firstChild, text);
}

/** Added words leave what is selected in the text alone. */
function write(node, text) {
  if (text.startsWith(node.data)) node.appendData(text.slice(node.data.length));
  else node.data = text;
}

function sameKind(a, b) {
  if (a.nodeName !== b.nodeName) return false;
  if (a.nodeType === Node.TEXT_NODE) return true;
  const names = a.getAttributeNames();
  return names.length === b.getAttributeNames().length
    && names.every((name) => a.getAttribute(name) === b.getAttribute(name));
}
