/**
 * Question and exclamation marks for dictated English. macOS often ends a question with a
 * full stop or nothing at all. This goes by how questions are built: “can you…”, “how do I…”, “…isn’t it”.
 * When it is not sure, it leaves the sentence alone.
 */

const words = (list) => `(?:${list.trim().split(/\s+/).join("|")})`;
const PEOPLE = words("i you we they he she");
const SUBJECT = words("i you we they he she it this that these those there the a an my your our their his her its any anyone anybody anything someone everyone");
const VERB = words("is are was were do does did can could would will should has have isn't aren't wasn't don't doesn't didn't can't couldn't won't wouldn't shouldn't hasn't haven't");
const DID = words("wrote made built said owns uses runs broke went changed won failed crashed caused causes makes needs works worked looks matters");
const FILLER = /^(?:(?:so|and|but|or|ok|okay|um|uh|like|well|also|then|now|yeah|wait|actually|alright|because|basically|anyway|(?:hi|hey|hello)(?: there)?|yes|no|thanks|sorry|please|good (?:morning|afternoon|evening))\b,?\s*)+/;

const STARTS = [
  // “Is it done”, “does the test pass”. “Do” and “have” can also give an order: “do it”.
  `(?:is|are|am|was|were|does|did|can|could|would|will|should|shall|has|isn't|aren't|wasn't|doesn't|didn't|can't|couldn't|won't|wouldn't|shouldn't|hasn't) ${SUBJECT}`,
  // “Is Rust hard”, but not “is what it is” or “was going to say”.
  `(?:is|are|was|were) (?!${SUBJECT}\\b|(?:not|what|been|\\w+ing)\\b)\\w+ \\w+`,
  `(?:does|did) (?!${SUBJECT}\\b|not\\b)\\w+ \\w+`,
  `(?:do|may|haven't|have|don't) ${PEOPLE}(?! dare)`,
  `(?:can|could|would|will|should|has|have) (?:people|users|these|those) (?!are|is)\\w+`,
  // “Why is it slow”, “what’s next”, but not “what I want is a list” or “which is fine”.
  `(?:what|why|how|when|where|who|whose) ${VERB}`,
  `(?:what|where|who|how|why|when)'?s`,
  `(?:how so|what|what to do (?:next|now))$`,
  `why not`,
  `any (?:more|other|luck|news|ideas?|questions?|updates?|thoughts|chance|progress)`,
  `(?:what|how) (?:about|if|come|happens|happened|else|next)`,
  // “What broke”, “which files changed”, but not “what works for me is tea”.
  `(?:what|who|which (?!${VERB})\\w+) ${DID}(?!.* (?:is|was|are|were))`,
  `how many \\w+ (?!${PEOPLE}\\b)\\w+(?!.* is)`,
  `how \\w+ (?:is|was) (?:that|this|it)$`,
  `which (?!${SUBJECT}\\b|${VERB}|means|makes)\\w+ (?:is|are|was|were|should|would|will|can|has|does)`,
  // “How long does it take”, “which model should I use”.
  `how (?:many|much|long|often|far|big|small|fast|slow|hard|easy|good|bad|old|soon|well|likely)\\b.* ${VERB}`,
  `(?:what|which|whose) (?!${SUBJECT}\\b|${DID}\\b|\\w+s is\\b)(?:\\w+ ){1,3}?${VERB} ${SUBJECT}`,
].map((start) => new RegExp(`^(?!is there$|did (?:it|that|this) already)${start}(?![\\w'])`));

