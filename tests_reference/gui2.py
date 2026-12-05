"""TernDeck chat in the real window (Qt on Linux) with the real server and the tiny model."""
import os, sys, json, time, shutil, subprocess, tempfile, threading
S = sys.argv[1]; shots = tempfile.mkdtemp(prefix="shots2-", dir=S + "/test6"); print("SHOTS", shots, flush=True)
os.environ["APPDATA"] = tempfile.mkdtemp(); home = tempfile.mkdtemp(); os.environ["HOME"] = home
models = tempfile.mkdtemp(); shutil.copy(S + "/test5/models/Tiny-Test.gguf", models + "/Ternary-Bonsai-2.5-27B-PTQ1_0.gguf")
memdir = tempfile.mkdtemp()
sys.path.insert(0, S + "/v61/TernDeck")
import core
s = core.load_settings(); s.update(server_exe=S + "/test5/bin/llama-server", model_dir=models, port=18092, memory_dir=memdir); core.save_settings(s)
import webview, app, controller as ctl
C = None
_init = ctl.Controller.__init__
def _patched(self, *a, **k):
    global C
    _init(self, *a, **k); C = self
ctl.Controller.__init__ = _patched
fails = []
def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name, info, flush=True)
    if not ok: fails.append(name)
def shot(name): time.sleep(1.0); subprocess.run(["import", "-window", "root", f"{shots}/{name}.png"])
def drive():
    w = webview.windows[0]; js = w.evaluate_js
    def wait(expr, secs=60):
        end = time.time() + secs
        while time.time() < end:
            if js(expr): return True
            time.sleep(0.3)
        return False
    def send(text):
        js("document.getElementById('tc_input').value = %s; document.getElementById('tc_send').click()" % json.dumps(text))
    def idle():
        return wait("!document.getElementById('tc_send').hidden && !TChat.state.summarizing && TChat.state.chat.messages.length > 0", 180)
    try:
        check("page started", wait("document.getElementById('status').textContent === 'Stopped'"))
        check("splash gone", wait("!document.getElementById('splash')", 10))
        js("document.querySelector('[data-page=tchat]').click()"); shot("c1-notready")
        check("not ready banner", js("!document.getElementById('tc_notready').hidden") and js("document.getElementById('tc_send').disabled"))
        check("hello text", "TernDeck chat" in js("document.getElementById('tc_msgs').textContent"))
        check("memory folder shown", memdir in js("document.getElementById('tc_memdir').textContent"))
        js("document.getElementById('start').click()")
        check("ready", wait("document.getElementById('status').textContent.startsWith('Ready')", 90))
        check("banner gone, send enabled", wait("document.getElementById('tc_notready').hidden && !document.getElementById('tc_send').disabled", 10))
        # markdown and safety
        html = js("TChat.markdown('<img src=x onerror=window.pwned=1> **b** `c`\\n- one\\n- two\\n```js\\nx<1 && y\\n```')")
        check("markdown escapes html", "<img" not in html and "&lt;img" in html and "<b>b</b>" in html and "<code>c</code>" in html and "<li>one</li>" in html and "<pre>" in html and "x&lt;1 &amp;&amp; y" in html, html[:200])
        js("window.__bodies = []; window.__max = 40; const f = window.fetch; window.fetch = (u, o) => { if (o && o.body && String(u).includes('chat/completions')) { const b = JSON.parse(o.body); b.max_tokens = b.max_tokens || window.__max; o = Object.assign({}, o, {body: JSON.stringify(b)}); window.__bodies.push(o.body); } return f(u, o); }")
        # first message
        send("Say hello in five words."); check("reply arrives", idle(), "")
        reply = js("document.querySelector('.tc-msg.assistant .tc-body').textContent")
        check("assistant text shown", bool(reply and reply.strip()), reply[:60] if reply else "")
        check("two messages and usage", js("TChat.state.chat.messages.length") == 2 and js("TChat.state.used") > 0, js("TChat.state.used"))
        check("saved as a file", len(C.chat_list()) == 1 and os.path.isdir(memdir + "/chats") and len(os.listdir(memdir + "/chats")) == 1)
        check("title from first message", C.chat_list()[0]["title"].startswith("Say hello"))
        check("context bar drawn", js("parseInt(document.getElementById('tc_ctxbar').style.width) >= 0") and "tokens" in js("document.getElementById('tc_ctxtext').textContent"), js("document.getElementById('tc_ctxtext').textContent"))
        check("stats line", "tokens" in js("document.querySelector('.tc-msg.assistant .tc-foot').textContent"), js("document.querySelector('.tc-msg.assistant .tc-foot').textContent"))
        shot("c2-first-reply")
        # new chat and reopen
        js("document.getElementById('tc_new').click()")
        check("new chat empty", wait("TChat.state.chat.messages.length === 0 && document.querySelector('.tc-hello')", 5))
        check("chat listed", wait("document.querySelectorAll('.tc-item').length === 1", 5))
        js("document.querySelector('.tc-open').click()")
        check("old chat reopened", wait("TChat.state.chat.messages.length === 2 && document.querySelectorAll('.tc-msg').length === 2", 5))
        # stop
        js("window.__max = 4000"); send("Write a very long story about a dragon and a lighthouse, at least 3000 words.")
        wait("document.querySelectorAll('.tc-msg.assistant').length === 2 && document.querySelectorAll('.tc-msg.assistant')[1].textContent.length > 5", 60)
        js("document.getElementById('tc_stop').click()"); js("window.__max = 40")
        check("stop works", idle() and "(stopped)" in js("TChat.state.chat.messages[3].content"), js("TChat.state.chat.messages[3].content").strip()[-60:])
        check("send button is back", js("!document.getElementById('tc_send').hidden && document.getElementById('tc_stop').hidden"))
        # picture while image input is off
        js("const dt = new DataTransfer(); dt.items.add(new File(['x'], 'a.png', {type: 'image/png'})); const i = document.getElementById('tc_file'); i.files = dt.files; i.onchange()")
        check("picture refused when image input is off", wait("[...document.querySelectorAll('.toast b')].some(b => b.textContent === 'Image input is off')", 10))
        # automatic summary
        send("And one more short question: what is 2 plus 2?"); check("third reply", idle())
        C.settings["summary_at"] = 0.1
        send("Thanks. Answer with one word."); check("fourth reply", idle())
        check("summary made", wait("TChat.state.chat.summary.length > 0", 120), js("TChat.state.chat.summary").strip()[:60])
        check("summary toast", wait("[...document.querySelectorAll('.toast b')].some(b => b.textContent === 'Summary saved')", 10))
        C.settings["summary_at"] = 90
        mem = open(memdir + "/memory.md", encoding="utf-8").read()
        check("memory.md written", "## " in mem and "Say hello" in mem and len(mem) > 40, mem[:80])
        check("summary saved in chat file", C.chat_load(js("TChat.state.chat.id"))["summary_upto"] == js("TChat.state.chat.messages.length"))
        shot("c3-summary")
        # the next message continues with the summary, not with the whole history
        send("Continue please."); check("fifth reply", idle())
        body = json.loads(js("window.__bodies[window.__bodies.length - 1]"))
        sysmsg = body["messages"][0]["content"]
        full = js("TChat.state.chat.messages.length")
        check("request uses the summary", "Summary of the earlier part" in sysmsg and len(body["messages"]) < full, f'{len(body["messages"])} of {full}')
        check("old first question not sent", "Say hello in five words" not in json.dumps(body["messages"][1:]))
        # a new chat starts with the memory notes
        js("document.getElementById('tc_new').click()"); time.sleep(0.5)
        send("Hi."); check("new chat reply", idle())
        body = json.loads(js("window.__bodies[window.__bodies.length - 1]"))
        check("new chat gets memory notes", "Notes from earlier chats" in body["messages"][0]["content"] and "Say hello" in body["messages"][0]["content"])
        # memory dialog
        js("document.getElementById('tc_memory').click()")
        check("memory dialog shows text", wait("!document.getElementById('tc_memory_dialog').hidden && document.getElementById('tc_memory_text').value.includes('Say hello')", 5)); shot("c4-memory")
        js("document.getElementById('tc_memory_text').value = '## my note\\nI like short answers.\\n'; document.getElementById('tc_memory_save').click()"); time.sleep(1)
        check("memory edited", open(memdir + "/memory.md", encoding="utf-8").read().startswith("## my note"))
        check("dialog closed", js("document.getElementById('tc_memory_dialog').hidden"))
        # delete (needs two clicks)
        n = len(C.chat_list())
        js("document.querySelector('.tc-del').click()"); time.sleep(0.4)
        check("delete asks first", len(C.chat_list()) == n and js("document.querySelector('.tc-del').textContent") == "Sure?")
        js("document.querySelector('.tc-del').click()")
        check("chat deleted", wait("true", 1) and (time.sleep(1) or len(C.chat_list()) == n - 1), len(C.chat_list()))
        # settings page
        js("document.querySelector('[data-page=model]').click()")
        check("settings fields", js("document.getElementById('auto_summary').checked") is True and memdir in js("document.getElementById('memory_dir').value"))
        js("document.getElementById('auto_summary').click()"); time.sleep(1)
        check("auto summary switch saved", core.load_settings()["auto_summary"] is False)
        log = core.log_path().read_text()
        check("no window errors", "Window error" not in log and "App error" not in log and "Background error" not in log)
        js("document.getElementById('stop').click()"); wait("document.getElementById('status').textContent === 'Stopped'", 30)
        w.confirm_close = False
    except Exception as e:
        import traceback; traceback.print_exc(); fails.append(str(e))
    print("FAILURES:", fails, flush=True)
    w.destroy()
import webview.platforms.qt as qt
from PyQt6.QtWebEngineCore import QWebEnginePage
qt.BrowserView.WebPage.onFeaturePermissionRequested = lambda self, url, feature: self.setFeaturePermission(url, feature, QWebEnginePage.PermissionPolicy.PermissionGrantedByUser)
app.Api.copy_text = lambda self, text: (open("/tmp/last-copy.txt", "w").write(text) or True)
orig = webview.start
def start(func, **kw):
    def both():
        func(); threading.Thread(target=drive, daemon=True).start()
    return orig(both, **kw)
webview.start = start
app.run()
