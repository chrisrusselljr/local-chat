"""How fast and steady is the interface with a lot of history?

    python3 -B -m bench.interface [name …]

Uses a scripted model, 1,000 chats and one chat of 600 messages, in the web
engine the app uses. Distances are in pixels: how far the message you were
reading has moved. 0 is ideal.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
import unittest

from tests.support import _chunk, _end
from tests.test_server import ServerTestCase
from tests.test_ui import HELPERS, InterfaceTest

ANSWER = (
    "Here is **reply {n}**. It weighs two options and picks one.\n\n"
    "1. The first option is quick, but harder to undo later.\n"
    "2. The second takes longer and keeps every door open.\n\n"
    "```python\ndef step_{n}(value):\n    total = value * {n}\n    return total\n```\n\n"
    "| Option | Cost | Risk |\n|---|---|---|\n| First | low | high |\n| Second | {n} | low |\n\n"
    "So take the second one, and look again in a week."
)
TOOLS = """
const frame = () => new Promise(requestAnimationFrame);
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const scroller = $("#scroller");
const visit = async (id) => {
  const start = performance.now();
  $(`.chat-row a[href="#${id}"]`).click();
  await until(() => $(".chat-row.selected a")?.getAttribute("href") === "#" + id && all(".message").length > 5);
  await frame(); await frame();
  return performance.now() - start;
};
// The message at the top of the window, and where exactly it is.
const place = () => {
  const top = scroller.getBoundingClientRect().top;
  const node = all(".message").find((m) => m.getBoundingClientRect().bottom > top + 60);
  return { text: node.textContent.slice(0, 60), y: node.getBoundingClientRect().top - top };
};
const moved = (before) => {
  const node = all(".message").find((m) => m.textContent.startsWith(before.text));
  return node ? Math.round(Math.abs(node.getBoundingClientRect().top - scroller.getBoundingClientRect().top - before.y)) : "lost";
};
const readUp = async (screens) => {
  for (let i = 0; i < screens * 4; i++) { scroller.scrollTop -= scroller.clientHeight / 4; await frame(); }
  await pause(250);
};
"""


class Bench(ServerTestCase):
    def setUp(self):
        super().setUp()
        InterfaceTest.setUpClass()
        started = time.time()
        with self.store._lock, self.store._db as db:
            for n in range(1000):
                when = started - n * 3600
                db.execute(
                    "INSERT INTO chats (id, title, created, updated) VALUES (?, ?, ?, ?)",
                    (f"{n:032x}", f"Chat number {n}", when, when),
                )
                count = 600 if n == 0 else 20
                rows = []
                for m in range(count):
                    text = (
                        f"Question {m} of chat {n}: which way?"
                        if m % 2 == 0
                        else ANSWER.format(n=m)
                    )
                    if (n, m) == (3, 4):
                        text = "Where did the heron nest?"
                    parts = json.dumps([{"type": "text", "text": text}])
                    rows.append(
                        (
                            f"{n:032x}",
                            "user" if m % 2 == 0 else "assistant",
                            parts,
                            '{"status": "done"}',
                            text,
                            when,
                        )
                    )
                db.executemany(
                    "INSERT INTO messages (chat_id, role, parts, meta, text, created) VALUES (?, ?, ?, ?, ?, ?)",
                    rows,
                )
        self.long, self.other = f"{0:032x}", f"{1:032x}"

    def play(self, script: str) -> dict:
        script = "\n// reload\n".join(
            HELPERS
            + TOOLS
            + f'const LONG = "{self.long}", OTHER = "{self.other}";'
            + part
            for part in script.split("\n// reload\n")
        )
        with tempfile.NamedTemporaryFile("w", suffix=".js") as file:
            file.write(script)
            file.flush()
            done = subprocess.run(
                ["build/webview", f"http://{self.host}/", file.name],
                capture_output=True,
                text=True,
                timeout=60,
            )
        if done.returncode:
            return {"failed": done.stdout.strip()[-160:]}
        return json.loads(done.stdout.strip().splitlines()[-1])

    def test_all(self):
        for name in sys.argv[1:] or SCRIPTS:
            script = SCRIPTS[name]
            self.model.steps = (
                [slowly("Fresh words. " + ANSWER.format(n=7) * 12)]
                if "stream" in name
                else []
            )
            print(f"{name:12}", json.dumps(self.play(script)), flush=True)
        clock = time.perf_counter()
        for _ in range(10):
            self.call("GET", "/api/chats?q=heron")
        print(
            "search over 20,000 messages:",
            round((time.perf_counter() - clock) * 100),
            "ms",
        )


def slowly(text: str):
    """About 250 small pieces a second, five times faster than the real model."""

    def pieces():
        for start in range(0, len(text), 4):
            time.sleep(0.004)
            yield _chunk(content=text[start : start + 4])
        yield _end("stop")

    return pieces()


SCRIPTS = {
    "speed": """
        await until(() => $(`.chat-row a[href="#${LONG}"]`));
        const long = [], other = [];
        for (let i = 0; i < 5; i++) { other.push(await visit(OTHER)); long.push(await visit(LONG)); }
        const median = (list) => Math.round(list.sort((a, b) => a - b)[list.length >> 1]);
        return JSON.stringify({ "open long chat ms": median(long), "open short chat ms": median(other), "nodes": all("*").length });
    """,
    "refresh": """
        await until(() => $(`.chat-row a[href="#${LONG}"]`)); await visit(LONG);
        await readUp(6); sessionStorage.setItem("place", JSON.stringify(place()));
