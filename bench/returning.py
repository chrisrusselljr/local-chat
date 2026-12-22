"""How long until the first word when you come back to a long chat?

python3 -B -m bench.returning [--tokens 20000]
"""

from __future__ import annotations

import argparse
import sysconfig
import time
from pathlib import Path

from bench import attach, politely


def first_word(model, messages: list, cancel) -> float:
    clock = time.monotonic()
    request = {"messages": messages, "max_tokens": 4, "reasoning_effort": "none"}
    for chunk in model.stream(request, cancel):
        deltas = [choice["delta"] for choice in chunk.get("choices", [])]
        if any(d.get("content") or d.get("reasoning_content") for d in deltas):
            return time.monotonic() - clock
    return time.monotonic() - clock


def main() -> None:
    options = argparse.ArgumentParser()
    options.add_argument("--tokens", type=int, default=20000)
    size = options.parse_args().tokens * 3
    model = attach()
    files = sorted(Path(sysconfig.get_paths()["stdlib"]).glob("*.py"))
    source = "\n".join(p.read_text(errors="replace") for p in files[20:60])
    start = f"This is chat {{}} at {time.time()}.\n"  # Never seen before.

    def chat(name: str, at: int) -> list[dict]:
        return [
            {"role": "user", "content": start.format(name) + source[at : at + size]},
            {"role": "assistant", "content": "Read."},
        ]

    chats = {"A": chat("A", 0), "B": chat("B", size)}

    def visit(cancel) -> list:
        results = []
        for name, note in [
            ("A", "first time"),
            ("A", "next message"),
            ("B", "another chat"),
            ("A", "back to the first"),
            ("B", "and back again"),
        ]:
            chats[name].append({"role": "user", "content": "Say ok."})
            seconds = first_word(model, chats[name], cancel)
            chats[name].append({"role": "assistant", "content": "ok"})
            results.append(f"{note:18} {seconds:6.1f} s")
        return results

    print(f"{model.name}, {size // 3:,} tokens\n" + "\n".join(politely(visit)))


if __name__ == "__main__":
    main()
