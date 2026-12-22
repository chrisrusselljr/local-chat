"""When the model writes a prompt for you, does one click copy all of it?

    python3 -B -m bench.prompts replies.json    ask the model, save its replies
    python3 -B -m bench.prompts --check replies.json    draw them and press Copy

Each request fixes the prompt's first and last line, so a complete copy can be
recognised. Asking needs Local Chat to be open. Your chats are not touched.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from bench import attach, politely
from localchat.history import History
from localchat.store import Store

FIRST, LAST = "# Task", "Report what you changed."
TOPICS = [
    "fix a race condition in a Python job queue. Include the current code and the failing test",
    "add dark mode to a React settings page. Include a short example of the CSS variables",
    "set up a GitHub Actions workflow. Show the YAML you expect and the commands to check it",
    "review a SwiftUI view for performance. Include the view",
    "write a README. Include the install commands and a usage example",
    "migrate a SQLite table. Include the old and the new schema",
    "return its answer as JSON. Include the exact output format as an example",
    "build a small command-line tool. Include example commands with their expected output",
]
REQUEST = (
    "Write a prompt I can paste into Claude Code, asking it to {topic}. Use Markdown with "
    f"headings. The prompt's first line must be “{FIRST}” and its last line “{LAST}”"
)
CHECK = """
let copied;
Object.defineProperty(navigator, "clipboard", { value: { writeText: async (text) => (copied = text) } });
const results = [];
for (let n = 1; n <= COUNT; n++) {
  send("Go");
  await until(() => all(".assistant .retry").length && all(".assistant").length === n && $(".assistant:last-child .retry"));
  results.push(all(".assistant:last-child .code > header button").map((button) => (button.click(), copied)));
}
return JSON.stringify(results);
"""


def write_replies(path: str) -> None:
    model, replies = attach(), []
    with tempfile.TemporaryDirectory() as folder:
        store = Store(Path(folder) / "chats.sqlite")
        history = History(store, model, store.create_chat({})["id"], [], "low")
        for topic in TOPICS:
            text = REQUEST.format(topic=topic)
            message = {
                "id": 1,
                "role": "user",
                "meta": {},
                "parts": [{"type": "text", "text": text}],
            }
            request = history._request([message]) | history.without_thinking
            replies.append(
                politely(
                    lambda cancel: model.complete(
                        request | {"max_tokens": 1500, "seed": 1}, cancel
                    )
                )
            )
            print(f"  {len(replies)}/{len(TOPICS)}", flush=True)
    Path(path).write_text(
        json.dumps({"model": model.name, "replies": replies}, indent=1)
    )


def check(path: str) -> None:
    from tests.support import say
    from tests.test_ui import HELPERS, InterfaceTest

    saved = json.loads(Path(path).read_text())
    replies = saved["replies"]
    page = InterfaceTest("test_search_shows_matching_chats")
    page.setUpClass()
    page.setUp()
    page.model.steps = [say(reply) for reply in replies]
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".js") as file:
            file.write(HELPERS + CHECK.replace("COUNT", str(len(replies))))
            file.flush()
            command = ["build/webview", f"http://{page.host}/", file.name]
            shown = subprocess.run(command, capture_output=True, text=True, timeout=20)
    finally:
        page.doCleanups()
    if shown.returncode:
        sys.exit(shown.stdout)
    whole = 0
    for topic, reply, copies in zip(TOPICS, replies, json.loads(shown.stdout)):
        complete = any(
            c.strip().startswith(FIRST) and c.strip().endswith(LAST) for c in copies
        )
        whole += complete
        ended = LAST in reply
        note = (
            ""
            if complete
            else f"  {len(copies)} blocks" + ("" if ended else ", never finished")
        )
        print(f"  {'✓' if complete else '✗'} {topic[:60]}{note}")
    print(
        f"{saved['model']}: one click copies the whole prompt in {whole}/{len(TOPICS)}"
    )


if __name__ == "__main__":
    check(sys.argv[2]) if sys.argv[1] == "--check" else write_replies(sys.argv[1])
