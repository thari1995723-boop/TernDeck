"""Optional smart-context proxy for other apps (experimental).

Forwards most requests to llama-server unchanged. For /v1/chat/completions, when
the estimated prompt size passes summary_at% of context, summarises the oldest
messages and replaces them before forwarding.
"""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

import core

KEEP_TAIL = 6
SUMMARY_MAX_WORDS = 250
CHARS_PER_TOKEN = 3.5


class ProxyState:
    def __init__(self):
        self.lock = threading.RLock()
        self.httpd: Optional[ThreadingHTTPServer] = None
        self.thread: Optional[threading.Thread] = None
        self.upstream_port = 8080
        self.api_key = ""
        self.context = core.DEFAULT_CONTEXT
        self.summary_at = 90
        self.listen_port = core.DEFAULT_PROXY_PORT


STATE = ProxyState()


def _opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def estimate_tokens(messages, port: int, api_key: str) -> int:
    """Prefer /tokenize; fall back to characters / 3.5."""
    text = json.dumps(messages, ensure_ascii=False)
    try:
        body = json.dumps({"content": text}).encode("utf-8")
        req = urllib.request.Request(
            f"http://{core.HOST}:{port}/tokenize",
            data=body,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {api_key}"},
            method="POST",
        )
        with _opener().open(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        tokens = data.get("tokens")
        if isinstance(tokens, list):
            return len(tokens)
        if isinstance(data.get("tokens"), int):
            return int(data["tokens"])
        if isinstance(data.get("n_tokens"), int):
            return int(data["n_tokens"])
    except (OSError, ValueError, urllib.error.HTTPError, TimeoutError):
        pass
    return max(1, int(len(text) / CHARS_PER_TOKEN))


def _is_tool_pair_start(messages, index: int) -> bool:
    """True if messages[index] is an assistant with tool_calls."""
    if index < 0 or index >= len(messages):
        return False
    msg = messages[index]
    return isinstance(msg, dict) and msg.get("role") == "assistant" and msg.get("tool_calls")


def _tail_start(messages, n: int = KEEP_TAIL) -> int:
    """Index where the kept tail begins; never splits tool_calls from tool replies."""
    if len(messages) <= n:
        return 0
    start = len(messages) - n
    # If we start on a tool reply, walk back to its assistant tool_calls.
    while start > 0 and messages[start].get("role") == "tool":
        start -= 1
    # If start is in the middle of a tool block after an assistant, include that assistant.
    if start > 0 and messages[start].get("role") == "tool":
        while start > 0 and messages[start - 1].get("role") in ("assistant", "tool"):
            start -= 1
    # Never leave an assistant tool_calls without its tools in the head that we summarise away
    # in a way that orphans tools in the tail — already handled. Also: if start points past
    # an assistant with tool_calls that has tools after it in the tail, include the assistant.
    if start < len(messages) and messages[start].get("role") == "tool":
        i = start
        while i > 0 and messages[i].get("role") == "tool":
            i -= 1
        if _is_tool_pair_start(messages, i):
            start = i
    return max(0, start)


def first_system_index(messages) -> int:
    for i, msg in enumerate(messages):
        if isinstance(msg, dict) and msg.get("role") == "system":
            return i
    return -1


def summarise_oldest(messages, port: int, api_key: str, model: str) -> Optional[list]:
    """Replace old middle messages with one summary. Returns new list, or None on failure."""
    if not isinstance(messages, list) or len(messages) < KEEP_TAIL + 2:
        return None
    sys_i = first_system_index(messages)
    tail_i = _tail_start(messages, KEEP_TAIL)
    if sys_i >= 0 and tail_i <= sys_i + 1:
        # Almost nothing to summarise
        head_start = sys_i + 1
    elif sys_i >= 0:
        head_start = sys_i + 1
    else:
        head_start = 0
    if tail_i <= head_start:
        return None
    old = messages[head_start:tail_i]
    if not old:
        return None
    # Build a compact transcript for the summariser
    bits = []
    for msg in old:
        role = msg.get("role", "?")
        content = msg.get("content") or ""
        if isinstance(content, list):
            content = " ".join(
                p.get("text", "") for p in content if isinstance(p, dict))
        if msg.get("tool_calls"):
            content += " [tool_calls]"
        bits.append(f"{role}: {str(content)[:800]}")
    prompt = (
        "Summarise the earlier conversation below in under 250 words. "
        "Keep facts, decisions, file names and errors. No preamble.\n\n"
        + "\n".join(bits)[:30_000]
    )
    body = {
        "model": model or core.MODEL_ALIAS,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "max_tokens": 400,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    try:
        raw = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            f"http://{core.HOST}:{port}/v1/chat/completions",
            data=raw,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {api_key}"},
            method="POST",
        )
        with _opener().open(req, timeout=90) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        summary = data["choices"][0]["message"].get("content") or ""
    except (OSError, ValueError, KeyError, IndexError, urllib.error.HTTPError, TimeoutError):
        return None
    words = summary.split()
    if len(words) > SUMMARY_MAX_WORDS:
        summary = " ".join(words[:SUMMARY_MAX_WORDS])
    summary = summary.strip()
    if not summary:
        return None
    summary_msg = {"role": "system",
                   "content": f"Summary of the earlier conversation: {summary}"}
    out = []
    if sys_i >= 0:
        out.append(messages[sys_i])
    out.append(summary_msg)
    out.extend(messages[tail_i:])
    return out


def maybe_compact(body: dict, port: int, api_key: str, context: int, summary_at: int) -> dict:
    """Return a body dict, possibly with compacted messages. On failure, original body."""
    if not isinstance(body, dict):
        return body
    messages = body.get("messages")
    if not isinstance(messages, list) or not messages:
        return body
    threshold = max(1, int(context * (summary_at / 100.0)))
    try:
        tokens = estimate_tokens(messages, port, api_key)
    except Exception:
        return body
    if tokens < threshold:
        return body
    compacted = summarise_oldest(messages, port, api_key, body.get("model") or core.MODEL_ALIAS)
    if compacted is None:
        return body
    out = dict(body)
    out["messages"] = compacted
    return out


def _cors(handler, origin="*"):
    handler.send_header("Access-Control-Allow-Origin", origin or "*")
    handler.send_header("Access-Control-Allow-Headers", "authorization,content-type")
    handler.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")


def _forward(handler, method: str, path: str, body: bytes, upstream_port: int):
    url = f"http://{core.HOST}:{upstream_port}{path}"
    headers = {k: v for k, v in handler.headers.items()
               if k.lower() not in ("host", "content-length")}
    req = urllib.request.Request(url, data=body if method != "GET" else None,
                                 headers=headers, method=method)
    try:
        resp = _opener().open(req, timeout=600)
    except urllib.error.HTTPError as e:
        resp = e
    except OSError as e:
        data = json.dumps({"error": {"message": str(e)}}).encode()
        handler.send_response(502)
        _cors(handler, handler.headers.get("Origin", "*"))
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", str(len(data)))
        handler.end_headers()
        handler.wfile.write(data)
        return

    handler.send_response(getattr(resp, "status", 200) or 200)
    _cors(handler, handler.headers.get("Origin", "*"))
    ctype = resp.headers.get("Content-Type")
    if ctype:
        handler.send_header("Content-Type", ctype)
    # Stream body through
    if ctype and "text/event-stream" in ctype:
        handler.send_header("Cache-Control", "no-cache")
        handler.end_headers()
        while True:
            chunk = resp.read(4096)
            if not chunk:
                break
            handler.wfile.write(chunk)
            handler.wfile.flush()
        return
    data = resp.read()
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


class ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_OPTIONS(self):
        self.send_response(204)
        _cors(self, self.headers.get("Origin", "*"))
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        _forward(self, "GET", self.path, b"", STATE.upstream_port)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        path = self.path.split("?")[0]
        if path.startswith("/v1/chat/completions"):
            try:
                body = json.loads(raw.decode("utf-8") or "{}")
            except ValueError:
                body = None
            if isinstance(body, dict):
                with STATE.lock:
                    port = STATE.upstream_port
                    key = STATE.api_key
                    ctx = STATE.context
                    at = STATE.summary_at
                body = maybe_compact(body, port, key, ctx, at)
                raw = json.dumps(body).encode("utf-8")
                # Rebuild headers length via forward reading Content-Length from raw
                self.headers = self.headers  # keep auth etc.
        _forward(self, "POST", self.path, raw, STATE.upstream_port)


def start_proxy(listen_port: int, upstream_port: int, api_key: str,
                context: int, summary_at: int) -> tuple[bool, str]:
    """Start the proxy in a background thread. Returns (ok, message)."""
    stop_proxy()
    with STATE.lock:
        STATE.upstream_port = int(upstream_port)
        STATE.api_key = api_key or ""
        STATE.context = int(context)
        STATE.summary_at = int(summary_at)
        STATE.listen_port = int(listen_port)
        try:
            httpd = ThreadingHTTPServer((core.HOST, int(listen_port)), ProxyHandler)
        except OSError as e:
            return False, f"Smart context proxy could not bind port {listen_port}: {e}"
        STATE.httpd = httpd
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        STATE.thread = thread
        thread.start()
    return True, f"Smart context proxy on http://{core.HOST}:{listen_port}"


def stop_proxy() -> None:
    with STATE.lock:
        httpd = STATE.httpd
        STATE.httpd = None
        STATE.thread = None
    if httpd is not None:
        try:
            httpd.shutdown()
        except Exception:
            pass
        try:
            httpd.server_close()
        except Exception:
            pass


def update_settings(api_key: str, context: int, summary_at: int, upstream_port: int) -> None:
    with STATE.lock:
        STATE.api_key = api_key or ""
        STATE.context = int(context)
        STATE.summary_at = int(summary_at)
        STATE.upstream_port = int(upstream_port)


def running() -> bool:
    return STATE.httpd is not None
