"""A stand-in for llama.cpp's server, for the local session tests. It takes the same options, wants the
same key and streams replies the same way. What it replies depends on the last message:

  a user message "read NAME"   asks to read that file, then repeats what came back
  "slow"                       writes a word and then nothing for a long time
  "full"                       refuses, as llama.cpp does when the conversation doesn't fit
  "loop"                       asks to list the files again and again
  anything else                "You said: ..."
"""
import http.server
import json
import os
import sys
import time

arguments = sys.argv[1:]
port = int(arguments[arguments.index("--port") + 1])
key = os.environ.get("LLAMA_API_KEY", "")


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def refuse(self, status, text):
        self.send_response(status)
        self.send_header("Content-Length", str(len(text)))
        self.end_headers()
        self.wfile.write(text.encode())

    def do_GET(self):
        self.refuse(200, "ok") if self.path == "/health" else self.refuse(404, "no")

    def do_POST(self):
        if not key or self.headers.get("Authorization") != "Bearer " + key:
            return self.refuse(401, "wrong key")
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        last = request["messages"][-1]
        asked = [m["content"] for m in request["messages"] if m["role"] == "user"][-1]
        if asked == "full":
            return self.refuse(400, '{"error":"the request exceeds the available context size"}')
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if asked == "slow":
            self.send({"content": "Thinking it over "})
            time.sleep(60)
            return
        if asked == "loop":
            self.call("list_files", {})
        elif asked.startswith("read ") and last["role"] == "user":
            self.call("read_file", {"path": asked[5:]})
        else:
            said = "It says: " + last["content"] if last["role"] == "tool" else "You said: " + asked
            for start in range(0, len(said), 7):
                self.send({"content": said[start:start + 7]})
            self.finish("stop")

    def send(self, delta, finish=None):
        piece = {"choices": [{"delta": delta, "finish_reason": finish}]}
        self.wfile.write(f"data: {json.dumps(piece)}\n\n".encode())
        self.wfile.flush()

    def call(self, name, args):
        text = json.dumps(args)
        self.send({"tool_calls": [{"index": 0, "id": f"c{time.time_ns()}", "function": {"name": name, "arguments": text[:3]}}]})
        self.send({"tool_calls": [{"index": 0, "function": {"arguments": text[3:]}}]})
        self.finish("tool_calls")

    def finish(self, reason):
        self.send({}, reason)
        self.wfile.write(b'data: {"choices":[],"usage":{"prompt_tokens":700,"completion_tokens":20}}\n\ndata: [DONE]\n\n')


http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
