"""Windows UI checks via Playwright against the local UI files + a mock API."""
import json
import socket
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "app" / "ui"

playwright = pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class UIHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, directory=None, **kwargs):
        super().__init__(*args, directory=str(directory), **kwargs)

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def ui_server():
    port = _free_port()
    handler = partial(UIHandler, directory=UI)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}/index.html"
    httpd.shutdown()


MOCK_SNAPSHOT = {
    "settings": {
        "server_exe": "", "model_dir": "", "model_name": "", "port": 8080,
        "proxy_port": 8081, "context": 32768, "cache": "q8_0", "placement": "auto",
        "thinking": "medium", "preset": "Agent - 32K compressed q8 (GPU)",
        "mtp": False, "vision": False, "auto_summary": True, "keep_awake": True,
        "claude_simple": True, "notify_app": True, "notify_desktop": False,
        "animations": True, "context_shift": False, "proxy_enabled": False,
        "mcp_allow_writes": False, "allow_downloads": False,
    },
    "presets": ["Fast chat - 16K (GPU)", "Agent - 32K (RAM)"],
    "context_steps": [8192, 16384, 24576, 32768, 40960, 49152, 57344, 65536,
                      98304, 131072, 196608, 262144],
    "cache_levels": [{"key": "f16", "label": "Off"}, {"key": "q8_0", "label": "Light"},
                     {"key": "q4_0", "label": "Strong"}],
    "thinking_levels": ["off", "low", "medium", "high"],
    "plan": {"message": "Chat memory on the GPU: fast.", "level": "good", "where": "gpu",
             "allowed_steps": [8192, 16384, 24576, 32768, 40960, 49152, 57344, 65536,
                               98304, 131072, 196608, 262144]},
    "tools": {"providers": [], "provider": "keyless", "note": "", "folder": "",
              "allow_downloads": False},
    "projects": {"projects": [], "active": ""},
    "mcp": {
        "exe": "C:/TernDeck/TernDeckMCP.exe",
        "allow_writes": False,
        "claude_json": '{"mcpServers":{}}',
        "cursor_json": '{"mcpServers":{}}',
        "codex_toml": "[mcp_servers.terndeck]\ncommand = \"x\"\n",
        "claude_path": r"%APPDATA%\Claude\claude_desktop_config.json",
        "cursor_path": r"%USERPROFILE%\.cursor\mcp.json",
        "codex_path": r"%USERPROFILE%\.codex\config.toml",
    },
    "proxy": {"enabled": False, "running": False, "port": 8081,
              "note": "Point the other app to port 8081 instead of 8080."},
    "context_shift": {"supported": True, "note": ""},
    "chat": {"memory_dir": "C:/mem", "auto_summary": True, "summary_at": 90, "port": 8080,
             "ready": False, "starts": 0, "context": 32768, "vision": False, "thinking": "off"},
    "models": [],
    "mtp": {"available": False, "note": ""},
    "vision": {"available": False, "note": ""},
    "files": {"level": "bad", "text": "No model"},
    "server": {"status": "Stopped", "level": "unknown", "running": False, "stopping": False,
               "ready": False, "can_start": False, "pending": False, "busy": False,
               "starts": 0, "stage": 0, "steps": [], "elapsed": 0},
    "bench": {"text": "", "level": "unknown", "running": False, "can": False},
    "claude": {"conflict": "", "note": "", "level": "unknown"},
    "pc": {"title": "Not checked", "level": "unknown", "items": [], "busy": False},
    "notes": {"last": 0, "items": []},
    "demo": False, "version": "7.1",
    "api": {"base": "http://127.0.0.1:8080", "openai": "http://127.0.0.1:8080/v1",
            "model": "bonsai"},
    "test": {"text": "", "level": "unknown", "running": False, "can": False},
    "speed": {"title": "Speed: -", "fraction": 0, "level": "unknown", "detail": ""},
    "context": {"title": "Context used: -", "fraction": 0, "level": "unknown", "advice": ""},
    "health": {"title": "Unknown", "level": "unknown", "gpu": "", "meters": [], "advice": []},
    "downloads": {},
    "log": {"clears": 0, "last": 0, "lines": []},
    "report": 0,
}


def _attach_mock(page):
    """Install the mock API after scripts load (same timing as real pywebviewready)."""
    page.evaluate(
        """(snap) => {
          window.pywebview = {
            api: {
              snapshot: async () => snap,
              downloads: async () => [],
              api_key: async () => "k",
              set_value: async () => {},
              chat_list: async () => [],
              projects: async () => ({projects: [], active: ""}),
              tool_schemas: async () => [],
              memory_prompt: async () => "",
              memory_read: async () => "",
              log_text: async () => "",
              report_text: async () => "",
            }
          };
          window.dispatchEvent(new Event("pywebviewready"));
        }""",
        MOCK_SNAPSHOT,
    )


def test_window_labels_and_controls(ui_server):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(ui_server, wait_until="load")
        _attach_mock(page)
        page.wait_for_function("() => document.getElementById('version')?.textContent.includes('7.1')",
                               timeout=10000)
        # Splash covers clicks; remove it for stable automation (real app removes it after ~2s).
        page.evaluate("() => { const s = document.getElementById('splash'); if (s) s.remove(); }")
        # Tab name
        tab = page.locator('button.tab[data-page="tchat"]')
        assert "Tern Harness" in tab.inner_text()
        assert "TernDeck chat" not in tab.inner_text()
        # Classic Chat unchanged
        assert page.locator('button.tab[data-page="chat"]').inner_text().strip().startswith("Chat")
        # Version
        assert "7.1" in page.locator("#version").inner_text()
        # Slider / proxy switch
        page.locator('button.tab[data-page="model"]').click()
        page.wait_for_timeout(200)
        assert page.locator("#proxy_enabled").count() == 1
        assert page.locator("input#context").get_attribute("max") == str(len(MOCK_SNAPSHOT["context_steps"]) - 1)
        # MCP card
        page.locator('button.tab[data-page="agents"]').click()
        page.wait_for_timeout(200)
        assert page.locator("#mcp_card").count() == 1
        assert "Connect other apps" in page.locator("#mcp_card h2").inner_text()
        assert page.locator("#mcp_allow_writes").count() == 1
        # No user-visible TernDeck chat
        body = page.content()
        assert "TernDeck chat" not in body
        assert "Tern Harness" in body
        # Context-full banner + paperclip
        page.locator('button.tab[data-page="tchat"]').click()
        page.wait_for_timeout(300)
        assert page.locator("#tc_ctxfull").count() == 1
        assert page.locator("#tc_image").count() == 1
        browser.close()


def test_rename_search_ui_files():
    text = (UI / "index.html").read_text(encoding="utf-8")
    assert "Tern Harness" in text
    assert "TernDeck chat" not in text
    assert 'data-page="chat">Chat<' in text.replace("\n", "") or ">Chat<" in text
    js = (UI / "chat.js").read_text(encoding="utf-8")
    assert "TernDeck chat" not in js
    assert "Tern Harness" in js