// reload
        await until(() => all(".message").length > 5); await pause(600);
        const reading = moved(JSON.parse(sessionStorage.getItem("place")));
        scroller.scrollTop = 1e9; await pause(300);
        return JSON.stringify({ "moved while reading": reading });
    """,
    "refresh deep": """
        await until(() => $(`.chat-row a[href="#${LONG}"]`)); await visit(LONG);
        await readUp(45); sessionStorage.setItem("place", JSON.stringify(place()));
// reload
        await until(() => all(".message").length > 5); await pause(600);
        return JSON.stringify({ "moved while reading far back": moved(JSON.parse(sessionStorage.getItem("place"))) });
    """,
    "refresh end": """
        await until(() => $(`.chat-row a[href="#${LONG}"]`)); await visit(LONG);
// reload
        await until(() => all(".message").length > 5); await pause(600);
        return JSON.stringify({ "distance from the end": Math.round(scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight) });
    """,
    "switch": """
        await until(() => $(`.chat-row a[href="#${LONG}"]`)); await visit(LONG);
        await readUp(6); const before = place();
        await visit(OTHER); await visit(LONG); await pause(300);
        return JSON.stringify({ "moved after visiting another chat": moved(before) });
    """,
    "earlier": """
        await until(() => $(`.chat-row a[href="#${LONG}"]`)); await visit(LONG);
        let worst = 0, before = all(".message").length;
        for (let i = 0; i < 400 && all(".message").length < 200; i++) {
          const held = place(), top = scroller.scrollTop, count = all(".message").length;
          scroller.scrollTop -= 150; await frame(); await frame();
          const now = moved(held); if (all(".message").length > count) worst = Math.max(worst, Math.abs(now - 150));
        }
        return JSON.stringify({ "worst jump when earlier messages load": worst, "messages loaded": all(".message").length });
    """,
    "resize": """
        await until(() => $(`.chat-row a[href="#${LONG}"]`)); await visit(LONG);
        await readUp(6); const before = place();
        $("#hide-sidebar").click(); await pause(500); const narrow = moved(before);
        document.querySelector("main").style.maxWidth = "520px"; await pause(400);
        return JSON.stringify({ "moved when the sidebar hides": narrow, "moved when the window narrows": moved(before) });
    """,
    "stream": """
        await until(() => $(`.chat-row a[href="#${OTHER}"]`)); await visit(OTHER);
        const gaps = [], typing = []; let last = performance.now(), on = true;
        (async () => { while (on) { await frame(); const now = performance.now(); gaps.push(now - last); last = now; } })();
        send("Go"); await until(() => $("#send[data-stops]")); await pause(500);
        for (let i = 0; i < 40; i++) { const start = performance.now(); type("x".repeat(i + 1)); await frame(); typing.push(performance.now() - start); await pause(25); }
        type(""); await pause(300);
        const away = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight;
        await readUp(1); const before = place(); await pause(1500); const drift = moved(before);
        await until(() => !$("#send[data-stops]")); on = false;
        gaps.sort((a, b) => a - b); typing.sort((a, b) => a - b);
        return JSON.stringify({ "distance from the end while following": Math.round(away), "moved while reading as it writes": drift,
          "slowest frame ms": Math.round(gaps.at(-1)), "slow frames %": +(100 * gaps.filter((g) => g > 34).length / gaps.length).toFixed(1),
          "typing delay ms (95th)": Math.round(typing[Math.floor(typing.length * 0.95)]) });
    """,
    "tidy up": """
        await until(() => all(".chat-row").length === 1000);
        const click = (row, keys) => row.querySelector("a").dispatchEvent(new MouseEvent("click", { ...keys, bubbles: true, cancelable: true }));
        const time = async (act, check) => { const start = performance.now(); act(); await until(check); await frame(); return Math.round(performance.now() - start); };
        click(all(".chat-row")[100], { metaKey: true });
        const pick = await time(() => click(all(".chat-row")[299], { shiftKey: true }), () => all(".picked").length === 200);
        const archive = await time(() => button("Archive").click(), () => all(".chat-row").length === 800);
        const undo = await time(() => button("Undo").click(), () => all(".chat-row").length === 1000);
        const search = await time(() => { $("#search").value = "heron"; $("#search").dispatchEvent(new Event("input")); }, () => all(".chat-row").length === 1);
        return JSON.stringify({ "pick 200 chats ms": pick, "archive them ms": archive, "undo ms": undo, "search as you type ms": search });
    """,
    "find": """
        await until(() => $(`.chat-row a[href="#${LONG}"]`));
        $("#search").value = "heron nest"; $("#search").dispatchEvent(new Event("input"));
        await until(() => all(".chat-row").length === 1); $(".chat-row a").click();
        await until(() => all(".message").length > 5); await pause(500);
        const hit = all(".message").find((m) => m.textContent.includes("heron")), box = hit.getBoundingClientRect(), view = scroller.getBoundingClientRect();
        return JSON.stringify({ "found words on screen": box.top >= view.top && box.bottom <= view.bottom });
    """,
}

if __name__ == "__main__":
    unittest.main(argv=["bench"], defaultTest="Bench.test_all", verbosity=0)
