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

from tests.support import slowly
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
CODE = "".join(
    f"def step_{n}(value):\n    return value * {n}  # and a note\n\n"
    for n in range(900)
)
LONG_LINE = "result = " + " + ".join(f"value_{n}" for n in range(60))
HAIRY = (
    "Paste this:\n\n```markdown\n# Task\nFix the *queue*. Keep `run()` as it is.\n\n"
    f"```python\ndef run():\n    {LONG_LINE}\n    return result\n```\n\n"
    "Answer like this:\n```\nfile: change\n```\n\n- [ ] Tests pass\n```\n\n"
    "1. Then **run** it:\n\n   ```bash\n   make test && echo "
    + "word " * 60
    + "\n   ```\n\n"
    "2. Look at the `result`:\n\n   | Name | Value |\n   |---|---|\n   | a | 1 |\n   | b | 2 |\n\n"
    f"```js\nconst a = `one ${{two}}`;\n// {LONG_LINE}\nfunction b() {{\n  return a;\n}}\n```\n\n"
) * 4
# What 400 steps leave behind.
JOB = [
    part
    for n in range(400)
    for part in (
        {"type": "thinking", "text": f"Now file {n}. " * 40, "seconds": 2},
        {"type": "tool", "id": f"{n}", "name": "read_file", "args": "{}"}
        | {"title": f"Read file {n}", "status": "done", "detail": ""}
        | {"result": f"{n:4}  value = compute(value)\n" * 400, "seconds": 0.1},
    )
] + [{"type": "text", "text": ANSWER.format(n=1)}]
REPLIES = {
    "stream": "Fresh words. " + ANSWER.format(n=7) * 12,
    "hairy": HAIRY,
    "code": f"Here it is.\n\n```python\n{CODE}```",
}
TOOLS = """
const frame = () => new Promise(requestAnimationFrame);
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
        self.job = self.store.create_chat({"folder": str(self.folder)})["id"]
        self.store.update_chat(self.job, title="Long job")
        self.store.add_message(self.job, "user", [{"type": "text", "text": "Go"}])
        self.store.add_message(self.job, "assistant", JOB, {"status": "done"})

    def play(self, script: str) -> dict:
        script = "\n// reload\n".join(
            HELPERS
            + TOOLS
            + f'const LONG = "{self.long}", OTHER = "{self.other}", JOB = "{self.job}";'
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
            self.model.steps = [slowly(REPLIES[name])] if name in REPLIES else []
            print(f"{name:12}", json.dumps(self.play(script)), flush=True)
        clock = time.perf_counter()
        for _ in range(10):
            self.call("GET", "/api/chats?q=heron")
        print(
            "search over 20,000 messages:",
            round((time.perf_counter() - clock) * 100),
            "ms",
        )


SCRIPTS = {
    "speed": """
        await until(() => $(`.chat-row a[href="#${LONG}"]`));
        const long = [], other = [];
        for (let i = 0; i < 5; i++) { other.push(await visit(OTHER)); long.push(await visit(LONG)); }
        const median = (list) => Math.round(list.sort((a, b) => a - b)[list.length >> 1]);
        return JSON.stringify({ "open long chat ms": median(long), "open short chat ms": median(other), "nodes": all("*").length });
    """,
    "job": """
        await until(() => $(`.chat-row a[href="#${JOB}"]`)); await visit(OTHER);
        const open = async () => {
          const start = performance.now();
          $(`.chat-row a[href="#${JOB}"]`).click();
          await until(() => all(".step").length > 700); await frame(); await frame();
          return Math.round(performance.now() - start);
        };
        const first = await open(); await visit(OTHER); const again = await open();
        const gaps = []; let last = performance.now(), on = true;
        (async () => { while (on) { await frame(); const now = performance.now(); gaps.push(now - last); last = now; } })();
        send("Go"); await until(() => all(".assistant").length === 2); await settled(); on = false;
        return JSON.stringify({ "open ms": first, "again ms": again, "slowest frame in the next reply ms": Math.round(Math.max(...gaps)), "nodes": all("*").length });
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
    "hairy": """
        await until(() => $(`.chat-row a[href="#${OTHER}"]`)); await visit(OTHER);
        send("Go"); await until(() => $(".assistant:last-child pre")?.textContent.length > 700);
        const pre = $(".assistant:last-child pre"), code = pre.closest(".code"), width = code.offsetWidth;
        const wide = () => all(".assistant:last-child pre").find((p) => p.scrollWidth > p.clientWidth + 50);
        // Pick some words, and scroll another block sideways, while it goes on writing.
        const walker = document.createTreeWalker(pre, NodeFilter.SHOW_TEXT), range = document.createRange();
        range.selectNodeContents(walker.nextNode()); getSelection().removeAllRanges(); getSelection().addRange(range);
        const chosen = getSelection().toString();
        const block = await until(wide); block.scrollLeft = 80; const still = block;
        const gaps = []; let last = performance.now(), height = scroller.scrollHeight, shrank = 0, most = 0, widths = new Set([width]);
        while ($("#send[data-stops]")) {
          await frame();
          const now = performance.now(), next = scroller.scrollHeight; gaps.push(now - last); last = now;
          if (next < height) { shrank++; most = Math.max(most, height - next); }
          height = next; all(".assistant:last-child .prose > div > .code").forEach((c) => widths.add(c.offsetWidth));
        }
        gaps.sort((a, b) => a - b);
        return JSON.stringify({ "words stay selected": Boolean(chosen) && getSelection().toString() === chosen, "sideways scroll stays": still.isConnected && still.scrollLeft === 80,
          "times the page shrank": shrank, "largest jump px": most, "block widths seen": widths.size,
          "frame ms (95th)": Math.round(gaps[Math.floor(gaps.length * 0.95)]), "slowest": Math.round(gaps.at(-1)) });
    """,
    "code": """
        await until(() => $(`.chat-row a[href="#${OTHER}"]`)); await visit(OTHER);
        const wheel = (by, times) => webkit.messageHandlers.trackpad.postMessage({ x: 640, y: 400, by, times });
        send("Go"); await until(() => $(".assistant:last-child pre")?.offsetHeight > scroller.clientHeight * 1.5);
        const result = {};
        for (const [name, by, times] of [["slow", 3, 40], ["fast", 25, 40]]) {
          $("#to-bottom").click(); await pause(200);
          const pre = $(".assistant:last-child pre"), start = pre.getBoundingClientRect().top;
          await wheel(by, times); await pause(100);
          const now = $(".assistant:last-child pre").getBoundingClientRect().top;
          result[`${name} scroll up: moved of ${by * times}`] = Math.round(now - start);
          await pause(600);
          result[`${name}: drift afterwards`] = Math.round($(".assistant:last-child pre").getBoundingClientRect().top - now);
        }
        $("#to-bottom").click();
        const gaps = []; let last = performance.now(), same = $(".assistant:last-child pre"), kept = true;
        for (let i = 0; i < 90; i++) { await frame(); const now = performance.now(); gaps.push(now - last); last = now; kept &&= same.isConnected; }
        gaps.sort((a, b) => a - b);
        const length = $(".assistant:last-child pre").textContent.length;
        return JSON.stringify({ ...result, "block stays the same element": kept, "frame ms (95th)": Math.round(gaps[85]), "code characters": length });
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
