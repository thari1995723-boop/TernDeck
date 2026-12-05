"""Context slider, placement, build_command, context-shift, 256K clamp, RAM check."""
import json

import core
import controller


M = 5993834848


def test_nearest_and_clamp():
    assert core.nearest_context(30000) == 32768
    assert core.nearest_context("x") == 32768
    assert core.nearest_context(99999999) == 262144
    assert core.nearest_context(1) == 8192
    assert core.nearest_context(70000) == 65536
    assert core.nearest_context(100000) == 98304
    assert core.nearest_context(200000) == 196608
    assert core.MAX_CONTEXT == 262144
    assert max(core.CONTEXT_STEPS) == 262144
    assert 98304 in core.CONTEXT_STEPS
    assert 131072 in core.CONTEXT_STEPS
    assert 196608 in core.CONTEXT_STEPS
    assert 65536 in core.CONTEXT_STEPS


def test_kv_and_placement():
    assert 1000 < core.kv_mib(32768, "q8_0") < 1200
    r = core.resolve_profile(32768, "q8_0", "auto", 8188, M)
    assert r["where"] == "gpu" and r["level"] == "good" and r["kv_on_gpu"]
    r = core.resolve_profile(32768, "f16", "auto", 8188, M)
    assert r["where"] == "ram" and not r["kv_on_gpu"] and "RAM" in r["message"]
    r = core.resolve_profile(65536, "q8_0", "auto", 8188, M)
    assert r["where"] == "ram"
    r = core.resolve_profile(65536, "q4_0", "auto", 8188, M)
    assert r["where"] == "gpu" and "not tested" in r["message"]
    r = core.resolve_profile(32768, "q8_0", "auto", 8188, M, mtp=True)
    assert r["where"] == "gpu"
    r = core.resolve_profile(32768, "q8_0", "auto", 6144, M)
    assert r["where"] == "ram"
    r = core.resolve_profile(32768, "q8_0", "auto", None, M)
    assert r["where"] == "ram" and "not known" in r["message"]
    r = core.resolve_profile(32768, "f16", "gpu", 8188, M)
    assert r["where"] == "gpu" and r["level"] == "bad"
    r = core.resolve_profile(32768, "q8_0", "ram", 8188, M)
    assert r["where"] == "ram" and "you chose" in r["message"]
    r = core.resolve_profile(131072, "q8_0", "auto", 8188, M, ram_mib=32 * 1024)
    assert r["where"] == "ram"
    assert "9 to 10" in r["message"] or "slower" in r["message"]
    assert "q8" in r["message"].lower() or "128K" in r["message"] or "64K" in r["message"]


def test_ram_check_blocks_huge_step():
    # 16 GB: model (~5.7 GB) + 4 GB Windows margin leave room for mid contexts,
    # but 256K q8 (plus model + margin) does not fit.
    mid = 16 * 1024
    assert not core.context_fits_ram(262144, "q8_0", M, mid)
    assert core.context_fits_ram(32768, "q8_0", M, mid)
    allowed = core.allowed_context_steps("q8_0", M, mid)
    assert allowed
    assert 262144 not in allowed
    assert 32768 in allowed
    assert max(allowed) < 262144
    clamped = core.clamp_context_to_ram(262144, "q8_0", M, mid)
    assert clamped == max(allowed)
    # Tiny 8 GB: almost nothing fits the formula; slider still has the smallest step.
    tiny = 8 * 1024
    assert core.allowed_context_steps("q8_0", M, tiny) == [core.CONTEXT_STEPS[0]]
    # Plenty of RAM: all steps allowed
    big = 64 * 1024
    assert core.context_fits_ram(262144, "q4_0", M, big)
    assert 262144 in core.allowed_context_steps("q4_0", M, big)


