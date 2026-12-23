import http.client
import json
import socket
import threading
import time
from unittest.mock import patch

from localchat import config, mcp
from localchat.server import App, serve
from localchat.store import Store

from .support import FakeModel, TestCase, call, say


class ServerTestCase(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.store = Store(self.home / "chats.sqlite")
        self.addCleanup(self.store.close)
        self.model = FakeModel()
        self.app = App(self.store, self.model)
        self.server = serve(self.app, 0)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.app.engine.stop_all)
        self.host = f"127.0.0.1:{self.server.server_port}"
        config.ADDRESS.write_text(f"http://{self.host}")

    def request(self, method: str, path: str, body=None, **headers):
        connection = http.client.HTTPConnection(self.host, timeout=5)
        self.addCleanup(connection.close)
        headers = {"Origin": f"http://{self.host}"} | headers
        payload = None if body is None else json.dumps(body)
        connection.request(method, path, payload, headers)
        response = connection.getresponse()
        return response, response.read()

    def call(self, method: str, path: str, body=None) -> tuple[int, dict]:
        response, data = self.request(method, path, body)
        return response.status, json.loads(data)


class ApiTest(ServerTestCase):
    def test_a_whole_conversation(self):
        _, chat = self.call("POST", "/api/chats", {"web": False})
        status, sent = self.call(
            "POST", f"/api/chats/{chat['id']}/messages", {"text": "Hi"}
        )
        self.assertEqual((status, sent["reply"]["meta"]["status"]), (200, "running"))
        self.request("GET", f"/api/chats/{chat['id']}/events")  # Ends with the reply.
        while self.app.engine.active():
            time.sleep(0.01)
        _, chat = self.call("GET", f"/api/chats/{chat['id']}")
        self.assertEqual(chat["messages"][-1]["parts"][0]["text"], "Done.")
        response, _ = self.request("GET", f"/api/chats/{chat['id']}/events")
        self.assertEqual(response.status, 204)

    def test_starting_does_not_wait_for_the_network(self):
        with patch("socket.getfqdn", side_effect=AssertionError):
            server = serve(self.app, 0)
        server.shutdown()
        server.server_close()

    def test_other_websites_are_refused(self):
        for headers in ({"Origin": "https://evil.com"}, {"Host": "evil.com"}):
            response, _ = self.request("GET", "/api/chats", **headers)
            self.assertEqual(response.status, 403)

    def test_a_request_hidden_inside_a_refused_one_is_not_read(self):
        hidden = (
            f"POST /api/chats HTTP/1.1\r\nHost: {self.host}\r\n"
            f"Origin: http://{self.host}\r\nContent-Length: 2\r\n\r\n{{}}"
        )
        outer = (
            f"POST /x HTTP/1.1\r\nHost: {self.host}\r\nOrigin: https://evil.com\r\n"
            f"Content-Length: {len(hidden)}\r\n\r\n{hidden}"
        )
        with socket.create_connection(self.server.server_address, 5) as connection:
            connection.sendall(outer.encode())
            answer = b"".join(iter(lambda: connection.recv(4096), b""))
        self.assertEqual(answer.count(b"HTTP/1.1"), 1)
        self.assertEqual(self.store.chats(), [])

    def test_a_new_folder_asks_first_again(self):
        options = {"folder": str(self.folder), "auto": True}
        _, chat = self.call("POST", "/api/chats", options)
        address = f"/api/chats/{chat['id']}"
        _, chat = self.call("PATCH", address, {"options": {"thinking": "deep"}})
        self.assertTrue(chat["options"]["auto"])
        change = {"options": {"folder": str(self.home)}}
        _, chat = self.call("PATCH", f"/api/chats/{chat['id']}", change)
        self.assertFalse(chat["options"]["auto"])

    def test_files_outside_the_web_folder_are_not_served(self):
        self.assertEqual(self.request("GET", "/")[0].status, 200)
        for path in ("/../config.py", "/%2e%2e/config.py", "/images/../chats.sqlite"):
            self.assertEqual(self.request("GET", path)[0].status, 404, path)

    def test_bad_input_is_explained(self):
        _, chat = self.call("POST", "/api/chats", {})
        messages = f"/api/chats/{chat['id']}/messages"
        cases = [
            ("POST", messages, {"text": " "}, 400),
            ("POST", "/api/chats", {"folder": "/nope"}, 400),
            ("POST", "/api/chats", {"thinking": "hard"}, 400),
            ("POST", "/api/images", {"type": "text/html", "data": ""}, 400),
            ("GET", "/api/chats/unknown", None, 404),
        ]
        for method, path, body, expected in cases:
            status, answer = self.call(method, path, body)
            self.assertEqual(status, expected, path)
            self.assertTrue(answer["error"].endswith("."))

    def test_the_model_is_not_switched_in_the_middle_of_a_reply(self):
        self.model.hold = threading.Event()
        _, chat = self.call("POST", "/api/chats", {})
        self.call("POST", f"/api/chats/{chat['id']}/messages", {"text": "Hi"})
        self.assertEqual(self.call("PUT", "/api/model", {"id": "x"})[0], 409)


class McpTest(ServerTestCase):
    def tool(self, name: str, **arguments) -> tuple[str, bool]:
        params = {"name": name, "arguments": arguments}
        result = mcp.handle("tools/call", params)
        return result["content"][0]["text"], result["isError"]

    def test_claude_gets_an_answer_and_can_follow_up(self):
        self.model.steps = [say("Four"), say("Eight")]
        text, failed = self.tool("ask_local_model", prompt="2+2?")
        self.assertFalse(failed)
        self.assertTrue(text.startswith("Four\n\n[chat_id: "))
        chat = text.split("chat_id: ")[1].rstrip("]")
        self.assertIn(
            "Eight", self.tool("ask_local_model", prompt="Double", chat_id=chat)[0]
        )
        self.assertEqual(len(self.store.messages(chat)), 4)

    def test_it_says_when_you_need_to_approve_something(self):
        self.model.steps = [call(("run_command", {"command": "ls"}))]
        text, _ = self.tool("ask_local_model", prompt="Go", folder=str(self.folder))
        self.assertIn("Waiting for the user to approve", text)

    def test_problems_are_reported_as_tool_errors(self):
        for arguments in ({}, {"prompt": "x", "folder": "/nope"}):
            self.assertTrue(self.tool("ask_local_model", **arguments)[1])
        self.assertTrue(self.tool("nope")[1])

    def test_claude_is_told_what_was_wrong_with_a_call(self):
        for arguments, problem in (
            ({"prompt": "Hi", "mood": "good"}, "no option called mood"),
            ({}, "also needs: prompt"),
        ):
            params = {"name": "ask_local_model", "arguments": arguments}
            result = mcp.handle("tools/call", params)
            self.assertTrue(result["isError"])
            self.assertIn(problem, result["content"][0]["text"])
