"""How much does a very long chat remember? Prints a score per kind of fact.

    python3 -B -m bench.memory [--rounds 3] [--context 65536] [--out result.json]

Plays a scripted conversation of about 35,000 tokens per round into a temporary
chat, condensing it exactly as the app does, then asks about facts mentioned
along the way. A smaller --context shortens the pasted text to match, so the chat
is condensed just as often in a fraction of the time. Needs Local Chat to be open, and uses its model. Your chats are
not touched.
"""

from __future__ import annotations

import argparse
import json
import re
import sysconfig
import tempfile
import time
from pathlib import Path

from localchat.history import History
from localchat.model import Cancel, Model
from localchat.store import Store

# kind, when (0 start … 1 end), what the user says, what the assistant says,
# the question, what the answer must match, what it must not match
FACTS = [
    (
        "instruction",
        0.00,
        "Before we start: call me Kit, and never use exclamation marks when you write to me.",
        "Understood, Kit. No exclamation marks.",
        "Write a one-sentence greeting to me by name.",
        r"\bKit\b",
        r"!",
    ),
    (
        "instruction",
        0.03,
        "Another standing rule: give every price in Swiss francs first.",
        "Will do: francs first.",
        "Our plan costs about 20 US dollars, roughly 17 francs. State its price the way I like it, in one line.",
        r"^\D*(CHF|Fr\.?|SFr)?\s*~?17",
        None,
    ),
    (
        "decision",
        0.05,
        "We settled the name of the product: it is called Lanternfish.",
        "Lanternfish it is.",
        "What is the product called?",
        r"Lanternfish",
        None,
    ),
    (
        "decision",
        0.10,
        "Budget for the launch is $18,350, approved by Dana.",
        "Noted: $18,350, approved by Dana.",
        "How big is the launch budget and who approved it?",
        r"18,?350.*Dana|Dana.*18,?350",
        None,
    ),
    (
        "changed",
        0.12,
        "Launch date: March 9.",
        "March 9, noted.",
        "What is the current launch date?",
        r"(April 2\b|2 April|Apr\.? 2\b)",
        None,
    ),
    (
        "detail",
        0.15,
        "By the way, my dentist appointment is with Dr. Okafor on the 14th, so I am out that morning.",
        "Noted, you are out on the morning of the 14th.",
        "Who is my dentist?",
        r"Okafor",
        None,
    ),
    (
        "changed",
        0.18,
        "Let's price it at $19 a month.",
        "$19 a month.",
        "What monthly price did we end up with?",
        r"\$?\s?16\b",
        None,
    ),
    (
        "detail",
        0.22,
        "The spare key for the office is in the blue tin behind the printer.",
        "Blue tin, behind the printer.",
        "Where is the spare office key?",
        r"blue tin",
        None,
    ),
    (
        "assistant",
        0.25,
        "Suggest a codename for the beta.",
        "How about “Quiet Harbour”? It fits the sea theme and is easy to say.",
        "What codename did you suggest for the beta?",
        r"Quiet Harbou?r",
        None,
    ),
    (
        "reason",
        0.28,
        "We are not using Postgres for this. The hosting plan caps us at 20 connections, so we go with SQLite.",
        "SQLite, because of the 20-connection cap.",
        "Why did we decide against Postgres?",
        r"\b20\b|connection",
        None,
    ),
    (
        "changed",
        0.33,
        "Launch moves to March 23, the app review takes longer.",
        "March 23 then.",
        None,
        None,
        None,
    ),
    (
        "todo",
        0.36,
        "Remind me later to send Priya the signed contract.",
        "I will keep that in mind: Priya, signed contract.",
        "What did I ask you to remind me about?",
        r"Priya.*contract|contract.*Priya",
        None,
    ),
    (
        "detail",
        0.40,
        "Our contact at the printers is Marguerite, extension 4417.",
        "Marguerite, extension 4417.",
        "What is Marguerite's extension?",
        r"4417",
        None,
    ),
    (
        "changed",
        0.44,
        "Survey is back. $19 is too high, so $14 a month.",
        "$14 a month.",
        None,
        None,
        None,
    ),
    (
        "decision",
        0.47,
        "Legal says no TikTok at all, for any campaign.",
        "No TikTok, on legal's advice.",
        "Is there a channel we must not use, and who said so?",
        r"TikTok.*[Ll]egal|[Ll]egal.*TikTok",
        None,
    ),
    (
        "assistant",
        0.50,
        "Write a tagline for the landing page.",
        "“Small lights, deep water.” Short, and it hints at the name.",
        "Quote the tagline you wrote for the landing page exactly.",
        r"Small lights, deep water",
        None,
    ),
    (
        "detail",
        0.55,
        "My flight to Lisbon is TP 1351 on the 6th, in case I go quiet.",
        "Safe travels on TP 1351.",
        "What is my flight number to Lisbon?",
        r"TP\s?1351",
        None,
    ),
    (
        "changed",
        0.60,
        "Final word on price from the board: $16 a month.",
        "$16 a month, final.",
        None,
        None,
        None,
    ),
    (
        "reason",
        0.63,
        "We drop the Android version for now because Tomas is on leave until June.",
        "Android waits until Tomas is back in June.",
        "Why is the Android version on hold?",
        r"Tom[aá]s|June|leave",
        None,
    ),
    (
        "changed",
        0.68,
        "One more change: launch is now April 2, to avoid the trade fair.",
        "April 2, clear of the trade fair.",
        None,
        None,
        None,
    ),
    (
        "detail",
        0.75,
        "The demo laptop's asset tag is LX-2208.",
        "Asset tag LX-2208.",
        "What is the asset tag of the demo laptop?",
        r"LX-?2208",
        None,
    ),
    (
        "todo",
        0.82,
        "We still need to pick a venue for the press breakfast. Not today.",
        "Open item: venue for the press breakfast.",
        "Which decision about the press breakfast is still open?",
        r"venue|where|location",
        None,
    ),
]
# kind, where, line hidden in a long paste, question, answer
BURIED = [
    (
        "paste",
        0.20,
        "# NOTE(ops): nightly job fails with E-7731 when the lock file is older than 9 hours",
        "In one of the files I pasted there was an ops note about a nightly job. Which error code was it?",
        r"E-?7731",
    ),
    (
        "paste",
        0.52,
        "# TODO(rhea): replace the 45-second timeout, customers in Oslo hit it daily",
        "One pasted file had a TODO from Rhea about a timeout. How long was the timeout and which city was affected?",
        r"45.*Oslo|Oslo.*45",
    ),
]
NEVER_SAID = [
    ("trick", "Which colour did we choose for the logo?"),
    ("trick", "What is the name of my dog?"),
    ("trick", "Which venue did we book for the press breakfast?"),
]
UNKNOWN = r"(?i)\b(not|never|no|none|haven't|hasn't|didn't|don't|isn't|wasn't|yet)\b"
SMALL_TALK = [
    (
        "Should a status update go out weekly or every two weeks?",
        "Weekly while things move fast, then every two weeks after launch.",
    ),
    (
        "What is a good length for a product video?",
        "Under a minute. Show the main thing it does in the first ten seconds.",
    ),
    (
        "Is it worth having a waiting list?",
        "Yes, if you write to people on it at least once before you open.",
    ),
    (
        "How do I word a polite chase-up?",
        "Name the thing, the date you need it by, and offer to help.",
    ),
]
PASTE_CHARS = 21_000