def test_build_command_flags():
    cmd = core.build_command("s", "m", (32768, "q8_0", True), 8080)
    assert cmd[cmd.index("--cache-type-k") + 1] == "q8_0"
    assert "--no-kv-offload" not in cmd
    assert "--context-shift" not in cmd
    cmd = core.build_command("s", "m", (65536, "f16", False), 8080)
    assert "--cache-type-k" not in cmd and "--no-kv-offload" in cmd
    assert cmd[cmd.index("-c") + 1] == "65536"
    cmd = core.build_command("s", "m", (32768, "q4_0", False), 8080)
    assert cmd[cmd.index("--cache-type-v") + 1] == "q4_0" and "--no-kv-offload" in cmd
    cmd = core.build_command("s", "m", "Agent - 32K compressed q8 (GPU)", 8080)
    assert cmd[cmd.index("--cache-type-k") + 1] == "q8_0"
    on = core.build_command("s", "m", (32768, "q8_0", True), 8080, context_shift=True)
    assert "--context-shift" in on
    off = core.build_command("s", "m", (32768, "q8_0", True), 8080, context_shift=False)
    assert "--context-shift" not in off
    huge = core.build_command("s", "m", (999999, "f16", False), 8080)
    assert huge[huge.index("-c") + 1] == "262144"
    big = core.build_command("s", "m", (131072, "q8_0", False), 8080)
    assert big[big.index("-c") + 1] == "131072"
    assert "--no-kv-offload" in big


def test_assess_tight():
    gpu_full = {"temp": 60, "mem_used": 7900.0, "mem_total": 8188.0}
    ram = {"percent": 50, "used": 8.0, "total": 16.0}
    lv, ov, msgs = core.assess(gpu_full, ram)
    assert lv["gpu_mem"] == "bad" and ov == "bad"
    lv, ov, msgs = core.assess(gpu_full, ram, tight_ok=True)
    assert lv["gpu_mem"] == "watch" and ov == "watch"
    assert any("Tight but working" in m for m in msgs)


def test_load_settings_clamp(isolated_home):
    path = core.settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"preset": "Agent - 32K compressed q4 (GPU)", "port": 8099}), encoding="utf-8")
    s = core.load_settings()
    assert (s["context"], s["cache"], s["placement"]) == (32768, "q4_0", "gpu")
    assert s["port"] == 8099
    assert s["context_shift"] is False
    assert s["mcp_allow_writes"] is False
    assert s["proxy_enabled"] is False
    assert s["proxy_port"] == 8081
    assert s["thinking"] in core.THINKING_LEVELS
    path.unlink()
    s = core.load_settings()
    assert (s["context"], s["cache"], s["placement"]) == (32768, "q8_0", "auto")
    path.write_text(json.dumps({"context": 999999, "cache": "bogus", "placement": "x"}), encoding="utf-8")
    s = core.load_settings()
    assert s["context"] == 262144
    assert s["cache"] == "q8_0" and s["placement"] == "auto"
    # Old 64K settings still load
    path.write_text(json.dumps({"context": 65536, "cache": "q8_0", "placement": "auto"}), encoding="utf-8")
    s = core.load_settings()
    assert s["context"] == 65536


def test_controller_context_slider(isolated_home):
    c = controller.Controller()
    c.stats = ({"name": "x", "mem_used": 1000.0, "mem_total": 8188.0, "load": 0, "temp": 50},
               {"percent": 40, "used": 6.0, "total": 32.0})
    c.have_stats = True
    snap = c.snapshot()
    assert snap["context_steps"] == list(core.CONTEXT_STEPS)
    assert snap["settings"]["context"] == 32768
    assert "mcp" in snap and "proxy" in snap
    c.set_value("context", 49000)
    assert c.settings["context"] == 49152
    c.set_value("context", 999999)
    assert c.settings["context"] in core.CONTEXT_STEPS
    assert c.settings["context"] <= 262144
    c.set_value("context", "abc")
    assert c.settings["context"] == 32768
    c.set_value("context_shift", True)
    assert c.settings["context_shift"] is True
    assert c.config()[6] is True
    cmd = core.build_command(*c.config()[:4], mtp=False, mmproj="", context_shift=c.config()[6])
    assert "--context-shift" in cmd
    c.set_value("thinking", "high")
    assert c.settings["thinking"] == "high"
    c.set_value("thinking", "nope")
    assert c.settings["thinking"] == "high"
    # Tiny RAM blocks huge context
    c.stats = ({"name": "x", "mem_used": 1000.0, "mem_total": 8188.0, "load": 0, "temp": 50},
               {"percent": 40, "used": 4.0, "total": 8.0})
    c.set_value("context", 262144)
    assert c.settings["context"] < 262144


def test_context_summary_big_numbers():
    state = core.ServerState()
    state.used = 200_000
    summary = core.context_summary(state, 262144, True)
    assert "200,000" in summary["title"] or "200000" in summary["title"].replace(",", "")
    assert 0 < summary["fraction"] <= 1.0
    assert summary["level"] in ("good", "watch", "bad")


def test_version():
    assert core.APP_VERSION == "7.1"
