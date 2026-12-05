# mcp-echo-server

A minimal [Model Context Protocol](https://modelcontextprotocol.io/) (MCP)
server in pure Python — standard library only, no dependencies. It speaks
newline-delimited JSON-RPC 2.0 over stdio, which is the transport most MCP
clients use to launch a local server as a subprocess.

It exists as a small, readable reference for the wire protocol itself:
handshake, tool listing, tool calls, and the standard JSON-RPC error codes,
with no framework in between.

## Requirements

- Python 3.10 or newer. Nothing to install.

## How to run

```sh
python3 mcp_echo_server.py
```

The server reads one JSON object per line from stdin and writes one JSON
object per line to stdout. It runs until stdin closes (EOF). Errors on
individual lines are reported as JSON-RPC errors and never terminate
the server.

## Tools

| Tool   | Arguments            | Returns                              |
|--------|----------------------|--------------------------------------|
| `echo` | `text` (string, required) | The same text, unchanged.       |
| `add`  | `a`, `b` (numbers, required) | The sum, as a text string. |

Tool results use the MCP content format:
`{"content": [{"type": "text", "text": "..."}]}`.

## Example session

An actual session transcript (client lines marked `→`, server replies `←`;
each message is a single line on the wire):

```
→ {"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"example-client","version":"0.1"}}}
← {"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2024-11-05","capabilities":{"tools":{}},"serverInfo":{"name":"mcp-echo-server","version":"1.0.0"}}}
→ {"jsonrpc":"2.0","method":"notifications/initialized"}
→ {"jsonrpc":"2.0","id":2,"method":"tools/list"}
← {"jsonrpc":"2.0","id":2,"result":{"tools":[{"name":"echo","description":"Return the given text unchanged.","inputSchema":{"type":"object","properties":{"text":{"type":"string"}},"required":["text"]}},{"name":"add","description":"Return the sum of two numbers.","inputSchema":{"type":"object","properties":{"a":{"type":"number"},"b":{"type":"number"}},"required":["a","b"]}}]}}
→ {"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"echo","arguments":{"text":"hello"}}}
← {"jsonrpc":"2.0","id":3,"result":{"content":[{"type":"text","text":"hello"}]}}
→ {"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"add","arguments":{"a":1.5,"b":2.25}}}
← {"jsonrpc":"2.0","id":4,"result":{"content":[{"type":"text","text":"3.75"}]}}
→ {"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"add","arguments":{"a":"1","b":2}}}
← {"jsonrpc":"2.0","id":5,"error":{"code":-32602,"message":"Invalid params: 'a' must be a number"}}
→ {"jsonrpc":"2.0","id":6,"method":"bogus/method"}
← {"jsonrpc":"2.0","id":6,"error":{"code":-32601,"message":"Method not found: bogus/method"}}
→ this is not json
← {"jsonrpc":"2.0","id":null,"error":{"code":-32700,"message":"Parse error"}}
```

Try it yourself:

```sh
printf '%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"shell","version":"0"}}}' \
  '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"add","arguments":{"a":2,"b":3}}}' \
  | python3 mcp_echo_server.py
```

## Wiring it into an MCP client

Most MCP clients (Claude Desktop, Claude Code, and other stdio-based
hosts) launch local servers from a JSON config. Add an entry pointing
at the script with your Python interpreter:

```json
{
  "mcpServers": {
    "echo": {
      "command": "python3",
      "args": ["/absolute/path/to/mcp_echo_server.py"]
    }
  }
}
```

For Claude Desktop that config lives in `claude_desktop_config.json`
(macOS: `~/Library/Application Support/Claude/`, Windows:
`%APPDATA%\Claude\`). Restart the client after editing it, and the
`echo` and `add` tools appear alongside the client's built-in tools.
Use an absolute path — the client does not start the server from this
directory.

## Methods and errors

Supported methods: `initialize`, `notifications/initialized` (notification,
no reply), `tools/list`, `tools/call`, and `ping` (empty result `{}`).

| Situation                                            | Error code |
|------------------------------------------------------|------------|
| Malformed JSON line                                  | `-32700` Parse error |
| Valid JSON that is not a request object (e.g. a batch array), or a missing/invalid `method` or `id` | `-32600` Invalid Request |
| Unknown method                                       | `-32601` Method not found |
| Invalid params: missing argument, wrong argument type (JSON booleans are not numbers), arguments not an object, unknown tool | `-32602` Invalid params |

Notifications (requests with no `id`) are never answered, including on
error — that is a JSON-RPC rule, not an omission. Blank lines are ignored.

## Tests

```sh
python3 test_mcp_echo_server.py
```

The suite spawns the real server as a subprocess and covers the handshake,
both tools (including float, negative, empty-string, and unicode inputs),
and the negative cases: malformed JSON, batch-like garbage, unknown
methods and tools, missing arguments, wrong argument types, boolean-as-number,
missing-`id` notifications, and server survival after every error. Every
read has a 5-second timeout, so the suite cannot hang.

## Limits

Honest limits — this is a minimal subset of MCP, not a full implementation:

- **Stdio only.** No HTTP/SSE/streamable-HTTP transport, no authentication.
- **Tools only.** No resources, prompts, sampling, elicitation, roots,
  logging, completion, or pagination.
- **No batch requests.** A JSON array line is rejected with `-32600`.
- `initialize` echoes the client's `protocolVersion` if one is sent and
  otherwise reports `2024-11-05`; it does not negotiate or reject versions.
- No concurrency: messages are handled sequentially, one line at a time,
  which is sufficient for a subprocess stdio server.

## License

MIT — see `LICENSE`.

## Support

If this project saved you time, you can support its development on Ko-fi: https://ko-fi.com/shirebound
