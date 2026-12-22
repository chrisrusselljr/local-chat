"""How fast is each model on this Mac?

    python3 -B -m bench.models [--memory 16] [--out result.json] model.gguf …

Writes the same email at every effort, through the same code as the app, with its own copy
of the model server. --memory uses the settings the app chooses on a Mac with that many
GB. Quit Local Chat first, so the two do not compete.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import sysconfig
import tempfile
import time
from pathlib import Path

EFFORTS = {"off": "Fast", "brief": "Balanced", "deep": "Deep"}
WRITING = "Write a polite five-sentence email that moves our Tuesday meeting to Friday."


def measure(path: Path) -> dict:
    """One model at every effort. Runs in a process of its own, with its own data."""
    from localchat import config
    from localchat.engine import Engine
    from localchat.model import Model
    from localchat.store import Store

    config.prepare()
    for file in path.parent.glob("*.gguf"):
        if file == path or file.name.startswith("mmproj"):
            (config.MODELS / "one").mkdir(exist_ok=True)
            (config.MODELS / "one" / file.name).symlink_to(file)
    model, clock = Model(), time.monotonic()
    model.start()
    while (state := model.status())["state"] == "starting":
        time.sleep(0.1)
    if state["state"] != "ready":
        sys.exit(state["detail"])
    result = {"model": path.name, "context": model.context}
    result["load"] = round(time.monotonic() - clock, 1)
    store = Store(config.DATABASE)
    engine = Engine(store, model)

    def ask(text: str, effort: str) -> dict:
        chat = store.create_chat({"thinking": effort, "web": False})["id"]
        store.add_message(chat, "user", [{"type": "text", "text": text}])
        clock, first = time.monotonic(), None
        for event in iter(engine.start(chat).watch().get, None):
            parts = event.get("message", {}).get("parts") or [event.get("part", {})]
            if first is None and any(p.get("type") == "text" for p in parts):
                first = time.monotonic() - clock
        message = store.messages(chat)[-1]
        words = "".join(p["text"] for p in message["parts"] if p["type"] == "text")
        return {
            "text": words.strip(),
            "first": first or 0.0,
            "total": message["meta"]["seconds"],
            "speed": message["meta"].get("speed", 0.0),
        }

    ask("Hi", "off")  # Reads the instructions once, as the app does when it opens.
    for effort in EFFORTS:
        emails = [ask(WRITING, effort) for _ in range(3)]
        result[effort] = {
            "speed": round(statistics.median(a["speed"] for a in emails), 1),
            "first_word": round(statistics.median(a["first"] for a in emails), 1),
            "whole_email": round(statistics.median(a["total"] for a in emails), 1),
        }
        print(f"  {EFFORTS[effort]}: {result[effort]}", file=sys.stderr, flush=True)
    source = (Path(sysconfig.get_paths()["stdlib"]) / "argparse.py").read_text()[
        :40_000
    ]
    page = ask(f"{source}\n\nIn one short sentence: what is this?", "off")
    tokens = model.count_tokens({"messages": [{"role": "user", "content": source}]})
    result["reading"] = round(tokens / page["first"])
    result["memory_gb"] = _memory(model._process.pid)
    result["email"] = emails[0]["text"]
    engine.stop_all()
    model.stop()
    store.close()
    return result


def _memory(pid: int) -> float:
    """What the server holds, in GB, with the model file itself."""
    text = subprocess.run(
        ["footprint", str(pid)], capture_output=True, text=True, check=True
    ).stdout
    units = {"KB": 1e3, "MB": 1e6, "GB": 1e9}
    own = re.search(r"Footprint: ([\d.]+) (\w+)", text)
    file = re.search(r"([\d.]+) (\w+) +[\d.]+ \w+ +\d+ +mapped file", text)
    return round(sum(float(m[1]) * units[m[2]] for m in (own, file) if m) / 1e9, 1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", nargs="+", type=Path)
    parser.add_argument("--memory", type=int, help="act like a Mac with so many GB")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--one", action="store_true", help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.one:
        print(json.dumps(measure(options.models[0])))
        return
    results = []
    for path in options.models:
        if path.name.startswith("mmproj"):
            continue  # What a model sees with. It is not one.
        print(path.name, file=sys.stderr, flush=True)
        with tempfile.TemporaryDirectory() as home:
            settings = {"LOCAL_CHAT_HOME": home, "LOCAL_CHAT_MODEL_PORT": "8182"}
            if options.memory:
                settings["LOCAL_CHAT_MEMORY_GB"] = str(options.memory)
            command = [sys.executable, "-B", "-m", "bench.models", "--one"]
            done = subprocess.run(
                [*command, str(path.absolute())],
                env=os.environ | settings,
                stdout=subprocess.PIPE,
                check=True,
            )
        results.append(json.loads(done.stdout))
    text = json.dumps(results, indent=2, ensure_ascii=False)
    if options.out:
        options.out.write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
