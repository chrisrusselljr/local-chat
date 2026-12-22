import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from localchat import config
from localchat import model as model_module
from localchat.model import Cancel, Cancelled, Model, ModelError

from .support import TestCase


class LlamaServer(BaseHTTPRequestHandler):
    """Answers like llama-server, with a few ways to misbehave."""

    key = ""

    def do_GET(self):
        if self.path != "/health" and self.headers["Authorization"] != self.key:
            return self.answer({"error": {"message": "Invalid key"}}, 401)
        settings = {"default_generation_settings": {"n_ctx": 4096}}
        props = settings | {"model_path": "/m/Fake-7B-Q4_K_M.gguf"}
        self.answer({"status": "ok"} if self.path == "/health" else props)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        prompt = body["messages"][-1]["content"]
        if prompt == "too long":
            return self.answer({"error": {"message": "Too long."}}, 400)
        self.send_response(200)
        self.end_headers()
        self.send({"choices": [{"delta": {"content": "Hel"}}]})
        if prompt == "half a line":
            return self.wfile.write(b'data: {"choices": [')
        if prompt == "hang":
            time.sleep(5)
        if prompt != "die":
            self.send({"choices": [{"delta": {"content": "lo"}}]})
            self.wfile.write(b"data: [DONE]\n\n")

    def send(self, chunk: dict):
        self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        self.wfile.flush()

    def answer(self, data: dict, status: int = 200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class ModelTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        config.API_KEY.write_text("our-key")
        LlamaServer.key = "Bearer our-key"
        server = ThreadingHTTPServer(("127.0.0.1", 0), LlamaServer)
        server.daemon_threads = True
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        patcher = patch.object(config, "MODEL_PORT", server.server_port)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.model = Model()
        self.model._bring_up()

    def ask(self, prompt: str, cancel=None) -> str:
        request = {"messages": [{"role": "user", "content": prompt}]}
        return self.model.complete(request, Cancel() if cancel is None else cancel)

    def test_a_running_server_is_reused_and_described(self):
        status = self.model.status()
        self.assertEqual((status["state"], status["name"]), ("ready", "Fake 7B"))
        self.assertEqual(status["context"], 4096)

    def test_someone_elses_server_is_not_used(self):
        LlamaServer.key = "Bearer another-key"
        self.model._bring_up()
        self.assertIn("Another program", self.model.status()["detail"])

    def test_words_arrive_and_problems_are_explained(self):
        self.assertEqual(self.ask("hi"), "Hello")
        self.assertRaisesRegex(ModelError, "Too long.", self.ask, "too long")
        self.assertRaisesRegex(ModelError, "stopped unexpectedly", self.ask, "die")
        self.assertRaisesRegex(ModelError, "not responding", self.ask, "half a line")
        with patch.object(config, "MODEL_PORT", 1):  # Nobody is there.
            with self.assertRaisesRegex(ModelError, "not responding"):
                self.model.count_tokens({"messages": []})

    def test_stop_interrupts_a_silent_model_at_once(self):
        cancel, started = Cancel(), time.monotonic()
        threading.Timer(0.2, cancel.set).start()
        self.assertRaises(Cancelled, self.ask, "hang", cancel)
        self.assertLess(time.monotonic() - started, 1)

    def test_a_model_started_elsewhere_is_not_swapped_out(self):
        self.assertRaisesRegex(ModelError, "another program", self.model.switch, "x")


class FirstLaunchTest(TestCase):
    def test_it_waits_for_a_model_and_starts_once_there_is_one(self):
        model = Model()
        with (
            patch.object(model, "_reachable", return_value=False),
            patch.object(model, "restart") as restart,
            patch.object(model_module.shutil, "which", return_value="/bin/true"),
        ):
            model._bring_up()
            self.assertEqual(model.status()["state"], "missing")
            restart.assert_not_called()
            (config.MODELS / "New-7B.gguf").write_bytes(b"x")
            model.status()
            restart.assert_called_once()
