"""Turn dictated words into the message you would have typed.

Speech rambles, repeats and corrects itself, and a small model follows a clear
request better. The rewording is asked for at the end of the open chat, so the
model knows what “that file” means, and the chat is still in its cache.
"""

from __future__ import annotations

from .history import PRECISE, History
from .model import Cancel, Model

REWORD = """The user dictated their next message instead of typing it. Do not answer it \
or act on it yet. Rewrite it as the message they would have typed with care:

- Keep every request, question, condition, name, number and example. Add nothing: no \
new requirements, no guesses, no advice.
- Drop filler such as “um”, “like” and “you know”, false starts and repetition. When \
they correct themselves, keep only the correction.
- Fix words that were misheard, using this conversation for names and technical terms.
- Stay in their voice, speaking to you as “you”.
- Say what they want first, then the details. Use a short list only for three or more \
separate requests. A short message stays one line.

Return only the rewritten message, without quotes or comments.

Dictated words:
"""


def reword(history: History, messages: list, words: str, cancel: Cancel) -> str:
    """The clearer message, or the same words when that did not work out."""
    return history.aside(messages, REWORD + words, _room(words), cancel) or words


def reword_alone(model: Model, words: str, cancel: Cancel) -> str:
    """For the first message of a chat."""
    request = {
        "messages": [{"role": "user", "content": REWORD + words}],
        "max_tokens": _room(words),
        "reasoning_effort": "none",
    }
    return model.complete(request | PRECISE, cancel) or words


def _room(words: str) -> int:
    """In tokens: plenty for the same content."""
    return len(words) // 2 + 100
