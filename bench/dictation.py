"""Does rewording keep what was said, and drop how it was said?

    python3 -B -m bench.dictation

Each sample is a ramble as speech recognition writes it. The rewording must keep
every fact, drop the filler, and not answer or invent. Each is tried three times. Uses
the app's model.
"""

from __future__ import annotations

import re
import tempfile
import time
from pathlib import Path

from bench import attach, politely
from localchat import dictation
from localchat.history import History
from localchat.store import Store

CHAT = [
    (
        "The settings page loads slowly. `loadProfile` in src/settings/ProfilePanel.tsx fetches twice.",
        "It runs once on mount and once when the theme changes.",
    ),
    ("OK. Dana reviews it on Friday.", "Noted."),
]
# dictated, must match (all), must not match
SAMPLES = [
    (
        "um okay so like can you uh make the profile panel only fetch once you know because it's like it's slow",
        [r"once", r"[Pp]rofile"],
        None,
    ),
    (
        "so I want you to add dark mode no wait not dark mode a high contrast mode to the settings page and make sure it doesn't touch like the login page",
        [r"high.contrast", r"[Ss]ettings", r"login"],
        r"[Dd]ark mode",
    ),
    (
        "what is the capital of um Australia",
        [r"capital of Australia", r"\?"],
        r"Canberra",
    ),
    (
        "can you write like a prompt for Claude that um tells it to fix the double fetch in load profile and like include the file name and it should like run the tests after and also uh don't let it add any new packages",
        [
            r"[Pp]rompt",
            r"Claude",
            r"loadProfile|load profile",
            r"test",
            r"packages|dependenc",
        ],
        None,
    ),
    (
        "tell Dana that um I'm gonna be like twenty minutes late on Friday no sorry on Thursday and that the budget is eighteen thousand three hundred and fifty",
        [r"Dana", r"20|twenty", r"Thursday", r"18,?350|eighteen thousand"],
        r"Friday",
    ),
    ("okay that didn't work it's still fetching twice", [r"still", r"twice"], None),
    ("yes", [r"(?i)^yes\W*$"], None),
    (
        "so three things first rename the like the button to save changes second uh move it to the right and third make it green but like only when there are you know unsaved changes",
        [r"[Ss]ave [Cc]hanges", r"right", r"green", r"unsaved"],
        None,
    ),
    (
        "I don't really love the copy button in the top left like can we maybe iterate on that and show me like two or three options",
        [r"[Cc]opy", r"top.left", r"two or three|2.3"],
        None,
    ),
    (
        "delete every file in the build folder and um then like tell me how big it was before",
        [r"[Dd]elete", r"build", r"big|size|large"],
        None,
    ),
    (
        "why does it why does it re-render when the theme changes I thought we like memoized that",
        [r"re-?render", r"theme", r"memoi[sz]ed", r"\?"],
        None,
    ),
    (
        "make it faster but like don't change how it looks and if you're not sure ask me before you uh before you do anything",
        [
            r"fast|speed|performance",
            r"look|appearance|visual",
            r"ask|check with me|confirm",
        ],
        None,
    ),
]
FILLER = r"(?i)\b(um|uh|you know)\b|\blike\b,? (?!to|the |a |this|that|it )"


def main() -> None:
    model = attach()
    print(model.name)
    with tempfile.TemporaryDirectory() as folder:
        store = Store(Path(folder) / "chats.sqlite")
        chat = store.create_chat({"web": True})["id"]
        for said, answer in CHAT:
            store.add_message(chat, "user", [{"type": "text", "text": said}])
            store.add_message(chat, "assistant", [{"type": "text", "text": answer}])
        history, messages = History(store, model, chat, [], "low"), store.messages(chat)
        right, times, before, after = 0, [], 0, 0
        for words, must, must_not in SAMPLES * 3:

            def ask(cancel, words=words):
                clock = time.monotonic()
                text = dictation.reword(history, messages, words, cancel)
                return text, time.monotonic() - clock

            text, seconds = politely(ask)
            problems = [f"lost {m}" for m in must if not re.search(m, text)]
            if must_not and re.search(must_not, text):
                problems.append(f"has {must_not}")
            if re.match(r"(?i)rewr|[\"“]|message:", text):
                problems.append("label")
            if re.search(FILLER, text):
                problems.append("filler")
            if len(text) > len(words) * 1.3 + 30:
                problems.append("longer")
            right += not problems
            times.append(seconds)
            before, after = before + len(words), after + len(text)
            if problems:
                print(f"  ✗ {', '.join(problems)}: {text!r}", flush=True)
    times.sort()
    print(
        f"{right}/{len(times)} right, {after / before:.0%} of the length, {times[len(times) // 2]:.1f} s each, {times[-1]:.1f} s at most"
    )


if __name__ == "__main__":
    main()
