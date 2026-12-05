#!/usr/bin/env python3
"""A small stand-in for llama-server that answers like a model using tools (test only)."""
import sys, json, os, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
args = sys.argv[1:]
port = int(args[args.index("--port") + 1]) if "--port" in args else 8080
LOG = os.environ.get("FAKE_LOG", "")
print("load_model: loading model", flush=True)
def tc(i, name, arguments): return {"index": 0, "id": f"call_{i}", "type": "function", "function": {"name": name, "arguments": arguments}}
def last_user(msgs):
    for m in reversed(msgs):
        if m["role"] == "user": return m
def text_of(m):
    c = m.get("content", "")
    return c if isinstance(c, str) else " ".join(p.get("text", "") for p in c)
def plan(msgs, has_tools):
    user = text_of(last_user(msgs)).lower()
    after = []
    for m in reversed(msgs):
        if m["role"] == "user": break
        after.append(m)
    after.reverse()
    tools_done = [m for m in after if m["role"] == "tool"]
    n = len(tools_done)
    last = tools_done[-1]["content"] if tools_done else ""
    if not has_tools: return ("text", "Plain answer.")
    if "research this topic" in user:
        if last.startswith("Error: the limit"): return ("text", "# Report\nStopped at the limit.\n\n## Sources\n- none")
        if "researchloop" in user: return ("call", "web_search", json.dumps({"query": f"topic {n}"}))
        if n == 0: return ("call", "web_search", json.dumps({"query": "new ai tools"}))
        if n == 1: return ("call", "fetch_page", json.dumps({"url": WEB + "/page"}))
        if n == 2: return ("call", "github_repo", json.dumps({"repo": "o/r"}))
        return ("text", "# AI tools report\n\nSummary here.\n\n- Tool A: does things (MIT)\n\n## Sources\n- " + WEB + "/page\n- https://github.com/o/r")
    if "loop" in user: return ("call", "web_search", json.dumps({"query": f"again {n}"}))
    if "badjson" in user: return ("call", "web_search", "{not json") if n == 0 else ("text", "Sorry, that failed.")
    if "write" in user:
        if n == 0: return ("call", "write_file", json.dumps({"path": "notes/a.txt", "content": "hello agent"}))
        return ("text", "Done writing: " + last[:60])
    if "search" in user:
        if n == 0: return ("call", "web_search", json.dumps({"query": "ai tools"}))
        return ("text", "Found: " + last.replace("\n", " ")[:400])
    return ("text", "Plain answer.")
WEB = os.environ.get("FAKE_WEB", "http://127.0.0.1:1")
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def cors(self):
        self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin", "*"))
        self.send_header("Access-Control-Allow-Headers", "authorization,content-type"); self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
    def reply(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code); self.cors(); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    def do_OPTIONS(self): self.send_response(204); self.cors(); self.send_header("Content-Length", "0"); self.end_headers()
    def do_GET(self):
        if self.path.startswith("/health"): return self.reply(200, {"status": "ok"})
        if self.path.startswith("/slots"): return self.reply(200, [{"id": 0, "is_processing": False, "n_ctx": 32768}])
        return self.reply(404, {})
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); body = json.loads(self.rfile.read(n) or b"{}")
        if LOG: open(LOG, "a").write(json.dumps(body) + "\n")
        if not self.path.startswith("/v1/chat/completions"): return self.reply(404, {})
        msgs = body["messages"]; p = plan(msgs, bool(body.get("tools")))
        usage = {"prompt_tokens": 120 + 40 * len(msgs), "completion_tokens": 25, "total_tokens": 145 + 40 * len(msgs)}
        if not body.get("stream"):
            return self.reply(200, {"choices": [{"message": {"role": "assistant", "content": "- Summary point one\n- Summary point two"}}], "usage": usage})
        self.send_response(200); self.cors(); self.send_header("Content-Type", "text/event-stream"); self.send_header("Transfer-Encoding", "chunked"); self.end_headers()
        def send(obj):
            data = ("data: " + json.dumps(obj) + "\n\n").encode()
            self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n"); self.wfile.flush()
        send({"choices": [{"delta": {"role": "assistant", "reasoning_content": "Let me think. "}}]})
        if p[0] == "text":
            for i in range(0, len(p[1]), 25): send({"choices": [{"delta": {"content": p[1][i:i + 25]}}]}); time.sleep(0.01)
        else:
            _, name, arguments = p; half = len(arguments) // 2
            send({"choices": [{"delta": {"tool_calls": [{"index": 0, "id": f"call_{len(msgs)}", "type": "function", "function": {"name": name, "arguments": arguments[:half]}}]}}]})
            send({"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": arguments[half:]}}]}}]})
        send({"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": usage, "timings": {"predicted_per_second": 42.0}})
        end = b"data: [DONE]\n\n"
        self.wfile.write(("%x\r\n" % len(end)).encode() + end + b"\r\n0\r\n\r\n"); self.wfile.flush()
