"""A stand-in for llama.cpp's server, for the local session tests. It takes the same options, wants the
same key and streams replies the same way. What it replies depends on the last message:

  a user message "read NAME"   asks to read that file, then repeats what came back
  "write NAME" / "run COMMAND"  asks to write "made" into that file, or to run that command
  "w NAME" / "x COMMAND"        the same, in words that don't themselves ask for it
  "slow"                       writes a word and then nothing for a long time
  "full"                       refuses, as llama.cpp does when the conversation doesn't fit
  "crowd"                      fails once as llama.cpp does when its chats have filled the memory they share
  "crowd twice"                does so twice running
  "batch NAME"                 asks to make two changes to that file at once
  "repeat"                     does the same, but answers once told its tools are off
  "watch N COMMAND"            says it is waiting and runs the command N times, then answers
  "poll N COMMAND"             the same without saying anything about waiting
  "loop"                       asks to list the files again and again
  "call NAME JSON"             asks for that tool with those arguments
  "offered"                    names the tools it was offered
  "mute"                       only ever reasons, and replies with nothing
  "mumble"                     does that once, then answers when told
  "page"                         says the same before each of seven reads further on in settings.py
  "circle"                       says the same before each new search, until its tools are off
  "wander"                       searches for something new again and again, until its tools are off
  being asked for a title       writes "Stand-in session title"
  a Fresh start's save prompt   writes HANDOFF.md, then ends with the code it was given
  anything else                "You said: ..."
"""
import http.server
import json
import os
import re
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

    crowded = 0  # How often "crowd" has failed.

    def do_GET(self):
        if self.path == "/slots":  # Two chats, each of which could take the whole context.
            size = int(arguments[arguments.index("-c") + 1])
            return self.refuse(200, json.dumps([{"id": n, "n_ctx": size, "is_processing": False} for n in range(2)]))
        self.refuse(200, "ok") if self.path == "/health" else self.refuse(404, "no")

    def do_POST(self):
        if not key or self.headers.get("Authorization") != "Bearer " + key:
            return self.refuse(401, "wrong key")
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        last = request["messages"][-1]
        asked = [m["content"] for m in request["messages"] if m["role"] == "user"][-1]
        if isinstance(asked, str):  # Without Bullpen's note on the paths in it.
            asked = asked.split("\n\n(Note from Bullpen: these paths")[0]
        if asked.startswith("(Note from Bullpen, not from the user: this conversation is nearly"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.send({"content": "notes taken in place"})
            return self.finish("stop")
        if str(request["messages"][0].get("content", "")).startswith("You are checking the work"):
            found = "Verdict: OK" if "a reviewer checked it" in asked else "Verdict: PROBLEM\nThe file needs a second line."
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.send({"content": found})
            return self.finish("stop")
        if "tools" not in request:  # Asked for notes on a long conversation.
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.send({"content": "notes taken"})
            return self.finish("stop")
        if any(m.get("content") in ("ramble", "ramble on") for m in request["messages"]):
            always = any(m.get("content") == "ramble on" for m in request["messages"])
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            if asked.startswith("(Note from Bullpen: your last reply was cut off") and not always:
                return self.call("read_file", {"path": "settings.py"})
            if last["role"] == "tool":
                self.send({"content": "Done."})
                return self.finish("stop")
            return self.call_in_pieces("run_command", {"command": "".join(f"# thought {n}\n" for n in range(60))})
        if any(m.get("content") == "scribble" for m in request["messages"]):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            if asked.startswith("(Note from Bullpen: your last reply was cut off"):
                self.send({"content": "Stopped there."})
                return self.finish("stop")
            return self.call_in_pieces("write_file", {"path": "scribble.txt",
                                                      "content": "the same long line of a file, over and over again\n" * 40})
        if asked == "full" or asked.endswith("working on:\nfull") or (asked == "long"):
            return self.refuse(400, '{"error":"the request exceeds the available context size"}')
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if asked.startswith("(Note from Bullpen, not from the user: write a title"):
            self.send({"content": '"Stand-in session title."'})
            return self.finish("stop")
        watched = next((re.match(r"(watch|poll) (\d+) ([^\n]+)", str(m.get("content"))) for m in request["messages"]
                        if m["role"] == "user" and re.match(r"(watch|poll) \d+ ", str(m.get("content")))), None)
        if watched:
            ran = sum(1 for m in request["messages"] if m["role"] == "tool")
            if ran >= int(watched[2]) or "your tools are off" in asked:
                self.send({"content": "Done watching."})
                return self.finish("stop")
            self.send({"content": "Waiting for the build to finish before going on." if watched[1] == "watch"
                       else "Let me look at what the command says about this now."})
            return self.call("run_command", {"command": watched[3]})
        if any(m.get("content") == "wander" for m in request["messages"]):  # Never the same thing twice.
            if asked.startswith("(Note from Bullpen: since the fresh start"):
                self.send({"content": "Waiting for you."})
                return self.finish("stop")
            return self.call("search", {"text": f"nothing-{time.time_ns()}"})
        if any(m.get("content") == "circle" for m in request["messages"]):  # The same remark, never the same call.
            if asked.startswith("(Note from Bullpen: you have been going round"):
                self.send({"content": "Here is what I found."})
                return self.finish("stop")
            self.send({"content": "Let me check the two things that decide whether this will work."})
            return self.call("search", {"text": f"nothing-{time.time_ns()}"})
        if any(m.get("content") == "page" for m in request["messages"]):  # Reads on, saying the same each time.
            read = sum(1 for m in request["messages"] if m["role"] == "tool")
            if read == 7:
                self.send({"content": "I have read it all."})
                return self.finish("stop")
            self.send({"content": "I'll continue reading the rest of the file to understand it."})
            return self.call("read_file", {"path": "settings.py", "start_line": read + 1})
        if asked.startswith("crowd") and Handler.crowded < (2 if asked == "crowd twice" else 1):
            Handler.crowded += 1
            problem = {"code": 500, "message": "got exception: speculative batch index 4 is not inside the current "
                       "sub-batch [0, 4)", "type": "server_error"}
            self.wfile.write(f"data: {json.dumps({'error': problem})}\n\n".encode())
            return
        if asked == "slow":
            self.send({"content": "Thinking it over "})
            time.sleep(60)
            return
        told = str(last.get("content", "")).startswith("(Note from Bullpen: your last reply held no answer")
        if asked == "mute" or told and any(m.get("content") == "mute" for m in request["messages"]) or asked == "mumble":
            self.send({"reasoning_content": "hmm"})
            return self.finish("stop")
        if asked.startswith("Before this chat is cleared"):
            if last["role"] == "user":
                return self.call("write_file", {"path": "HANDOFF.md", "content": "Where I got to.\n"})
            self.send({"content": "Saved. " + re.search(r"PROGRESS-SAVED-[0-9a-f]+", asked)[0]})
            self.finish("stop")
        elif asked.startswith("batch ") and last["role"] == "user":
            self.call("edit_file", {"path": asked.split(" ", 1)[1], "edits": [
                {"old_text": "RETRIES = 7", "new_text": "RETRIES = 9"}, {"old_text": "MAX_", "new_text": "MOST_"}]})
        elif asked in ("repeat", "loop") or asked.startswith("(Note from Bullpen: you kept repeating") and any(
                m.get("content") == "loop" for m in request["messages"]):  # "loop" takes no notice.
            self.call("list_files", {})
        elif asked.startswith(("write ", "w ")) and last["role"] == "user":
            self.call("write_file", {"path": asked.splitlines()[0].split(" ", 1)[1], "content": "made\n"})
        elif asked.startswith(("run ", "x ")) and last["role"] == "user":
            self.call("run_command", {"command": asked.split(" ", 1)[1]})
        elif asked.startswith("call ") and last["role"] == "user":
            _, name, args = asked.split(" ", 2)
            self.call(name, json.loads(args))
        elif asked.endswith("offered"):
            self.send({"content": " ".join(t["function"]["name"] for t in request["tools"])})
            self.finish("stop")
        elif asked.startswith("fetch ") and last["role"] == "user":
            self.call("fetch_url", {"url": asked[6:]})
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

    def call_in_pieces(self, name, args):
        text = json.dumps(args)
        self.send({"tool_calls": [{"index": 0, "id": f"c{time.time_ns()}", "function": {"name": name, "arguments": ""}}]})
        try:
            for start in range(0, len(text), 50):
                self.send({"tool_calls": [{"index": 0, "function": {"arguments": text[start:start + 50]}}]})
            self.finish("tool_calls")
        except OSError:
            pass  # Cut off by the other end.

    def call(self, name, args):
        text = json.dumps(args)
        self.send({"tool_calls": [{"index": 0, "id": f"c{time.time_ns()}", "function": {"name": name, "arguments": text[:3]}}]})
        self.send({"tool_calls": [{"index": 0, "function": {"arguments": text[3:]}}]})
        self.finish("tool_calls")

    def finish(self, reason):
        self.send({}, reason)
        self.wfile.write(b'data: {"choices":[],"usage":{"prompt_tokens":700,"completion_tokens":20}}\n\ndata: [DONE]\n\n')


http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
