# One-off screenshots for REPORT.md (not part of the suite).
import socket
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import test_window as tw

UI = ROOT / "app" / "ui"
OUT = ROOT / "report_shots"
OUT.mkdir(exist_ok=True)


class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(UI), **k)

    def log_message(self, *a):
        pass


def main():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    httpd = ThreadingHTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1100, "height": 700})
        page.goto("http://127.0.0.1:%d/index.html" % port, wait_until="load")
        tw._attach_mock(page)
        page.wait_for_function(
            "() => document.getElementById('version') && "
            "document.getElementById('version').textContent.indexOf('7.1') >= 0",
            timeout=10000,
        )
        page.evaluate(
            "var s = document.getElementById('splash'); if (s) { s.remove(); }"
        )
        page.locator('button.tab[data-page="tchat"]').click()
        page.wait_for_timeout(300)
        page.screenshot(path=str(OUT / "tern-harness-tab.png"))
        page.locator('button.tab[data-page="agents"]').click()
        page.wait_for_timeout(300)
        page.locator("#mcp_card").scroll_into_view_if_needed()
        page.screenshot(path=str(OUT / "mcp-card.png"))
        page.locator('button.tab[data-page="model"]').click()
        page.wait_for_timeout(300)
        page.locator("#proxy_enabled").scroll_into_view_if_needed()
        page.screenshot(path=str(OUT / "proxy-switch.png"))
        browser.close()
    httpd.shutdown()
    print("wrote", list(OUT.glob("*.png")))


if __name__ == "__main__":
    main()
