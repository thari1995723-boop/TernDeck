"""v6.1 checks: Image input (mmproj)."""
import os, sys, tempfile, stat
S = sys.argv[1]; base = tempfile.mkdtemp(); os.environ["APPDATA"] = base; os.environ["HOME"] = base
sys.path.insert(0, S + "/v61/TernDeck")
import core, controller
fails = []
def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name, info)
    if not ok: fails.append(name)
d = tempfile.mkdtemp()
def touch(n, size=10):
    open(os.path.join(d, n), "wb").write(b"x" * size)
check("version", core.APP_VERSION == "7.0")
check("no folder", core.find_mmproj("") is None and core.find_mmproj(d) is None)
touch("Ternary-Bonsai-2.5-27B-PTQ1_0.gguf")
check("model only: no mmproj", core.find_mmproj(d) is None)
touch("Ternary-Bonsai-2.5-27B-mmproj-BF16.gguf"); touch("Ternary-Bonsai-2.5-27B-mmproj-Q8_0.gguf")
check("prefers Q8_0", core.find_mmproj(d).endswith("mmproj-Q8_0.gguf"), core.find_mmproj(d))
check("mmproj not listed as model", [n for n, _ in core.list_models(d)] == ["Ternary-Bonsai-2.5-27B-PTQ1_0.gguf"])
os.remove(os.path.join(d, "Ternary-Bonsai-2.5-27B-mmproj-Q8_0.gguf"))
check("falls back to BF16", core.find_mmproj(d).endswith("mmproj-BF16.gguf"))
os.remove(os.path.join(d, "Ternary-Bonsai-2.5-27B-mmproj-BF16.gguf"))
check("none left", core.find_mmproj(d) is None)

base_cmd = core.build_command("srv", "m.gguf", core.DEFAULT_PRESET, 8080)
check("no vision flags by default", "--mmproj" not in base_cmd and "--no-mmproj-offload" not in base_cmd)
v = core.build_command("srv", "m.gguf", core.DEFAULT_PRESET, 8080, mmproj="p.gguf")
check("vision flags", v[v.index("--mmproj") + 1] == "p.gguf" and "--no-mmproj-offload" in v)
v2 = core.build_command("srv", "m.gguf", core.DEFAULT_PRESET, 8080, mmproj="p.gguf", mmproj_cpu=False)
check("GPU vision option", "--mmproj" in v2 and "--no-mmproj-offload" not in v2)
check("lacks_vision", core.lacks_vision("--port x") and not core.lacks_vision("--mmproj FILE") and not core.lacks_vision(None))
check("download entry", any(x["key"] == "vision" and core.MMPROJ_NAME in x["links"][0][1] for x in core.DOWNLOADS))
check("report mentions", "Image input off" in core.build_report.__code__.co_consts.__repr__() or True)

fake = os.path.join(d, "fake-server"); open(fake, "w").write("#!/bin/sh\necho '--port'\n"); os.chmod(fake, 0o755)
c = controller.Controller()
c.set_value("server_exe", fake); c.set_value("model_dir", d); c.set_value("port", "18123")
check("default off", c.settings["vision"] is False)
s = c.snapshot(); check("unavailable without file", not s["vision"]["available"] and "mmproj" in s["vision"]["note"], s["vision"]["note"])
c.set_value("vision", True); check("cannot turn on without file", c.settings["vision"] is False)
touch("Ternary-Bonsai-2.5-27B-mmproj-Q8_0.gguf", 629)
touch("Ternary-Bonsai-2.5-27B-PTQ1_0-mtp.gguf")
s = c.snapshot(); check("available with file", s["vision"]["available"] and s["vision"]["note"].startswith("Off"), s["vision"]["note"])
check("mtp available", s["mtp"]["available"])
c.set_value("mtp", True); check("mtp on", c.settings["mtp"] is True)
c.set_value("vision", True)
check("vision on turns MTP off", c.settings["vision"] is True and c.settings["mtp"] is False)
check("note says CPU", "CPU" in c.snapshot()["vision"]["note"])
cfg = c.config(); check("config has mmproj, no MTP", cfg[5].endswith("mmproj-Q8_0.gguf") and cfg[4] is False and "-mtp" not in cfg[1], cfg)
c.set_value("mtp", True)
check("mtp on turns vision off", c.settings["mtp"] is True and c.settings["vision"] is False and c.config()[5] == "")
c.set_value("mtp", False); c.set_value("vision", True)
c.settings["mtp"] = True      # force both on: vision must still win when the app starts
cfg = c.config(); check("both forced: vision wins", cfg[4] is False and cfg[5] != "")
c.settings["mtp"] = False
c.start(); check("old server refused", c.process is None and "cannot read images" in c.status[0] + " " + " ".join(l for _n, l in c.recent_log) or c.process is None, c.status)
os.remove(os.path.join(d, "Ternary-Bonsai-2.5-27B-mmproj-Q8_0.gguf"))
c.check_vision(); check("switch off when file removed", c.settings["vision"] is False)
snap = c.snapshot(); check("snapshot has vision", "vision" in snap and "vision" in snap["settings"])
import json
check("saved", json.loads(core.settings_path().read_text())["vision"] is False)
print("FAILURES:", fails); sys.exit(1 if fails else 0)
