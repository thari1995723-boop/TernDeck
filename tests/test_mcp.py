"""MCP stdio protocol, tools, safety, stdout purity."""
import json
import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"
sys.path.insert(0, str(ROOT / "tests"))
import fake_llama as fl  # noqa: E402


@pytest.fixture()
def fake_server(isolated_home):
    import core
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), fl.H)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    settings = core.load_settings()
    settings["api_key"] = "test-key-secret-do-not-leak"
    settings["port"] = port
    settings["context"] = 32768
    settings["mcp_allow_writes"] = False
    core.save_settings(settings)
    yield port, settings
    httpd.shutdown()


def _rpc(method, params=None, req_id=1):
    msg = {"jsonrpc": "2.0", "method": method}
    if req_id is not None:
        msg["id"] = req_id
    if params is not None:
        msg["params"] = params
    return msg


def _run_mcp(lines):
    proc = subprocess.Popen(
        [sys.executable, str(APP / "mcp_app.py")],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, cwd=str(APP))
    payload = "".join(json.dumps(l) + "\n" for l in lines)
    out, err = proc.communicate(payload, timeout=30)
    return out, err, proc.returncode


def test_initialize_and_tools_list(fake_server):
    out, err, code = _run_mcp([
        _rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                            "clientInfo": {"name": "test", "version": "0"}}),
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        _rpc("tools/list", {}, 2),
        _rpc("ping", {}, 3),
    ])
    lines = [json.loads(l) for l in out.splitlines() if l.strip()]
    assert len(lines) == 3
    assert lines[0]["result"]["protocolVersion"] in ("2025-06-18", "2024-11-05")
    names = {t["name"] for t in lines[1]["result"]["tools"]}
    assert names == {"local_model_status", "ask_local_model", "run_task"}
    assert lines[2]["result"] == {}
    for line in out.splitlines():
        if line.strip():
            json.loads(line)


def test_ask_and_status_and_stopped(fake_server):
    import harness
    port, settings = fake_server
    status = harness.local_model_status(port, settings)
    assert status["running"] is True
    assert status["port"] == port
    text = harness.ask_local_model(port, settings["api_key"], "bonsai", "hello there")
    assert harness.UNTRUSTED_LINE in text
    assert "Plain answer" in text
    with pytest.raises(harness.HarnessError) as e:
        harness.ask_local_model(1, settings["api_key"], "bonsai", "hi")
    assert "not running" in str(e.value).lower()


def test_run_task_report(fake_server):
    import harness
    port, settings = fake_server
    report = harness.run_task(port, settings["api_key"], "bonsai",
                              "please search for ai tools", settings,
                              project_folder="", allow_writes=False, max_steps=5)
    assert harness.UNTRUSTED_LINE in report
    assert "## Result" in report
    assert "## Sources" in report
    assert "## Files touched" in report
    assert "## Problems" in report


def test_mcp_write_safety(fake_server, tmp_path):
    import harness
    port, settings = fake_server
    proj = tmp_path / "proj"
    proj.mkdir()
    st = harness.mcp_settings(settings, str(proj), allow_writes=True)
    assert st["_mcp_writes"] is False
    r = harness.run_tool_mcp("write_file", {"path": "a.txt", "content": "x"}, st)
    assert r["ok"] is False
    assert not (proj / "a.txt").exists()
    r = harness.run_tool_mcp("download_file", {"url": "http://example.com/x"}, st)
    assert r["ok"] is False
    settings = dict(settings)
    settings["mcp_allow_writes"] = True
    settings["projects"] = [{"id": "p1", "name": "proj", "folder": str(proj)}]
    st = harness.mcp_settings(settings, str(proj), allow_writes=True)
    assert st["_mcp_writes"] is True
    r = harness.run_tool_mcp("write_file", {"path": "a.txt", "content": "hello"}, st)
    assert r["ok"] is True
    assert (proj / "a.txt").read_text(encoding="utf-8") == "hello"
    r = harness.run_tool_mcp("read_file", {"path": "../secret.txt"}, st)
    assert r["ok"] is False
    r = harness.run_tool_mcp("run_command", {"cmd": "dir"}, st)
    assert r["ok"] is False
    assert "test-key-secret" not in r["text"]


