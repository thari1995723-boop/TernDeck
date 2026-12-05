"""The controller against the real llama-server and a tiny model."""
import json, os, sys, tempfile, time, shutil, urllib.request, urllib.error
S = sys.argv[1]; os.environ["APPDATA"] = tempfile.mkdtemp(); sys.path.insert(0, S + "/v61/TernDeck")
import core, controller
exe = S + "/test5/bin/llama-server"; models = tempfile.mkdtemp()
shutil.copy(S + "/test5/models/Tiny-Test.gguf", models)
fails = []
def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name, info)
    if not ok: fails.append(name)
def pump(c, until, secs=60):
    end = time.time() + secs
    while time.time() < end:
        c.tick()
        if until(): return True
        time.sleep(0.1)
    return False
import threading
c = controller.Controller()
threading.Thread(target=c._health_loop, daemon=True).start(); threading.Thread(target=c._slots_loop, daemon=True).start()
check("defaults", c.settings["mtp"] is False and c.settings["keep_awake"] and c.settings["claude_simple"])
c.set_value("server_exe", exe); c.set_value("model_dir", models); c.set_value("port", "18090")
snap = c.snapshot(); check("model found", snap["settings"]["model_name"] == "Tiny-Test.gguf" and snap["server"]["can_start"], snap["files"])
check("mtp disabled", not snap["mtp"]["available"], snap["mtp"]["note"])
c.set_value("mtp", True); check("mtp cannot turn on without file", c.settings["mtp"] is False)
c.set_value("port", "abc"); c.set_value("preset", "nonsense"); c.set_value("api_key", "x")
check("bad values ignored", c.settings["port"] == 18090 and c.settings["preset"] == core.DEFAULT_PRESET and c.settings["api_key"].startswith("local-"))
for preset in core.PRESETS:
    c.set_value("preset", preset); c.start()
    ok = pump(c, lambda: c.ready, 60)
    check("start " + preset, ok and c.status[1] == "good", c.status)
    if not ok: print("\n".join(l for _n, l in c.recent_log)[-3000:])
    if preset != list(core.PRESETS)[-1]:
        c.stop(); check("stop", pump(c, lambda: c.process is None, 30))
c.set_value("preset", core.DEFAULT_PRESET); check("pending restart", c.snapshot()["server"]["pending"])
before = c.starts; c.restart(); check("restart", pump(c, lambda: c.starts == before + 1 and c.ready, 60), c.status)
key = c.settings["api_key"]
for headers, want in (({}, 401), ({"Authorization": "Bearer " + key}, 200), ({"x-api-key": key}, 200), ({"x-api-key": "wrong"}, 401)):
    try:
        code = urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:18090/slots", headers=headers), timeout=5).status
    except urllib.error.HTTPError as e: code = e.code
    check(f"auth {list(headers)} {want}", code == want, code)
for simple in (True, False):
    c.set_value("claude_simple", simple); check("can test", pump(c, c.can_test, 30)); c.test_connection()
    check("test finishes", pump(c, lambda: not c.testing, 200)); print("   ", c.test)
    check("server accepted test requests", "error" not in c.test[0].lower() and "refused" not in c.test[0])
pump(c, lambda: False, 3)
snap = c.snapshot()
print("   context:", snap["context"]); print("   speed:", snap["speed"])
check("context read", "Context used:" in snap["context"]["title"] and "/ 32,768" in snap["context"]["title"])
check("speed read", c.tracker.replies >= 1, c.tracker.replies)
log = "\n".join(snap["log"]["lines"])
for needle in ("stop processing: n_tokens", "processing task, is_child"):
    check("log line " + needle, needle in log)
# long reply: busy state, live readings
import threading
seen = []
def ask(body, path="/v1/messages"):
    try:
        urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:18090" + path, data=json.dumps(body).encode(), headers={"x-api-key": key, "Content-Type": "application/json"}), timeout=200).read()
        seen.append("ok")
    except urllib.error.HTTPError as e: seen.append(e.read().decode()[:300])
th = threading.Thread(target=ask, args=({"prompt": "hello", "n_predict": 20000, "ignore_eos": True}, "/completion")); th.start()
busy = live = False
while th.is_alive():
    c.tick(); busy = busy or c.state.busy; live = live or c.tracker.live is not None; time.sleep(0.1)
check("busy seen", busy); check("live speed seen", live)
pump(c, lambda: not c.state.busy, 10); check("idle after", not c.state.busy, c.state.used)
th = threading.Thread(target=ask, args=({"model": "bonsai", "max_tokens": 50, "messages": [{"role": "user", "content": "hello " * 40000}]},)); th.start(); th.join(); pump(c, lambda: False, 2)
print("    too long answer:", seen[-1]); check("too long shown", c.state.too_long, c.snapshot()["context"])
check("key never in log or report", key not in c.report_text() and key not in core.log_path().read_text() and key not in c.log_text())
proc = c.process; c.shutdown(); check("shutdown kills server", proc.poll() is not None)
# crash: a broken model file
c = controller.Controller(); open(models + "/Broken.gguf", "wb").write(b"nope"); c.refresh_models(); c.set_value("model_name", "Broken.gguf"); c.start()
check("crash reported", pump(c, lambda: c.process is None, 30) and c.status[1] == "bad" and c.report_number == 1, c.status)
# MTP with a file that has no draft head, on the real server
shutil.copy(models + "/Tiny-Test.gguf", models + "/Tiny-Test-mtp.gguf"); c.set_value("model_name", "Tiny-Test.gguf"); c.refresh_models()
check("twin hidden in menu", [n for n, _ in c.models] == ["Broken.gguf", "Tiny-Test.gguf"], c.models)
c.set_value("mtp", True); check("mtp loads twin", c.model_to_run()[0].endswith("Tiny-Test-mtp.gguf") and c.model_to_run()[1])
c.start(); started = c.process is not None
check("mtp start attempted", started and "--spec-type" in c.log_text(), c.status)
pump(c, lambda: c.process is None, 40)
print("    mtp with no draft head ->", c.status, "| still running:", c.process is not None)
print("\n".join(l for _n, l in c.recent_log if any(w in l.lower() for w in ("spec", "draft", "mtp", "error"))))
c.shutdown(); os.remove(models + "/Tiny-Test-mtp.gguf"); c.check_mtp(); check("mtp falls back off", c.settings["mtp"] is False)
print("FAILURES:", fails)
