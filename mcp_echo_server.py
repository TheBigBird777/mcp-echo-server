#!/usr/bin/env python3
"""Minimal MCP server over stdio: newline-delimited JSON-RPC 2.0.

Stdlib only. Two tools: ``echo`` and ``add``. See README.md.
"""
import json
import sys

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "mcp-echo-server", "version": "1.0.0"}

TOOLS = [
    {
        "name": "echo",
        "description": "Return the given text unchanged.",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    },
    {
        "name": "add",
        "description": "Return the sum of two numbers.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "a": {"type": "number"},
                "b": {"type": "number"},
            },
            "required": ["a", "b"],
        },
    },
]


class RpcError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def _is_number(value):
    # bool is a subclass of int in Python; JSON true/false is not a number.
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _text_result(text):
    return {"content": [{"type": "text", "text": text}]}


def call_tool(params):
    if not isinstance(params, dict):
        raise RpcError(-32602, "Invalid params: tools/call requires an object")
    name = params.get("name")
    if not isinstance(name, str) or not name:
        raise RpcError(-32602, "Invalid params: tool name is required")
    args = params.get("arguments", {})
    if not isinstance(args, dict):
        raise RpcError(-32602, "Invalid params: arguments must be an object")

    if name == "echo":
        if "text" not in args:
            raise RpcError(-32602, "Invalid params: missing argument 'text'")
        if not isinstance(args["text"], str):
            raise RpcError(-32602, "Invalid params: 'text' must be a string")
        return _text_result(args["text"])

    if name == "add":
        for key in ("a", "b"):
            if key not in args:
                raise RpcError(-32602, f"Invalid params: missing argument '{key}'")
            if not _is_number(args[key]):
                raise RpcError(-32602, f"Invalid params: '{key}' must be a number")
        total = args["a"] + args["b"]
        # Keep integral results integral (2 + 3 -> "5", not "5.0");
        # float inputs naturally produce a float sum.
        if isinstance(total, float) and total.is_integer() and not any(
            isinstance(args[k], float) for k in ("a", "b")
        ):
            total = int(total)
        return _text_result(str(total))

    raise RpcError(-32602, f"Invalid params: unknown tool '{name}'")


def handle(request):
    """Return a response dict, or None for notifications (never replied to)."""
    if not isinstance(request, dict):
        raise RpcError(-32600, "Invalid Request: expected a JSON object")
    method = request.get("method")
    if not isinstance(method, str) or not method:
        raise RpcError(-32600, "Invalid Request: 'method' must be a string")

    is_notification = "id" not in request
    req_id = request.get("id")
    # JSON-RPC ids must be string/number/null; anything else is invalid.
    if not is_notification and req_id is not None and not (
        isinstance(req_id, (str, int, float)) and not isinstance(req_id, bool)
    ):
        raise RpcError(-32600, "Invalid Request: 'id' must be a string or number")

    params = request.get("params")
    if params is not None and not isinstance(params, dict):
        # Notifications swallow errors silently per JSON-RPC; requests get -32602.
        if is_notification:
            return None
        raise RpcError(-32602, "Invalid params: expected an object")

    try:
        if method == "notifications/initialized":
            return None
        if is_notification:
            # Unknown/other notifications are ignored, never answered.
            return None
        if method == "initialize":
            client_version = (params or {}).get("protocolVersion")
            version = client_version if isinstance(client_version, str) and client_version else PROTOCOL_VERSION
            result = {
                "protocolVersion": version,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            result = call_tool(params)
        else:
            raise RpcError(-32601, f"Method not found: {method}")
    except RpcError:
        if is_notification:
            return None
        raise
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def send(obj, out):
    out.write(json.dumps(obj, separators=(",", ":")) + "\n")
    out.flush()


def main(stdin=None, stdout=None):
    stdin = stdin if stdin is not None else sys.stdin
    stdout = stdout if stdout is not None else sys.stdout
    for line in stdin:
        if not line.strip():
            continue  # blank lines are ignored, not errors
        try:
            try:
                request = json.loads(line)
            except (json.JSONDecodeError, ValueError):
                send({"jsonrpc": "2.0", "id": None,
                      "error": {"code": -32700, "message": "Parse error"}}, stdout)
                continue
            try:
                response = handle(request)
            except RpcError as exc:
                # Notifications (no id key on a well-formed object) get no reply.
                if isinstance(request, dict) and "id" not in request:
                    continue
                req_id = request.get("id") if isinstance(request, dict) else None
                send({"jsonrpc": "2.0", "id": req_id,
                      "error": {"code": exc.code, "message": exc.message}}, stdout)
                continue
            if response is not None:
                send(response, stdout)
        except Exception:  # last-resort guard: one bad line must never kill the loop
            try:
                send({"jsonrpc": "2.0", "id": None,
                      "error": {"code": -32603, "message": "Internal error"}}, stdout)
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
