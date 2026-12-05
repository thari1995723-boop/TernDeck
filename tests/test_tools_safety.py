"""Agent tools safety: approval, private IP, path jail, no run_command, keys redacted."""
import hashlib
import json
import os
import tempfile
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import tools


LAST = {}
BIG = b"B" * 5000


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json", extra=None):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _go(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        LAST.update(path=self.path, headers={k.lower(): v for k, v in self.headers.items()},
                    body=body, method=self.command)
        p = self.path.split("?")[0]
        if p == "/tavily":
            return self._send(200, {"results": [{"title": "T1", "url": "http://t/1", "content": "tavily snippet"}]})
        if p == "/page":
            return self._send(200, b"<html><head><title>My  Page</title></head><body><h1>Hello</h1><p>World  text</p></body></html>",
                              "text/html; charset=utf-8")
        if p == "/file.bin":
            return self._send(200, BIG, "application/octet-stream")
        if p == "/search/repositories":
            return self._send(200, {"items": [{"full_name": "o/r", "stargazers_count": 42,
                                              "license": {"spdx_id": "MIT"}, "pushed_at": "2026-11-01T00:00:00Z",
                                              "html_url": "https://github.com/o/r", "description": "A repo"}]})
        if p == "/repos/o/r":
            return self._send(200, {"full_name": "o/r", "stargazers_count": 42, "license": None,
                                    "pushed_at": "2026-11-02T00:00:00Z", "html_url": "https://github.com/o/r",
                                    "description": "A repo"})
        if p == "/repos/o/r/releases/latest":
            return self._send(404, {"message": "Not Found"})
        if p == "/repos/o/r/readme":
            return self._send(200, b"# Readme\nhello", "text/plain")
        return self._send(404, {"error": "nf"})

    do_GET = do_POST = _go


def _server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def test_file_jail_and_approval(tmp_path):
    proj = tmp_path / "proj"
    outside = tmp_path / "outside"
    proj.mkdir()
    outside.mkdir()
    (outside / "secret.txt").write_text("TOP SECRET", encoding="utf-8")
    (proj / "src").mkdir()
    (proj / "src" / "a.py").write_text("print('hi')\n", encoding="utf-8")
    st = {"agent_folder": str(proj)}

    def R(name, args, settings=None, approved=False):
        return tools.run(name, args, settings or st, approved)

    for bad in ("../x", "..\\x", "src/../../x", "/etc/passwd", "C:\\Windows", "~/x", "a\x00b"):
        r = R("read_file", {"path": bad})
        assert not r["ok"] and "TOP SECRET" not in r["text"]
    r = R("read_file", {"path": "src/a.py"})
    assert r["ok"] and r["text"].replace("\r\n", "\n") == "print('hi')\n"
    assert not R("write_file", {"path": "n.txt", "content": "x"})["ok"]
    assert not (proj / "n.txt").exists()
    assert R("write_file", {"path": "new/dir/n.txt", "content": "hello"}, approved=True)["ok"]
    assert (proj / "new" / "dir" / "n.txt").read_text(encoding="utf-8") == "hello"
    assert not R("write_file", {"path": "../evil.txt", "content": "x"}, approved=True)["ok"]
    assert "Unknown tool" in R("run_command", {"cmd": "dir"})["text"]
    assert "Unknown tool" in R("rm_rf", {})["text"]
    sc = tools.schemas({})
    assert [s["function"]["name"] for s in sc] == list(tools.WEB_TOOLS)
    sc = tools.schemas(st)
    names = [s["function"]["name"] for s in sc]
    assert "write_file" in names and "download_file" not in names
    assert "run_command" not in names


def test_private_ip_blocked():
    tools.ALLOW_PRIVATE = False
    for url in ("http://127.0.0.1/x", "http://localhost/x", "http://169.254.169.254/latest",
                "http://10.0.0.5/", "http://192.168.1.1/", "file:///etc/passwd", ""):
        r = tools.run("fetch_page", {"url": url}, {})
        assert not r["ok"]
    try:
        tools._SafeRedirect().redirect_request(types.SimpleNamespace(), None, 302, "x", {},
                                               "http://127.0.0.1:1/x")
        assert False, "should block"
    except tools.ToolError:
        pass


def test_search_and_download_and_untrusted(tmp_path):
    srv, U = _server()
    proj = tmp_path / "p"
    proj.mkdir()
    st = {"agent_folder": str(proj)}
    tools.ALLOW_PRIVATE = True
    tools.ENDPOINTS.update(tavily=U + "/tavily", github=U)
    r = tools.run("web_search", {"query": "q"}, {"search_provider": "tavily", "search_key": "KEY123"})
    assert r["ok"] and r["text"].startswith(tools.UNTRUSTED) and "T1" in r["text"]
    assert "KEY123" not in r["text"]
    r = tools.run("fetch_page", {"url": U + "/page"}, {})
    assert r["ok"] and r["text"].startswith(tools.UNTRUSTED) and "Hello" in r["text"]
    ds = {**st, "allow_downloads": True}
    assert not tools.run("download_file", {"url": U + "/file.bin"}, st, True)["ok"]
    assert not tools.run("download_file", {"url": U + "/file.bin"}, ds, False)["ok"]
    r = tools.run("download_file", {"url": U + "/file.bin"}, ds, True)
    assert r["ok"] and (proj / "downloads" / "file.bin").stat().st_size == 5000
    assert "not opened or run" in r["text"]
    assert hashlib.sha256(BIG).hexdigest() in r["text"]
    srv.shutdown()


def test_keys_not_in_report_or_log(isolated_home):
    import core
    import controller
    c = controller.Controller()
    c.set_value("search_key", "SECRET_SEARCH_KEY_XYZ")
    c.set_value("github_token", "ghp_SECRET_TOKEN")
    c.settings["api_key"] = "local-SECRET-API-KEY"
    c.save()
    c.add_log("api key local-SECRET-API-KEY should hide")
    text = c.log_text()
    assert "SECRET-API-KEY" not in text
    assert "[API KEY]" in text or "local-SECRET" not in text
    report = c.report_text()
    assert "SECRET_SEARCH_KEY_XYZ" not in report
    assert "ghp_SECRET_TOKEN" not in report
    assert "local-SECRET-API-KEY" not in report
