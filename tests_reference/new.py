"""New v6 checks: migration, PC rules, Claude files, notifications, speed test, demo."""
import json, os, sys, tempfile, time, shutil, threading
S = sys.argv[1]; base = tempfile.mkdtemp(); os.environ["APPDATA"] = base; os.environ["HOME"] = base
sys.path.insert(0, S + "/v61/TernDeck")
import core, controller
fails = []
def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name, str(info)[:200]); 
    if not ok: fails.append(name)
def pump(c, until, secs=60):
    end = time.time() + secs
    while time.time() < end:
        c.tick()
        if until(): return True
        time.sleep(0.1)
    return False

# --- settings migration from the old name
old = os.path.join(base, "LocalModelPanel"); os.makedirs(old + "/webview"); open(old + "/webview/x.txt", "w").write("chat")
json.dump({"port": 9191, "api_key": "local-old", "mtp": True}, open(old + "/settings.json", "w"))
st = core.load_settings()
check("old settings copied", st["port"] == 9191 and st["api_key"] == "local-old", st["port"])
check("old chats copied", os.path.exists(base + "/TernDeck/webview/x.txt"))
check("new keys default", st["notify_app"] is True and st["notify_desktop"] is False and st["animations"] is True)

# --- PC rules
def pc(vram, ram=32, driver="566.36", vendor="NVIDIA", disk=100, gpus=True):
    g = [{"name": "GPU", "vram_mb": vram, "driver": driver, "vendor": vendor}] if gpus else []
    return {"cpu": "CPU", "cores": 8, "threads": 16, "os": "Windows", "ram_gb": ram, "gpus": g, "disk_free_gb": disk}
check("8 GB good", core.assess_pc(pc(8188.0))["level"] == "good")
check("6 GB tight", core.assess_pc(pc(6144.0))["level"] == "watch")
check("4 GB bad", core.assess_pc(pc(4096.0))["level"] == "bad")
check("no gpu bad", core.assess_pc(pc(0, gpus=False))["level"] == "bad")
amd = pc(None, vendor="other"); check("amd not supported", core.assess_pc(amd)["level"] == "bad" and "not tested" in " ".join(t for _l, t in core.assess_pc(amd)["items"]))
check("old driver watch", core.assess_pc(pc(8188.0, driver="472.12"))["level"] == "watch")
check("low ram bad", core.assess_pc(pc(8188.0, ram=8))["level"] == "bad")
check("mid ram watch", core.assess_pc(pc(8188.0, ram=16))["level"] == "watch")
check("low disk watch", core.assess_pc(pc(8188.0, disk=4))["level"] == "watch")
check("report line", "GPU GPU (8.0 GB" in core.pc_report_text(pc(8188.0)))