const ENDS = new RegExp(`(?:, (?:right|okay|ok|correct|yeah|no)|\\b(?:is|are|was|were|do|does|did|can|could|would|will|should|has|have)n't ${PEOPLE.replace("(?:", "(?:it|")}|\\b(?:can't|won't) (?:it|you|we|they|i)|(?:n't|not|never) .*\\b(?:(?:can|could|is|was|are|will|does|has) (?:it|they|we)|(?:do|did|are|will|can) you))$`);
// “Would React be better”. macOS writes names with a capital, which tells them from “would be nice”.
const NAME = /^(?:can|could|would|should|has|Can|Could|Would|Should|Has) [A-Z][\w']* \w/;
// Said in one breath: “it is broken so how do I fix it”, “the build fails can you look”.
const LATER = new RegExp(`(?:,|\\b(?:and|so|but|or|because|like|then)) ((?:what|why|how|where|who|when|which|can|could|would|will|should|do|does|did|is|are) .*)$`);
const REQUEST = /(?<!\b(?:if|as|that|things|all|everything|whatever|than|said|says|asked|i|you|we|they) )\b(?:can|could|would|will) you (?!know\b)\w/;
// “If I change the port will it still work”.
const AFTER = /^(?:if|after|when|once|before|since)\b.*(?<!\b(?:it|i|we|you|they|he|she|that|this|which|what|who|as|so|there) )\b(?:will|can|could|would|should|is|are) (?:it|i|we|you|they|he|she|there) \w/;

function asks(sentence) {
  const plain = sentence.replaceAll("’", "'").replace(/\s+/g, " ").trim();
  const said = plain.toLowerCase().replace(FILLER, "");
  if (NAME.test(plain.slice(plain.length - said.length))) return true;
  if (STARTS.some((start) => start.test(said)) || ENDS.test(said) || REQUEST.test(said) || AFTER.test(said)) return true;
  const later = LATER.exec(said)?.[1];
  return Boolean(later) && STARTS.some((start) => start.test(later));
}

const STRONG = words("awesome amazing incredible fantastic brilliant insane unbelievable wonderful gorgeous");
const VERY = "(?:(?:so|really|absolutely|just|pretty|totally) )*";
// Only the words can tell, because macOS does not pass on how they were said. So these
// are words that hardly anyone says flatly. “Great” and “nice” are not among them.
const EXCITED = new RegExp(`^(?:oh |yes |yeah |and |man |dude )*(?:${[
  "(?:wow|whoa|woah|yay|hooray|woohoo|congrats|congratulations)(?: \\S+){0,7}",
  "(?:no way|let's go|(?:hell|heck) (?:yeah|yes)|(?:this|that|you)(?:'s| is|'re| are) the best|oh my (?:god|gosh)|holy \\w+|thank you so much|thanks so much)",
  `(?:(?:that|this|it|you|they)(?:'s| is|'re| are| looks?| sounds?| was) )?${VERY}${STRONG}`,
  "(?:that|this|it)(?:'s| is| looks| sounds| was) so (?:cool|good|great|fun|nice|fast|beautiful)",
  "i (?:really |absolutely )?love (?:it|this|that)(?: so much)?",
  "i(?:'m| am) (?:so|really) (?:excited|happy|glad|proud|pumped)(?: \\S+){0,6}",
  "i can't wait(?: \\S+){0,6}",
  "it finally works|we did it|happy (?:birthday|new year)(?: \\S+){0,2}",
  "(?:great|good|nice|amazing|awesome) (?:job|work)",
  `what an? (?:${STRONG}|great|good|cool|nice|lovely|beautiful|mess|day|relief|win|shame|nightmare)(?: \\w+)?`,
].join("|")})$`);

/** The same words, ending in “?” or “!” where they ask or cheer without a mark. */
export function punctuate(text) {
  // A dot inside “main.py” or “3.5” does not end a sentence.
  return text.replace(/((?:[^.!?\n]|[.!?](?!\s|$))+)(?:\.(?=\s|$)|(?=\n|$))/g, (sentence, said) =>
    asks(said) ? `${said.trimEnd()}?` : cheers(said) ? `${said.trimEnd()}!` : sentence);
}

function cheers(sentence) {
  return EXCITED.test(sentence.toLowerCase().replaceAll("’", "'").replaceAll(",", "").replace(/\s+/g, " ").trim());
}
