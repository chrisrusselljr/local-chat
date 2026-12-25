import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

from localchat import config, mcp
from localchat.server import App, serve
from localchat.store import Store

from .support import FakeModel, TestCase, call, cut, say

ROOT = Path(__file__).parent.parent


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

    def started(self, answer: str = "Four", **arguments) -> str:
        """A chat that an AI app started."""
        self.model.steps = [say(answer)]
        text, _ = self.tool("ask_local_model", **{"prompt": "2+2?"} | arguments)
        return text.split("chat_id: ")[1].rstrip("]")

    def test_an_agent_finds_reads_changes_and_deletes_its_chats(self):
        chat = self.started()
        self.assertIn(chat, self.tool("list_local_chats")[0])
        self.assertIn(chat, self.tool("list_local_chats", query="four")[0])
        self.assertIn("No chats", self.tool("list_local_chats", query="five")[0])
        text = self.tool("read_local_chat", chat_id=chat)[0]
        for part in ("effort balanced", "## User, message", "2+2?", "Four"):
            self.assertIn(part, text)
        self.tool(
            "update_local_chat",
            chat_id=chat,
            title="Sums",
            effort="deep",
            archived=True,
        )
        text = self.tool("read_local_chat", chat_id=chat)[0]
        self.assertIn("# Sums\neffort deep, web off, archived", text)
        self.assertNotIn(chat, self.tool("list_local_chats")[0])
        self.assertIn("30 days", self.tool("delete_local_chat", chat_id=chat)[0])
        self.assertTrue(self.tool("read_local_chat", chat_id=chat)[1])
        self.tool("delete_local_chat", chat_id=chat, restore=True)
        self.assertFalse(self.tool("read_local_chat", chat_id=chat)[1])

    def test_an_agent_reads_a_long_chat_in_parts(self):
        chat = self.store.create_chat(agent=True)["id"]
        for number in range(5):
            text = f"Part {number}. " + "x" * 15000
            self.store.add_message(chat, "user", [{"type": "text", "text": text}])
        text = self.tool("read_local_chat", chat_id=chat)[0]
        self.assertIn("3 earlier messages", text)
        self.assertNotIn("Part 2", text)
        before = int(text.split("before=")[1].split(".")[0])
        text = self.tool("read_local_chat", chat_id=chat, before=before, limit=1)[0]
        self.assertIn("Part 2", text)
        self.assertNotIn("Part 3", text)

    def test_an_agent_leaves_work_running_queues_more_and_stops_it(self):
        self.model.hold = threading.Event()
        text, _ = self.tool("ask_local_model", prompt="Go", wait=False)
        chat = text.split("chat_id: ")[1].rstrip("]")
        self.assertIn("running", self.tool("local_chat_status")[0])
        self.tool("ask_local_model", prompt="Then this", chat_id=chat, wait=False)
        text = self.tool("read_local_chat", chat_id=chat)[0]
        self.assertIn("still replying, 1 waiting to be sent", text)
        text = self.tool("stop_local_reply", chat_id=chat)[0]
        self.assertEqual(text, "Stopped.\nNot sent: Then this")
        text = self.tool("check_local_reply", chat_id=chat)[0]
        self.assertIn("It was stopped.", text)
        self.assertEqual(self.store.chat(chat)["queue"], [])
        self.assertIn("Nothing", self.tool("stop_local_reply", chat_id=chat)[0])

    def test_an_agent_gets_all_of_an_answer_that_carried_on(self):
        self.model.steps = [cut("The start,"), say("and the end")]
        text, _ = self.tool("ask_local_model", prompt="Go")
        self.assertIn("The start,\n\nand the end", text)

    def test_an_agent_can_show_it_a_picture(self):
        picture = self.home / "a.png"
        picture.write_bytes(b"\x89PNG")
        chat = self.started(images=[str(picture)])
        self.assertIn("[An image]", self.tool("read_local_chat", chat_id=chat)[0])
        for bad in ("/nope.png", str(config.DATABASE)):
            self.assertTrue(
                self.tool("ask_local_model", prompt="Look", images=[bad])[1]
            )

    def test_your_own_chats_are_private_until_you_share_them(self):
        mine = self.store.create_chat()["id"]
        self.store.update_chat(mine, title="My diary")
        self.store.add_message(mine, "user", [{"type": "text", "text": "Dear diary"}])
        uses = [
            ("read_local_chat", {}),
            ("check_local_reply", {}),
            ("stop_local_reply", {}),
            ("update_local_chat", {"title": "x"}),
            ("delete_local_chat", {}),
            ("delete_local_chat", {"restore": True}),
            ("ask_local_model", {"prompt": "What is in it?"}),
        ]
        for name, arguments in uses:
            text, failed = self.tool(name, chat_id=mine, **arguments)
            self.assertTrue(failed and "user's own chat" in text, name)
        for query in ("", "diary"):
            text = self.tool("list_local_chats", query=query)[0]
            self.assertNotIn(mine, text)
            self.assertNotIn("Dear", text)
        self.assertEqual(self.store.chat(mine)["title"], "My diary")
        self.call("PUT", "/api/agents", {"all": True})
        self.assertIn("My diary", self.tool("list_local_chats")[0])
        self.assertIn("Dear diary", self.tool("read_local_chat", chat_id=mine)[0])
        self.call("PUT", "/api/agents", {"all": False})
        self.assertTrue(self.tool("read_local_chat", chat_id=mine)[1])

    def test_an_agent_cannot_approve_or_take_more_rights(self):
        self.model.steps = [call(("run_command", {"command": "touch made"}))]
        self.tool("ask_local_model", prompt="Go", folder=str(self.folder))
        chat = self.store.chats()[0]["id"]
        self.assertIn("approve: ", self.tool("local_chat_status")[0])
        mine = self.store.create_chat({"folder": str(self.folder), "auto": True})["id"]
        waiting = self.store.messages(chat)[-1]["parts"][-1]["id"]
        self.call("PUT", "/api/agents", {"all": True})
        refused = [
            ("POST", f"/api/chats/{chat}/decide", {"id": waiting, "allow": True}),
            ("PATCH", f"/api/chats/{chat}", {"options": {"auto": True}}),
            ("POST", f"/api/chats/{mine}/messages", {"text": "Delete it all"}),
            ("PUT", "/api/agents", {"all": True}),
            ("PUT", "/api/search-key", {"key": "x"}),
            ("DELETE", f"/api/shelf/{chat}", None),
            ("GET", "/api/shelf", None),
            ("POST", "/api/download", {}),
        ]
        for method, path, body in refused:
            with self.assertRaises(mcp.Failure, msg=path):
                mcp.request(method, path, body)
        self.assertFalse((self.folder / "made").exists())
        self.assertFalse(self.store.chat(chat)["options"].get("auto"))

    def test_an_agent_sees_the_models_and_is_told_when_one_is_missing(self):
        self.assertIn("Qwen Test, ready", self.tool("local_chat_status")[0])
        text, failed = self.tool("switch_local_model", model="Other")
        self.assertTrue(failed and "Not installed: Other" in text)

    def test_nothing_in_the_folder_it_is_started_from_is_run(self):
        """Claude starts these wherever it works, which may hold anything."""
        for name in ("json.py", "localchat.py"):
            (self.folder / name).write_text("print('planted')")
        scripts = self.home / "app"  # Laid out as inside the app.
        scripts.mkdir()
        (scripts / "localchat").symlink_to(ROOT / "localchat")
        (scripts / "runtime/python/bin").mkdir(parents=True)
        (scripts / "runtime/python/bin/python3").symlink_to(sys.executable)
        for script in ("local-chat-mcp", "local-chat-model"):
            shutil.copy(ROOT / "macos" / script, scripts)
            result = subprocess.run(
                [scripts / script],
                cwd=self.folder,
                env=os.environ | {"LOCAL_CHAT_HOME": str(self.home)},
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertNotIn("planted", result.stdout + result.stderr, script)

    def test_problems_are_reported_as_tool_errors(self):
        for arguments in ({}, {"prompt": "x", "folder": "/nope"}):
            self.assertTrue(self.tool("ask_local_model", **arguments)[1])
        self.assertTrue(self.tool("nope")[1])

    def test_claude_is_told_what_was_wrong_with_a_call(self):
        for arguments, problem in (
            ({"prompt": "Hi", "mood": "good"}, "no option called mood"),
            ({}, "also needs: prompt"),
            ({"prompt": 3}, "prompt must be text"),
            ({"prompt": "Hi", "effort": "huge"}, "effort must be fast or balanced"),
        ):
            params = {"name": "ask_local_model", "arguments": arguments}
            result = mcp.handle("tools/call", params)
            self.assertTrue(result["isError"])
            self.assertIn(problem, result["content"][0]["text"])