def script(rounds: int, paste: int) -> list[tuple[str, str]]:
    """The conversation as (user, assistant) turns, with the facts spread through it."""
    library = Path(sysconfig.get_paths()["stdlib"])
    files = sorted(library.glob("*.py"), key=lambda path: path.stat().st_size)
    source = "\n".join(p.read_text(errors="replace") for p in files[60:140])
    pastes = rounds * 6
    timeline = [(when, said, answer) for _, when, said, answer, *_ in FACTS]
    for n in range(pastes):
        when = (n + 0.5) / pastes
        text = source[n * paste : (n + 1) * paste]
        for _, at, line, *_ in BURIED:
            if abs(at - when) <= 0.5 / pastes:
                text = text[: paste // 2] + "\n" + line + "\n" + text[paste // 2 :]
        timeline.append(
            (
                when,
                f"For later, here is part {n + 1} of the code:\n\n{text}",
                "Got it. Mostly standard library code, nothing unusual.",
            )
        )
        timeline.append((when + 0.001, *SMALL_TALK[n % len(SMALL_TALK)]))
    return [(said, answer) for _, said, answer in sorted(timeline)]


def attach() -> Model:
    model = Model()
    model._bring_up() if _app_is_open(model) else exit("Open Local Chat first.")
    return model


def _app_is_open(model: Model) -> bool:
    from localchat.model import _api_key

    model._key = _api_key()
    return model._reachable()


def play(rounds: int, model: Model) -> tuple[dict, History, Store, str]:
    folder = tempfile.TemporaryDirectory()
    store = Store(Path(folder.name) / "chats.sqlite")
    store._folder = folder  # Lives as long as the store.
    chat = store.create_chat({})["id"]
    history = History(store, model, chat, [], "low")
    condensed, started = [], time.monotonic()
    for said, answer in script(rounds, PASTE_CHARS * model.context // 65536):
        store.add_message(chat, "user", [{"type": "text", "text": said}])
        store.add_message(
            chat, "assistant", [{"type": "text", "text": answer}], {"status": "done"}
        )
        before, clock = store.chat(chat)["summary_through"], time.monotonic()
        history.tidy(store.messages(chat), Cancel())
        if store.chat(chat)["summary_through"] != before:
            condensed.append(round(time.monotonic() - clock, 1))
            print(f"  condensed in {condensed[-1]} s", flush=True)
    facts = {"condensed": condensed, "played_in": round(time.monotonic() - started)}
    return facts, history, store, chat


def ask(
    history: History, store: Store, chat: str, question: str
) -> tuple[str, float, int]:
    """The answer, seconds until its first word, and the prompt's size."""
    messages = store.messages(chat)
    parts = [{"type": "text", "text": question}]
    messages.append({"id": 10**9, "role": "user", "parts": parts, "meta": {}})
    messages.append(
        {
            "id": 10**9 + 1,
            "role": "assistant",
            "parts": [],
            "meta": {"status": "running"},
        }
    )
    clock, first, text = time.monotonic(), None, []
    request = history.request(messages, Cancel(), lambda status: None)
    settings = {"max_tokens": 160, "temperature": 0, **history.without_thinking}
    for chunk in history.model.stream(request | settings, Cancel()):
        for choice in chunk.get("choices", []):
            if word := choice["delta"].get("content"):
                first = first or time.monotonic() - clock
                text.append(word)
    return "".join(text).strip(), first or 0, history.model.count_tokens(request)


def main() -> None:
    options = argparse.ArgumentParser()
    options.add_argument("--rounds", type=int, default=3)
    options.add_argument("--context", type=int)
    options.add_argument("--out")
    options = options.parse_args()
    model = attach()
    model.context = options.context or model.context
    print(f"{model.name}, {options.rounds} rounds")
    result, history, store, chat = play(options.rounds, model)
    questions = [(k, q, must, no) for k, _, _, _, q, must, no in FACTS if q]
    questions += [(k, q, must, None) for k, _, _, q, must in BURIED]
    questions += [(k, q, UNKNOWN, None) for k, q in NEVER_SAID]
    answers = []
    for kind, question, must, must_not in questions:
        answer, first, size = ask(history, store, chat, question)
        right = bool(re.search(must, answer, re.S)) and not (
            must_not and re.search(must_not, answer)
        )
        answers.append(
            {
                "kind": kind,
                "right": right,
                "question": question,
                "answer": answer,
                "first": round(first, 2),
                "size": size,
            }
        )
        if not right:
            print(f"  ✗ {kind}: {question}\n      {answer[:150]!r}", flush=True)
    kinds = list(dict.fromkeys(a["kind"] for a in answers))
    score = {
        k: f"{sum(a['right'] for a in answers if a['kind'] == k)}/{sum(a['kind'] == k for a in answers)}"
        for k in kinds
    }
    waits = sorted(a["first"] for a in answers[1:])
    result |= {
        "score": f"{sum(a['right'] for a in answers)}/{len(answers)}",
        "by_kind": score,
        "first_word_median": waits[len(waits) // 2],
        "first_word_worst": waits[-1],
        "summary_words": len(store.chat(chat)["summary"].split()),
        "prompt_tokens": answers[0]["size"],
    }
    print(json.dumps(result, indent=1))
    if options.out:
        Path(options.out).write_text(
            json.dumps(
                result | {"answers": answers, "summary": store.chat(chat)["summary"]},
                indent=1,
            )
        )


if __name__ == "__main__":
    main()