ThreadingHTTPServer
args = sys.argv[1:]
port = int(args[args.index("--port") + 1]) if "--port" in args else 8080
LOG = os.environ.get("FAKE_LOG", "")
print("load_model: loading model", flush=True)
def tc(i, name, arguments): return {"index": 0, "id": f"call_{i}", "type": "function", "function": {"name": name, "arguments": arguments}}
def last_user(msgs):
    for m in reversed(msgs):
        if m["role"] == "user": return m
def text_of(m):
    c = m.get("content", "")
    return c if isinstance(c, str) else " ".join(p.get("text", "") for p in c)
def plan(msgs, has_tools):
    user = text_of(last_user(msgs)).lower()
    after = []
    for m in reversed(msgs):
        if m["role"] == "user": break
        after.append(m)
    after.reverse()
    tools_done = [m for m in after if m["role"] == "tool"]
    n = len(tools_done)
    last = tools_done[-1]["content"] if tools_done else ""
    if not has_tools: return ("text", "Plain answer.")
    if "research this topic" in user:
        if last.startswith("Error: the limit"): return ("text", "# Report\nStopped at the limit.\n\n## Sources\n- none")
        if "researchloop" in user: return ("call", "web_search", json.dumps({"query": f"topic {n}"}))
        if n == 0: return ("call", "web_search", json.dumps({"query": "new ai tools"}))
        if n == 1: return ("call", "fetch_page", json.dumps({"url": WEB + "/page"}))
        if n == 2: return ("call", "github_repo", json.dumps({"repo": "o/r"}))
        return ("text", "# AI tools report\n\nSummary here.\n\n- Tool A: does things (MIT)\n\n## Sources\n- " + WEB + "/page\n- https://github.com/o/r")
    if "loop" in user: return ("call", "web_search", json.dumps({"query": f"again {n}"}))
    if "badjson" in user: return ("call", "web_search", "{not json") if n == 0 else ("text", "Sorry, that failed.")
    if "write" in user:
        if n == 0: return ("call", "write_file", json.dumps({"path": "notes/a.txt", "content": "hello agent"}))
        return ("text", "Done writing: " + last[:60])
    if "search" in user:
        if n == 0: return ("call", "web_search", json.dumps({"query": "ai tools"}))
        return ("text", "Found: " + last.replace("\n", " ")[:400])
    return ("text", "Plain answer.")
WEB = os.environ.get("FAKE_WEB", "http://127.0.0.1:1")
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def cors(self):
        self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin", "*"))
        self.send_header("Access-Control-Allow-Headers", "authorization,content-type"); self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
    def reply(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code); self.cors(); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    def do_OPTIONS(self): self.send_response(204); self.cors(); self.send_header("Content-Length", "0"); self.end_headers()
    def do_GET(self):
        if self.path.startswith("/health"): return self.reply(200, {"status": "ok"})
        if self.path.startswith("/slots"): return self.reply(200, [{"id": 0, "is_processing": False, "n_ctx": 32768}])
        return self.reply(404, {})
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); body = json.loads(self.rfile.read(n) or b"{}")
        if LOG: open(LOG, "a").write(json.dumps(body) + "\n")
        if not self.path.startswith("/v1/chat/completions"): return self.reply(404, {})
        msgs = body["messages"]; p = plan(msgs, bool(body.get("tools")))
        usage = {"prompt_tokens": 120 + 40 * len(msgs), "completion_tokens": 25, "total_tokens": 145 + 40 * len(msgs)}
        if not body.get("stream"):
            return self.reply(200, {"choices": [{"message": {"role": "assistant", "content": "- Summary point one\n- Summary point two"}}], "usage": usage})
        self.send_response(200); self.cors(); self.send_header("Content-Type", "text/event-stream"); self.send_header("Transfer-Encoding", "chunked"); self.end_headers()
        def send(obj):
            data = ("data: " + json.dumps(obj) + "\n\n").encode()
            self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n"); self.wfile.flush()
        send({"choices": [{"delta": {"role": "assistant", "reasoning_content": "Let me think. "}}]})
        if p[0] == "text":
            for i in range(0, len(p[1]), 25): send({"choices": [{"delta": {"content": p[1][i:i + 25]}}]}); time.sleep(0.01)
        else:
            _, name, arguments = p; half = len(arguments) // 2
            send({"choices": [{"delta": {"tool_calls": [{"index": 0, "id": f"call_{len(msgs)}", "type": "function", "function": {"name": name, "arguments": arguments[:half]}}]}}]})
            send({"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": arguments[half:]}}]}}]})
        send({"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": usage, "timings": {"predicted_per_second": 42.0}})
        self.wfile.write(b"data: [DONE]\n\n".__len__().to_bytes(0, "big") if False else f"{len(b'data: [DONE]' + b'\n\n'):x}\r\n".encode() + b"data: [DONE]\n\n\r\n0\r\n\r\n"); self.wfile.flush()
ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