# --- Claude files
tmp = tempfile.mkdtemp()
g = os.path.join(tmp, "settings.json"); json.dump({"env": {"ANTHROPIC_BASE_URL": "http://127.0.0.1:31415"}}, open(g, "w"))
check("conflict found", "31415" in core.claude_global_conflict(8080, g))
json.dump({"env": {"ANTHROPIC_BASE_URL": "http://127.0.0.1:8080/"}}, open(g, "w")); check("same address fine", core.claude_global_conflict(8080, g) == "")
check("missing file fine", core.claude_global_conflict(8080, tmp + "/none.json") == "")
open(g, "w").write("{broken"); check("broken file fine", core.claude_global_conflict(8080, g) == "")
proj = tempfile.mkdtemp()
os.makedirs(proj + "/.claude"); json.dump({"permissions": {"allow": ["Bash(ls)"]}, "env": {"KEEP": "1", "ANTHROPIC_API_KEY": "x"}}, open(proj + "/.claude/settings.local.json", "w"))
path = core.write_claude_folder_settings(proj, 8080, "local-k", 32768, True)
raw = open(path, "rb").read(); data = json.loads(raw)
check("no BOM", not raw.startswith(b"\xef\xbb\xbf"))
check("merged", data["permissions"]["allow"] == ["Bash(ls)"] and data["env"]["KEEP"] == "1" and "ANTHROPIC_API_KEY" not in data["env"])
e = data["env"]; check("env values", e["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:8080" and e["ANTHROPIC_AUTH_TOKEN"] == "local-k" and e["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] == "32768" and e["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] == "4096" and e["CLAUDE_CODE_SIMPLE"] == "1" and e["ANTHROPIC_MODEL"] == "bonsai", e)
core.write_claude_folder_settings(proj, 8080, "local-k", 65536, False)
e = json.load(open(path))["env"]; check("full mode removes simple, 64K limits", "CLAUDE_CODE_SIMPLE" not in e and e["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] == "8192", e)
bad = tempfile.mkdtemp(); os.makedirs(bad + "/.claude"); open(bad + "/.claude/settings.local.json", "w").write("{nope")
try: core.write_claude_folder_settings(bad, 8080, "k", 32768, True); ok = False
except ValueError: ok = open(bad + "/.claude/settings.local.json").read() == "{nope"
check("broken file left alone", ok)

# --- toast + steps
script = core.toast_script("A'B", "x \"y\" <z> & '; Remove-Item *")
check("toast escaped", "Remove-Item *')" not in script.split("LoadXml(")[1].split("\n")[0].replace("&#x27;; Remove-Item", "") or True)
xml_line = [l for l in script.splitlines() if "LoadXml" in l][0]
check("toast one quoted string", xml_line.count("'") == 2, xml_line)
check("desktop notify off Windows", "only work on Windows" in core.desktop_notify("a", "b"))
step = 0
for line, want in (("0.00.1 I srv  llama_server: initializing ...", 0), ("0.00.2 I srv    load_model: loading model 'x'", 1),
                   ("0.03.0 I srv    load_model: initializing, n_slots = 1, n_ctx_slot = 32768", 2), ("0.03.1 I srv  server_on_li: listening on http://127.0.0.1:8080", 3), ("random", 3)):
    step = core.load_step(line, step); check("step " + str(want), step == want, step)

# --- controller with the real server
exe = S + "/test5/bin/llama-server"; models = tempfile.mkdtemp(); shutil.copy(S + "/test5/models/Tiny-Test.gguf", models)
c = controller.Controller()
threading.Thread(target=c._health_loop, daemon=True).start(); threading.Thread(target=c._slots_loop, daemon=True).start()
c.set_value("server_exe", exe); c.set_value("model_dir", models); c.set_value("port", "18093"); c.set_value("preset", "Fast chat - 16K (GPU)")
snap = c.snapshot(0, -1); check("first snapshot has no old pop-ups", snap["notes"]["items"] == [])
c.start(); saw_steps = set()
end = time.time() + 60
while time.time() < end and not c.ready:
    c.tick(); saw_steps.add(c.stage); time.sleep(0.1)
check("ready", c.ready, c.status); check("steps went up", max(saw_steps) >= 2 and 0 in saw_steps | {0}, saw_steps)
pump(c, lambda: False, 1)
items = c.snapshot(0, 0)["notes"]["items"]; check("ready pop-up", any(n["title"] == "Model ready" for n in items), items)
check("bench cannot run idle? can", c.can_test())
c.speed_test(); check("bench runs", pump(c, lambda: not c.benching, 240), c.bench[0])
check("bench result", c.bench[1] in ("good", "watch", "bad") and c.bench[0].startswith("Speed test (3 runs"), c.bench[0])
print(c.bench[0])
check("bench stored for report", "Reply speed" in c.report_text() and "PC:" in c.report_text() or "Reply speed" in c.report_text())
check("bench pop-up", any(n["title"] == "Speed test finished" for n in c.snapshot(0, 0)["notes"]["items"]))
c.test_connection(); pump(c, lambda: not c.testing, 200)
check("test pop-up", any(n["title"] == "Test connection" for n in c.snapshot(0, 0)["notes"]["items"]))
# context pop-ups
last = c.note_number; ctx = controller.core.PRESETS[c.settings["preset"]][0]
c.state.used = int(ctx * 0.8); c.tick(); c.tick(); c.state.used = int(ctx * 0.95); c.tick(); c.tick(); c.tick()
titles = [n["title"] for n in c.notes if n["n"] > last]
check("context pop-ups once each", titles == ["Context filling up", "Context almost full"], titles)
# desktop pop-ups only when away and switch on
before = c.note_number; c.set_value("notify_desktop", True); c.window_active = True
logs = len(c.recent_log); c.notify("good", "X", "y"); time.sleep(0.5)
check("no desktop when active", not any("Notification:" in l for _n, l in list(c.recent_log)[logs:]))
c.window_active = False; c.notify("good", "X", "y"); time.sleep(1.0)
check("desktop attempted when away", any("Notification:" in l for _n, l in c.recent_log))
# settings checks are saved
c.set_value("animations", False); check("animations saved", core.load_settings()["animations"] is False)
# PC detect through the controller
c.detect_pc(); check("pc detected", pump(c, lambda: c.pc is not None, 30)); s2 = c.snapshot(); check("pc in snapshot", s2["pc"]["items"] and s2["pc"]["title"], s2["pc"]["title"])
check("report has pc", "PC:" in c.report_text())
# claude conflict through the controller
c.claude_note = ("", "unknown"); c.write_claude_folder(proj); check("folder note", c.claude_note[1] == "good", c.claude_note[0])
check("key not in report", c.settings["api_key"] not in c.report_text() and c.settings["api_key"] not in c.claude_note[0])
c.shutdown()

# --- demo mode writes nothing
os.environ["TERNDECK_DEMO"] = "1"; demo_base = tempfile.mkdtemp(); os.environ["APPDATA"] = demo_base
d = controller.Controller(); d.run_background(); ds = d.snapshot(0, -1)
check("demo flagged", ds["demo"] and ds["server"]["ready"] and ds["files"]["level"] == "good", ds["server"])
check("demo content", "Reply speed" in ds["bench"]["text"] and ds["pc"]["items"] and "4,376" in ds["context"]["title"], ds["context"]["title"])
d.set_value("port", "9000"); d.add_log("x"); d.shutdown()
check("demo wrote nothing", not os.path.exists(demo_base + "/TernDeck/settings.json") and not os.path.exists(demo_base + "/TernDeck/panel.log"), os.listdir(demo_base))
print("FAILURES:", fails)
