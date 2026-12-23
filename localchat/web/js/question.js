/**
 * Question marks for dictated English. macOS often ends a question with a full stop or
 * nothing at all. This goes by how questions are built: “can you…”, “how do I…”, “…isn’t it”.
 * When it is not sure, it leaves the sentence alone.
 */

const words = (list) => `(?:${list.trim().split(/\s+/).join("|")})`;
const PEOPLE = words("i you we they he she");
const SUBJECT = words("i you we they he she it this that these those there the a an my your our their his her its any anyone anybody anything someone everyone");
const VERB = words("is are was were do does did can could would will should has have isn't aren't wasn't don't doesn't didn't can't couldn't won't wouldn't shouldn't hasn't haven't");
const FILLER = /^(?:(?:so|and|but|or|ok|okay|um|uh|like|well|hey|also|then|now|yeah|wait|actually|alright|because|basically|anyway)\b,?\s*)+/;

const STARTS = [
  // “Is it done”, “does the test pass”. “Do” and “have” can also give an order: “do it”.
  `(?:is|are|am|was|were|does|did|can|could|would|will|should|shall|has|isn't|aren't|wasn't|doesn't|didn't|can't|couldn't|won't|wouldn't|shouldn't|hasn't) ${SUBJECT}`,
  `(?:do|have|may|don't|haven't) ${PEOPLE}`,
  // “Why is it slow”, “what’s next”, but not “what I want is a list” or “which is fine”.
  `(?:what|why|how|when|where|who|whose) ${VERB}`,
  `(?:what|where|who|how|why|when)'s`,
  `(?:what|how) (?:about|if|come|happens|happened|else|next)`,
  `who (?:wrote|made|built|said|owns|uses|runs)`,
  // “How long does it take”, “which model should I use”.
  `how (?:many|much|long|often|far|big|small|fast|slow|hard|easy|good|bad|old|soon|well|likely)\\b.* ${VERB}`,
  `(?:what|which|whose) (?!${SUBJECT}\\b|\\w+s is\\b)(?:\\w+ ){1,3}?${VERB} ${SUBJECT}`,
].map((start) => new RegExp(`^${start}(?![\\w'])`));

const ENDS = new RegExp(`(?:, (?:right|okay|ok|correct|yeah|no)|\\b(?:is|are|was|were|do|does|did|can|could|would|will|should|has|have)n't ${PEOPLE.replace("(?:", "(?:it|")}|\\b(?:can't|won't) (?:it|you|we|they|i))$`);
// Said in one breath: “it is broken so how do I fix it”, “the build fails can you look”.
const LATER = new RegExp(`(?:,|\\b(?:and|so|but|or|because|like|then)) ((?:what|why|how|where|who|when|which|can|could|would|will|should|do|does|did|is|are) .*)$`);
const REQUEST = /(?<!\b(?:if|as|that|things|all|everything|whatever|than) )\b(?:can|could|would|will) you (?!know\b)\w/;

function asks(sentence) {
  const said = sentence.toLowerCase().replaceAll("’", "'").replace(/\s+/g, " ").trim().replace(FILLER, "");
  if (STARTS.some((start) => start.test(said)) || ENDS.test(said) || REQUEST.test(said)) return true;
  const later = LATER.exec(said)?.[1];
  return Boolean(later) && STARTS.some((start) => start.test(later));
}

/** The same words, with a question mark after each question that lacks one. */
export function markQuestions(text) {
  // A dot inside “main.py” or “3.5” does not end a sentence.
  return text.replace(/((?:[^.!?\n]|[.!?](?!\s|$))+)(?:\.(?=\s|$)|(?=\n|$))/g, (sentence, said) =>
    asks(said) ? `${said.trimEnd()}?` : sentence);
}
