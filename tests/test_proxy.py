"""Smart-context proxy: compact above threshold, pass-through, streaming, fallback."""
import json
import socket
import sys
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import proxy

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))
import fake_llama as fl


def _opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _post(port, path, body, stream=False):
    data = json.dumps(body).encode()
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=data,
        headers={"Content-Type": "application/json", "Authorization": "Bearer k"},
        method="POST")
    with _opener().open(req, timeout=30) as resp:
        if stream or "text/event-stream" in (resp.headers.get("Content-Type") or ""):
            return resp.read().decode("utf-8", errors="replace")
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _get(port, path):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}")
    with _opener().open(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _upstream():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), fl.H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, httpd.server_address[1]


def _listen_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_below_threshold_unchanged():
    up, up_port = _upstream()
    listen = _listen_port()
    ok, msg = proxy.start_proxy(listen, up_port, "k", context=32768, summary_at=99)
    assert ok, msg
    try:
        body = {"model": "bonsai", "stream": False,
                "messages": [{"role": "user", "content": "hi"}]}
        out = _post(listen, "/v1/chat/completions", body)
        assert "choices" in out
        assert out["choices"][0]["message"]["content"]
        assert _get(listen, "/health")["status"] == "ok"
    finally:
        proxy.stop_proxy()
        up.shutdown()


def test_above_threshold_summarises():
    up, up_port = _upstream()
    messages = [{"role": "system", "content": "You are helpful."}]
    for i in range(12):
        messages.append({"role": "user", "content": f"message number {i} " + ("word " * 40)})
        messages.append({"role": "assistant", "content": f"reply {i} " + ("ok " * 40)})
    body = {"model": "bonsai", "stream": False, "messages": messages}
    compacted = proxy.maybe_compact(body, up_port, "k", context=200, summary_at=10)
    texts = [m.get("content", "") for m in compacted["messages"] if isinstance(m.get("content"), str)]
    assert any("Summary of the earlier conversation" in t for t in texts)
    assert compacted["messages"][0]["role"] == "system"
    assert compacted["messages"][0]["content"] == "You are helpful."
    assert len(compacted["messages"]) < len(messages)
    up.shutdown()


def test_tool_pairs_not_split():
    messages = [{"role": "system", "content": "sys"}]
    for i in range(10):
        messages.append({"role": "user", "content": f"u{i}"})
        messages.append({"role": "assistant", "content": f"a{i}"})
    messages.append({"role": "user", "content": "use tool"})
    messages.append({"role": "assistant", "content": "",
                     "tool_calls": [{"id": "c1", "type": "function",
                                     "function": {"name": "web_search", "arguments": "{}"}}]})
    messages.append({"role": "tool", "tool_call_id": "c1", "content": "result"})
    messages.append({"role": "assistant", "content": "done"})
    start = proxy._tail_start(messages, 6)
    for i in range(start, len(messages)):
        if messages[i].get("role") == "tool":
            assert any(messages[j].get("tool_calls") for j in range(start, i + 1))


def test_summary_failure_fallback(monkeypatch):
    up, up_port = _upstream()
    body = {"model": "bonsai", "stream": False, "messages": [
        {"role": "system", "content": "sys"},
        *[{"role": "user", "content": "x" * 200} for _ in range(20)],
    ]}
    monkeypatch.setattr(proxy, "summarise_oldest", lambda *a, **k: None)
    out = proxy.maybe_compact(body, up_port, "k", context=50, summary_at=1)
    assert out is body or out["messages"] == body["messages"]
    up.shutdown()


def test_streaming_and_non_chat_passthrough():
    up, up_port = _upstream()
    listen = _listen_port()
    ok, msg = proxy.start_proxy(listen, up_port, "k", context=32768, summary_at=99)
    assert ok, msg
    try:
        raw = _post(listen, "/v1/chat/completions",
                    {"model": "bonsai", "stream": True,
                     "messages": [{"role": "user", "content": "hi"}]}, stream=True)
        assert "data:" in raw
        out = _post(listen, "/v1/completions", {"prompt": "x"})
        assert out.get("content") == "passthrough"
    finally:
        proxy.stop_proxy()
        up.shutdown()


def test_proxy_stops():
    up, up_port = _upstream()
    listen = _listen_port()
    assert proxy.start_proxy(listen, up_port, "k", 32768, 90)[0]
    assert proxy.running()
    proxy.stop_proxy()
    assert not proxy.running()
    up.shutdown()
