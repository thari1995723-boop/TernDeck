"""T1/T4/T6 behaviour against fake_llama: tools always offered, plain vs search, context-full, thinking kwargs."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

FAKE = Path(__file__).resolve().parent / "fake_llama.py"


def _free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _post(port, body):
    data = json.dumps(body).encode()
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


@pytest.fixture()
def fake_server():
    port = _free_port()
    log = tempfile.NamedTemporaryFile(delete=False, suffix=".jsonl")
    log.close()
    env = dict(os.environ)
    env["FAKE_LOG"] = log.name
    env.pop("FAKE_MODE", None)
    proc = subprocess.Popen(
        [sys.executable, str(FAKE), "--port", str(port)],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for _ in range(50):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=0.2) as r:
                if r.status == 200:
                    break
        except Exception:
            time.sleep(0.05)
    else:
        proc.kill()
        raise RuntimeError("fake server did not start")
    yield port, log.name
    proc.kill()
    try:
        os.unlink(log.name)
    except OSError:
        pass


def _read_log(path):
    text = Path(path).read_text(encoding="utf-8").strip()
    return [json.loads(line) for line in text.splitlines() if line]


def test_plain_answer_still_gets_tools_schema(fake_server):
    """Tools are always available; plain question returns text (no tool call)."""
    port, log = fake_server
    body = {
        "model": "bonsai", "stream": False,
        "messages": [{"role": "user", "content": "What is 2+2?"}],
        "tools": [{"type": "function", "function": {"name": "web_search",
                   "parameters": {"type": "object", "properties": {"query": {"type": "string"}}}}}]}
    # non-stream returns summary text in our fake; use stream for plan()
    body["stream"] = True
    status, raw = _post(port, body)
    assert status == 200
    assert "Plain answer" in raw
    assert "tool_calls" not in raw or '"name": "web_search"' not in raw
    logged = _read_log(log)
    assert logged and logged[0].get("tools")


def test_search_message_triggers_tool(fake_server):
    port, log = fake_server
    body = {
        "model": "bonsai", "stream": True,
        "messages": [{"role": "user", "content": "Please search for AI tools"}],
        "tools": [{"type": "function", "function": {"name": "web_search",
                   "parameters": {"type": "object", "properties": {"query": {"type": "string"}}}}}],
        "chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": "high"},
        "reasoning_effort": "high",
    }
    status, raw = _post(port, body)
    assert status == 200
    assert "web_search" in raw
    logged = _read_log(log)[-1]
    assert logged.get("reasoning_effort") == "high"
    assert logged.get("chat_template_kwargs", {}).get("reasoning_effort") == "high"


def test_context_full_error(fake_server):
    port, _log = fake_server
    body = {
        "model": "bonsai", "stream": True,
        "messages": [{"role": "user", "content": "force context full now"}],
    }
    status, raw = _post(port, body)
    assert status == 400
    assert "context is full" in raw.lower()


def test_ui_has_no_use_tools_switch():
    html = (Path(__file__).resolve().parents[1] / "app" / "ui" / "index.html").read_text(encoding="utf-8")
    assert "tc_tools" not in html
    assert "Use tools" not in html
    assert "tc_image" in html
    assert "tc_think" in html
    assert "tc_ctxfull" in html
    assert "context_shift" in html
    assert "tc_projects" in html or "tc_new_project" in html
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "chat.js").read_text(encoding="utf-8")
    assert "toolsOn" not in js
    assert "Use a tool only when" in js
    assert "applyThinking" in js
    assert "isContextFullError" in js
    assert "MAX_IMAGE_BYTES" in js
    assert "drop" in js
