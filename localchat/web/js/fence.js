/**
 * Fenced code for markdown-it, with one difference: a block of prose, such as a
 * prompt to copy, may hold fenced blocks of its own.
 *
 * Models often wrap a prompt in ``` and use ``` inside it too. Read strictly,
 * the first inner fence would end the prompt and scatter the rest of it.
 */

const PROSE = /^(|markdown|md|mdx|text|txt|plaintext|prompt)$/i;
const FENCE = /^( *)(`{3,}|~{3,}) *([^`]*?) *$/;

export const isProse = (language) => PROSE.test(language);

export function fence(state, start, end, silent) {
  const opening = read(state, start);
  if (!opening || opening.indent > 3) return false;
  if (silent) return true;

  const nests = isProse(opening.info.split(/\s/)[0]);
  const inside = []; // Lengths of the inner fences that are open.
  let line = start + 1;
  let closed = false;
  let doubtful = 0; // The first inner fence that may have been the end of this block.
  for (; line < end && !closed; line++) {
    if (!state.isEmpty(line) && state.sCount[line] < state.blkIndent) break; // The list around it ended.
    const found = read(state, line);
    if (!found || found.mark !== opening.mark || found.length < opening.length) continue;
    if (inside.length && !found.info && found.length >= inside.at(-1)) {
      inside.pop();
      if (!inside.length) doubtful = 0;
    }
    else if (nests && (found.info || opensPlain(state, line, end))) {
      if (!found.info && !inside.length) doubtful = line;
      inside.push(found.length);
    }
    else closed = !inside.length && !found.info && found.indent < 4;
  }

  if (!closed && doubtful && state.env.final) { // Nothing closed that inner block, so it was none.
    line = doubtful + 1;
    closed = true;
  }

  const token = state.push("fence", "code", 0);
  token.info = opening.info;
  token.markup = opening.mark.repeat(opening.length);
  token.content = state.getLines(start + 1, closed ? line - 1 : line, state.sCount[start], true);
  token.map = [start, line];
  token.meta = { open: !closed && line >= end };
  state.line = line;
  return true;
}

function read(state, line) {
  const text = state.src.slice(state.bMarks[line] + state.tShift[line], state.eMarks[line]);
  const [, , marks, info] = FENCE.exec(text) ?? [];
  return marks && { indent: state.sCount[line] - state.blkIndent, mark: marks[0], length: marks.length, info };
}

/** A bare fence opens when it follows a gap or a colon and has text right below it. */
function opensPlain(state, line, end) {
  const above = state.src.slice(state.bMarks[line - 1], state.eMarks[line - 1]).trim();
  return (!above || above.endsWith(":")) && line + 1 < end && !state.isEmpty(line + 1);
}
