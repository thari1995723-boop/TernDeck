"""The real app window (Qt backend on Linux), real server, clicked from a script."""
import os, sys, json, time, shutil, subprocess, tempfile, threading
S = sys.argv[1]; shots = tempfile.mkdtemp(prefix="shots-", dir=S + "/test6"); go = shots + "/continue"; open(go, "w").close(); print("SHOTS", shots, flush=True)
os.environ["APPDATA"] = tempfile.mkdtemp(); home = tempfile.mkdtemp(); os.environ["HOME"] = home; os.makedirs(home + "/.claude"); open(home + "/.claude/settings.json", "w").write(json.dumps({"env": {"ANTHROPIC_BASE_URL": "http://127.0.0.1:31415"}})); sys.path.insert(0, S + "/v61/TernDeck")
models = tempfile.mkdtemp(); shutil.copy(S + "/test5/models/Tiny-Test.gguf", models + "/Ternary-Bonsai-2.5-27B-PTQ1_0.gguf")
import core
s = core.load_settings(); s.update(server_exe=S + "/test5/bin/llama-server", model_dir=models, port=18091); core.save_settings(s)
import webview, app
fails = []
def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name, info, flush=True)
    if not ok: fails.append(name)
def shot(name): time.sleep(1.2); subprocess.run(["import", "-window", "root", f"{shots}/{name}.png"])
def drive():
    w = webview.windows[0]
    js = w.evaluate_js
    def wait(expr, secs=40):
        end = time.time() + secs
        while time.time() < end:
            if js(expr): return True
            time.sleep(0.3)
        return False
    try:
        check("page started", wait("document.getElementById('status').textContent === 'Stopped'"))
        check("splash gone", wait("!document.getElementById('splash')", 10)); shot("1-chat-stopped")
        check("version shown", js("document.getElementById('version').textContent") == "v7.0")
        check("image switch greyed (no file)", js("document.getElementById('vision').disabled") is True and "mmproj" in js("document.getElementById('vision_note').textContent"))
        check("logo loads", js("document.querySelector('.brand .logo').naturalWidth") > 0)
        for page in ("model", "agents", "health", "downloads"):
            js(f"document.querySelector('[data-page={page}]').click()"); shot("2-" + page)
        check("pc card filled", js("document.getElementById('pc_items').children.length") > 2, js("document.getElementById('pc_title').textContent"))
        check("claude conflict on agents page", js("!document.getElementById('claude_conflict').hidden && document.getElementById('claude_conflict').textContent.includes('31415')"))
        check("claude conflict on health page", js("!document.getElementById('health_claude').hidden"))
        js("document.querySelector('[data-page=chat]').click()"); js("document.getElementById('start').click()")
        check("loading steps and bar shown", wait("!document.getElementById('load_steps').hidden && document.getElementById('load_steps').children.length === 4 && !document.getElementById('loadbar').hidden", 10)); shot("2b-loading")
        check("dot pulse class exists in css", js("[...document.styleSheets[0].cssRules].some(r => r.name === 'pulse')"))
        check("ready", wait("document.getElementById('status').textContent.startsWith('Ready')"), js("document.getElementById('status').textContent"))
        check("chat shown", wait("!document.getElementById('chat').hidden && document.getElementById('chat').src.includes('18091')"))
        check("ready pop-up shown", wait("[...document.querySelectorAll('.toast b')].some(b => b.textContent === 'Model ready')", 10)); shot("3a-toast")
        check("load bar hidden when ready", js("document.getElementById('loadbar').hidden"))
        time.sleep(5); shot("3-chat-ready")
        print("Chat shown; waiting for the outside driver", flush=True)
        end = time.time() + 300
        while not os.path.exists(go) and time.time() < end: time.sleep(0.5)
        js("document.querySelector('[data-page=health]').click()"); shot("5-health-after-chat")
        check("bench enabled", wait("!document.getElementById('bench').disabled", 20))
        js("document.getElementById('bench').click()")
        check("bench result shown", wait("document.getElementById('bench_text').textContent.includes('Reply speed')", 240), js("document.getElementById('bench_text').textContent")[:80]); shot("5b-bench")
        js("document.getElementById('copy_bench').click()"); time.sleep(1)
        check("bench copied", js("document.getElementById('copy_bench').textContent") == "Copied" and "Reply speed" in open("/tmp/last-copy.txt").read())
        check("bench pop-up", wait("[...document.querySelectorAll('.toast b')].some(b => b.textContent === 'Speed test finished')", 10))
        js("document.querySelector('[data-page=agents]').click()"); js("document.getElementById('test').click()")
        check("test shows", wait("document.getElementById('test_text').textContent.includes('Tool call')", 120)); shot("6-agents-tested")
        js("document.getElementById('copy_claude').click()"); time.sleep(1)
        check("copy worked", js("document.getElementById('copy_claude').textContent") == "Copied" and "ANTHROPIC_BASE_URL" in open("/tmp/last-copy.txt").read(), js("document.getElementById('copy_claude').textContent"))
        js("document.querySelector('[data-page=chat]').click()"); shot("7-chat-kept")
        js("document.querySelector('[data-page=model]').click()"); js("var p=document.getElementById('preset'); p.value='Large project - 64K (RAM)'; p.onchange()")
        check("restart banner", wait("!document.getElementById('banner').hidden", 5)); shot("8-pending")
        js("document.getElementById('restart').click()")
        check("restarted", wait("document.getElementById('status').textContent.includes('65,536')"))
        js("document.querySelector('[data-page=logs]').click()"); check("log filled", wait("document.getElementById('log').textContent.includes('65536')", 5)); shot("9-logs")
        js("document.getElementById('show_report').click()"); time.sleep(1)
        rep = js("document.getElementById('report').textContent"); check("report", "TernDeck 7.0 report" in rep and "PC:" in rep and "Reply speed" in rep and s["api_key"] not in rep); shot("10-report")
        js("document.getElementById('close_report').click()")
        js("document.querySelector('[data-page=model]').click()")
        js("document.getElementById('animations').click()"); check("animations off", wait("document.body.classList.contains('no-anim')", 5))
        js("document.getElementById('animations').click()"); check("animations on", wait("!document.body.classList.contains('no-anim')", 5))
        js("document.getElementById('notify_app').click()"); time.sleep(1)
        check("notify switch saved", core.load_settings()["notify_app"] is False)
        js("document.getElementById('notify_app').click()"); time.sleep(1)
        w.resize(940, 600); js("document.querySelector('[data-page=model]').click()"); shot("11-small")
        js("document.getElementById('stop').click()"); check("stopped", wait("document.getElementById('status').textContent === 'Stopped'"))
        js("document.querySelector('[data-page=chat]').click()"); check("chat removed", wait("document.getElementById('chat').hidden", 5)); shot("12-stopped")
        js("document.getElementById('start').click()"); wait("document.getElementById('status').textContent.startsWith('Ready')")
        log = core.log_path().read_text()
        check("no window errors", "Window error" not in log and "App error" not in log and "Background error" not in log)
        w.confirm_close = False
    except Exception as e:
        import traceback; traceback.print_exc(); fails.append(str(e))
    print("FAILURES:", fails, flush=True)
    w.destroy()
# Test-only fix: pywebview's Linux (Qt) code crashes on a clipboard permission request.
import webview.platforms.qt as qt
from PyQt6.QtWebEngineCore import QWebEnginePage
qt.BrowserView.WebPage.onFeaturePermissionRequested = lambda self, url, feature: self.setFeaturePermission(url, feature, QWebEnginePage.PermissionPolicy.PermissionGrantedByUser)
app.Api.copy_text = lambda self, text: (open("/tmp/last-copy.txt", "w").write(text) or True)     # test stand-in for the Windows clipboard
orig = webview.start
def start(func, **kw):
    def both():
        func(); threading.Thread(target=drive, daemon=True).start()
    return orig(both, **kw)
webview.start = start
app.run()
r = subprocess.run(["pgrep", "-f", "port 18091"], capture_output=True, text=True)
print("server left running:", bool(r.stdout.strip()))
