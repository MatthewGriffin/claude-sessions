"""A stand-in MCP server over stdio, for the tool tests: it adds numbers, and fails on request."""
import json
import os
import sys

TOOLS = [{"name": "add", "description": "Add two numbers.", "inputSchema": {"type": "object", "properties": {
    "a": {"type": "number"}, "b": {"type": "number"}}}},
    {"name": "where", "description": "Where it runs, and its GREETING.", "inputSchema": {"type": "object", "properties": {}}}]

for line in sys.stdin:
    message = json.loads(line)
    if "id" not in message:
        continue
    method, params, error = message["method"], message.get("params") or {}, None
    if method == "initialize":
        result = {"protocolVersion": params["protocolVersion"], "capabilities": {"tools": {}}, "serverInfo": {"name": "fake", "version": "1"}}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif params.get("name") == "shot":  # Four screenshots, as an attachment reader gives them.
        picture = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhWpuRQAAAABJRU5ErkJggg=="
        result = {"content": [{"type": "image", "mimeType": "image/png", "data": picture}] * 4}
    elif params.get("name") == "add":
        result = {"content": [{"type": "text", "text": str(params["arguments"]["a"] + params["arguments"]["b"])}]}
    elif params.get("name") == "where":
        result = {"content": [{"type": "text", "text": f"{os.getcwd()} {os.environ.get('GREETING', '')}"}]}
    else:
        result, error = None, {"code": -32602, "message": "No such tool"}
    print(json.dumps({"jsonrpc": "2.0", "id": message["id"], **({"error": error} if error else {"result": result})}), flush=True)
