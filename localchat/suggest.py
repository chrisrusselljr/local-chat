"""Guess what you will write next, so that one key can send it.

Asked at the end of the chat the model has just read, so it costs about a second. The
guess can be steered by a web page or a file in the chat, and Return sends it as your
own words. So it is short, one line, and never contains a link: a link that you wrote is one
the model may open without asking.
"""

from __future__ import annotations

import re

from .history import History
from .model import THOUGHT_ROOM, Cancel
from .store import plain_text

SUGGEST = """Predict the message the user will most likely write next in this \
conversation. Do not answer it or act on it. Write it exactly as they would type it to \
you, in their language and tone.

- One request or question of 2 to 12 words.
- Make it specific to your last answer: the next step, a detail they would want, or \
what they asked for that is not done yet.
- If you offered to do something, they accept it by naming it: “Yes, add the tests”.
- Do not repeat what they already asked or what your answer already covers, and do not \
thank or praise.
- Never state facts about them or what happened to them, because you would be making \
them up. If you asked for something only they know, answer NONE.
- If they only greeted or thanked you, shared something painful, or the conversation \
is clearly over, answer NONE.

Return only the message itself, or NONE."""

MAX_CHARS, MAX_WORDS = 100, 14
# A reply that wants to hear about you, where a guess would make the facts up.
INTERVIEW = 3  # Questions.
ABOUT_YOU = re.compile(
    r"\b(?:what|which|who|where|when|how)\b[^.?!\n]*\byou(?:r|'re)?\b[^.?!\n]*\?", re.I
)
QUOTED = re.compile(r"```.*?```|\"[^\"\n]*\"|“[^”\n]*”", re.S)
LINK = re.compile(
    r"://|www\.|\b[\w-]+\.(?:com|org|net|io|dev|ai|app|co|me|gg|ly)\b", re.I
)
# The model speaking as itself, or being polite. Neither moves the chat on.
NOT_A_PROMPT = re.compile(
    r"none\b|thank|(?:i'll|i will|let me|here's|here is|sure|great|perfect)\b", re.I
)

# “I work in marketing”, “make it funny, she loves jokes”: facts that nobody told it.
MADE_UP = re.compile(
    r"(?:^|, )(?:i'm|i am|i've|i have|i don't|it's|it is|we're|we are|we've|we|my|our"
    r"|i (?:\w+ )?(?:work|live|use|need|like|love|tried|got)|he|she|they)\b(?!.*\?$)",
    re.I,
)
# “Add her name Sarah”, “under $1200”: fine only if the chat mentions them.
DETAIL = re.compile(r"(?i:\b(?:named?|called) )([A-Z]\w+)|([$€£]\s?\d[\d.,]*|\d{3,})")
# Said by you, these end a chat or have not begun one.
SMALL_TALK = re.compile(
    r"\W*(?:(?:hi|hey|hello|yo|thanks|thank you|thx|ty|bye|goodbye|good night"
    r"|good morning|perfect|great|cool|nice|awesome|ok|okay|so much|a lot|there|haha"
    r"|lol|you too)\W*)+",
    re.I,
)


def suggest(history: History, messages: list, cancel: Cancel) -> str:
    """The message, or nothing when there is no good guess."""
    answer = QUOTED.sub("", plain_text(messages[-1]["parts"])).replace("’", "'")
    said = [plain_text(m["parts"]).strip() for m in messages if m["role"] == "user"]
    if answer.count("?") >= INTERVIEW or ABOUT_YOU.search(answer):
        return ""
    if said and SMALL_TALK.fullmatch(said[-1]):
        return ""
    guess = history.aside(messages, SUGGEST, 40 + THOUGHT_ROOM, cancel)
    guess = guess.strip().strip('"“”`*').strip()
    chat = "\n".join(plain_text(message["parts"]) for message in messages)
    good = (
        0 < len(guess) <= MAX_CHARS
        and len(guess.split()) <= MAX_WORDS
        and guess.isprintable()  # One line, and nothing hidden in it.
        and not LINK.search(guess)
        and not NOT_A_PROMPT.match(guess.replace("’", "'"))
        and not MADE_UP.search(guess.replace("’", "'"))
        and all((name or amount) in chat for name, amount in DETAIL.findall(guess))
        and guess.casefold() not in map(str.casefold, said)
    )
    return guess if good else ""
