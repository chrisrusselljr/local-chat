"""Guess what you will write next, so that one key can send it.

Asked at the end of the chat the model has just read, so it costs about a second. The
guess can be steered by a web page or a file in the chat, and Return sends it as your own
words. So it is short, one line, and never contains a link: a link that you wrote is one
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
- If you asked for something only they know, or the conversation is clearly over, \
answer NONE.

Return only the message itself, or NONE."""

MAX_CHARS, MAX_WORDS = 100, 14
INTERVIEW = 3  # Questions in a reply. Then it wants facts, and a guess makes them up.
LINK = re.compile(r"://|www\.|\b[\w-]+\.(?:com|org|net|io|dev|ai|app|co|me|gg|ly)\b", re.I)
# The model speaking as itself, or being polite. Neither moves the chat on.
NOT_A_PROMPT = re.compile(
    r"none\b|thank|(?:i'll|i will|let me|here's|here is|sure|great|perfect)\b", re.I
)


def suggest(history: History, messages: list, cancel: Cancel) -> str:
    """The message, or nothing when there is no good guess."""
    answer = plain_text(messages[-1]["parts"])
    if answer.count("?") >= INTERVIEW:
        return ""
    guess = history.aside(messages, SUGGEST, 40 + THOUGHT_ROOM, cancel)
    guess = guess.strip().strip("\"“”`*").strip()
    asked = {
        plain_text(message["parts"]).strip().casefold()
        for message in messages
        if message["role"] == "user"
    }
    good = (
        0 < len(guess) <= MAX_CHARS
        and len(guess.split()) <= MAX_WORDS
        and guess.isprintable()  # One line, and nothing hidden in it.
        and not LINK.search(guess)
        and not NOT_A_PROMPT.match(guess.replace("’", "'"))
        and guess.casefold() not in asked
    )
    return guess if good else ""