def test_busy_and_limits(fake_server):
    import harness
    port, settings = fake_server
    report = harness.run_task(port, settings["api_key"], "bonsai", "loop forever search",
                              settings, max_steps=100)
    assert "## Result" in report
    started = threading.Event()
    done = threading.Event()

    def hold():
        assert harness._busy.acquire(blocking=False)
        started.set()
        done.wait(timeout=5)
        harness._busy.release()

    t = threading.Thread(target=hold)
    t.start()
    assert started.wait(2)
    out = harness.run_task(port, settings["api_key"], "bonsai", "hi", settings)
    assert "busy" in out.lower()
    done.set()
    t.join(timeout=2)


def test_stdout_purity_subprocess(fake_server):
    out, err, code = _run_mcp([
        _rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                            "clientInfo": {"name": "t", "version": "0"}}),
    ])
    for line in out.splitlines():
        if not line.strip():
            continue
        obj = json.loads(line)
        assert obj["jsonrpc"] == "2.0"
    assert "TernDeck MCP" not in out
    assert "TernDeck MCP" in err


def test_mcp_folder_must_be_owner_approved(fake_server, tmp_path):
    """The calling app cannot pick any folder: only owner projects (or inside them) are open."""
    import harness
    port, settings = fake_server
    owned = tmp_path / "owned"
    other = tmp_path / "other"
    (owned / "sub").mkdir(parents=True)
    other.mkdir()
    (other / "secret.txt").write_text("top secret", encoding="utf-8")
    settings = dict(settings)
    settings["mcp_allow_writes"] = True
    settings["projects"] = [{"id": "p1", "name": "owned", "folder": str(owned)}]
    # a folder the owner never chose: no folder, no writes, and run_task refuses
    st = harness.mcp_settings(settings, str(other), allow_writes=True)
    assert st["agent_folder"] == "" and st["_mcp_writes"] is False and st["_mcp_folder_denied"] is True
    assert harness.run_tool_mcp("read_file", {"path": "secret.txt"}, st)["ok"] is False
    assert harness.run_tool_mcp("write_file", {"path": "x.txt", "content": "x"}, st)["ok"] is False
    assert not (other / "x.txt").exists()
    with pytest.raises(harness.HarnessError):
        harness.run_task(port, settings["api_key"], "bonsai", "hello", settings, str(other), True, 3, 60)
    # the parent of a project is not allowed either
    assert harness.mcp_settings(settings, str(tmp_path), True)["_mcp_folder_denied"] is True
    # a path trick through the project is not allowed
    assert harness.mcp_settings(settings, str(owned / ".." / "other"), True)["_mcp_folder_denied"] is True
    # inside the project is fine
    ok = harness.mcp_settings(settings, str(owned / "sub"), True)
    assert ok["agent_folder"] == str((owned / "sub").resolve()) and ok["_mcp_writes"] is True


def test_protected_folders_and_secret_files(fake_server, tmp_path):
    import harness
    port, settings = fake_server
    proj = tmp_path / "p"
    (proj / ".git" / "hooks").mkdir(parents=True)
    proj.joinpath(".env").write_text("KEY=abc", encoding="utf-8")
    settings = dict(settings)
    settings["mcp_allow_writes"] = True
    settings["projects"] = [{"id": "p1", "name": "p", "folder": str(proj)}]
    st = harness.mcp_settings(settings, str(proj), True)
    for path in (".git/hooks/pre-commit", ".vscode/tasks.json", ".cursor/rules/x.mdc", ".github/workflows/a.yml", ".env", "key.pem"):
        r = harness.run_tool_mcp("write_file", {"path": path, "content": "x"}, st)
        assert r["ok"] is False, path
    assert not (proj / ".git" / "hooks" / "pre-commit").exists()
    assert harness.run_tool_mcp("read_file", {"path": ".env"}, st)["ok"] is False
    assert harness.run_tool_mcp("write_file", {"path": "src/ok.txt", "content": "fine"}, st)["ok"] is True
