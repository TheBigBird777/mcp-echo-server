#!/usr/bin/env python3
"""Tests for mcp_echo_server.py. Run: python3 test_mcp_echo_server.py

Spawns the server as a subprocess and speaks newline-delimited JSON-RPC
to it over pipes. A reader thread + queue gives every read a timeout so
the suite can never hang.
"""
import json
import queue
import subprocess
import sys
import threading
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVER = HERE / "mcp_echo_server.py"
TIMEOUT = 5


class Server:
    def __init__(self):
        self.proc = subprocess.Popen(
            [sys.executable, str(SERVER)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True, bufsize=1,
        )
        self.lines = queue.Queue()
        self._reader = threading.Thread(target=self._pump, daemon=True)
        self._reader.start()
        self._next_id = 0

    def _pump(self):
        for line in self.proc.stdout:
            self.lines.put(line)

    def send_raw(self, text):
        self.proc.stdin.write(text + "\n")
        self.proc.stdin.flush()

    def send(self, method, params=None, req_id="auto"):
        self._next_id += 1
        msg = {"jsonrpc": "2.0", "method": method}
        if req_id == "auto":
            msg["id"] = self._next_id
        elif req_id is not None:
            msg["id"] = req_id
        # req_id=None means: omit the id entirely (a notification)
        if params is not None:
            msg["params"] = params
        self.send_raw(json.dumps(msg))
        return msg.get("id")

    def recv(self):
        try:
            line = self.lines.get(timeout=TIMEOUT)
        except queue.Empty:
            raise AssertionError("timed out waiting for server response")
        return json.loads(line)

    def request(self, method, params=None):
        req_id = self.send(method, params)
        resp = self.recv()
        assert resp.get("id") == req_id, f"id mismatch: {resp}"
        return resp

    def close(self):
        try:
            self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            self.proc.wait(timeout=TIMEOUT)
        try:
            self.proc.stdout.close()
        except Exception:
            pass


class McpEchoServerTests(unittest.TestCase):
    def setUp(self):
        self.srv = Server()

    def tearDown(self):
        self.srv.close()

    def handshake(self):
        resp = self.srv.request("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "0.1"},
        })
        self.srv.send("notifications/initialized", req_id=None)
        return resp

    # -- happy path ----------------------------------------------------
    def test_initialize_handshake(self):
        resp = self.handshake()
        result = resp["result"]
        self.assertEqual(result["protocolVersion"], "2024-11-05")
        self.assertEqual(result["capabilities"], {"tools": {}})
        self.assertEqual(result["serverInfo"]["name"], "mcp-echo-server")
        self.assertTrue(result["serverInfo"]["version"])

    def test_notification_gets_no_reply(self):
        self.handshake()
        # If the notification had been answered, that answer would be
        # queued ahead of this ping response and the ids would mismatch.
        resp = self.srv.request("ping")
        self.assertEqual(resp["result"], {})

    def test_ping(self):
        self.handshake()
        self.assertEqual(self.srv.request("ping")["result"], {})

    def test_tools_list(self):
        self.handshake()
        tools = {t["name"]: t for t in self.srv.request("tools/list")["result"]["tools"]}
        self.assertEqual(set(tools), {"echo", "add"})
        echo_schema = tools["echo"]["inputSchema"]
        self.assertEqual(echo_schema["properties"]["text"]["type"], "string")
        self.assertEqual(echo_schema["required"], ["text"])
        add_schema = tools["add"]["inputSchema"]
        self.assertEqual(set(add_schema["required"]), {"a", "b"})
        self.assertEqual(add_schema["properties"]["a"]["type"], "number")
        self.assertEqual(add_schema["properties"]["b"]["type"], "number")

    def test_echo(self):
        self.handshake()
        resp = self.srv.request("tools/call", {"name": "echo", "arguments": {"text": "hello"}})
        self.assertEqual(resp["result"], {"content": [{"type": "text", "text": "hello"}]})

    def test_echo_empty_and_unicode(self):
        self.handshake()
        for text in ("", "héllo ✓"):
            resp = self.srv.request("tools/call", {"name": "echo", "arguments": {"text": text}})
            self.assertEqual(resp["result"]["content"][0]["text"], text)

    def test_add_integers(self):
        self.handshake()
        resp = self.srv.request("tools/call", {"name": "add", "arguments": {"a": 2, "b": 3}})
        self.assertEqual(resp["result"], {"content": [{"type": "text", "text": "5"}]})

    def test_add_floats(self):
        self.handshake()
        resp = self.srv.request("tools/call", {"name": "add", "arguments": {"a": 1.5, "b": 2.25}})
        self.assertEqual(resp["result"]["content"][0]["text"], "3.75")

    def test_add_negative_and_zero(self):
        self.handshake()
        resp = self.srv.request("tools/call", {"name": "add", "arguments": {"a": -4, "b": 4}})
        self.assertEqual(resp["result"]["content"][0]["text"], "0")

    # -- protocol / error cases ---------------------------------------
    def test_malformed_json_is_parse_error_and_server_survives(self):
        self.handshake()
        self.srv.send_raw("{not json")
        resp = self.srv.recv()
        self.assertEqual(resp["error"]["code"], -32700)
        self.assertIsNone(resp["id"])
        self.assertEqual(self.srv.request("ping")["result"], {})

    def test_unknown_method(self):
        self.handshake()
        resp = self.srv.request("no/such-method")
        self.assertEqual(resp["error"]["code"], -32601)

    def test_batch_like_garbage_line(self):
        self.handshake()
        self.srv.send_raw("[1, 2, 3]")  # valid JSON, but batches are not supported
        resp = self.srv.recv()
        self.assertIn("error", resp)
        self.assertEqual(resp["error"]["code"], -32600)
        self.assertEqual(self.srv.request("ping")["result"], {})

    def test_scalar_garbage_line(self):
        self.handshake()
        self.srv.send_raw("42")
        resp = self.srv.recv()
        self.assertEqual(resp["error"]["code"], -32600)

    def test_missing_id_is_treated_as_notification(self):
        self.handshake()
        self.srv.send("ping", req_id=None)  # no id -> no reply expected
        resp = self.srv.request("ping")    # this reply must come next
        self.assertEqual(resp["result"], {})

    def test_blank_line_ignored(self):
        self.handshake()
        self.srv.send_raw("")
        self.assertEqual(self.srv.request("ping")["result"], {})

    # -- invalid params ------------------------------------------------
    def _assert_invalid_params(self, params):
        resp = self.srv.request("tools/call", params)
        self.assertEqual(resp["error"]["code"], -32602, resp)

    def test_echo_missing_arg(self):
        self.handshake()
        self._assert_invalid_params({"name": "echo", "arguments": {}})

    def test_echo_wrong_type(self):
        self.handshake()
        self._assert_invalid_params({"name": "echo", "arguments": {"text": 123}})

    def test_add_missing_arg(self):
        self.handshake()
        self._assert_invalid_params({"name": "add", "arguments": {"a": 1}})

    def test_add_wrong_types(self):
        self.handshake()
        self._assert_invalid_params({"name": "add", "arguments": {"a": "1", "b": 2}})
        self._assert_invalid_params({"name": "add", "arguments": {"a": None, "b": 2}})

    def test_add_bool_is_not_a_number(self):
        self.handshake()
        self._assert_invalid_params({"name": "add", "arguments": {"a": True, "b": 2}})

    def test_unknown_tool(self):
        self.handshake()
        self._assert_invalid_params({"name": "nope", "arguments": {}})

    def test_call_arguments_not_an_object(self):
        self.handshake()
        self._assert_invalid_params({"name": "echo", "arguments": "hello"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
