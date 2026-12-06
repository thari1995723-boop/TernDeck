"""Everything the app does, without any window code: settings, the llama-server process,
the health and speed readings, and one "snapshot" that the window shows.

The window calls the public methods; it never changes anything here directly."""
import json
import os
import queue
import secrets
import subprocess
import sys
import threading
import time
import traceback
from collections import deque
from pathlib import Path

import chatstore
import core
import proxy
import tools
import winjob

LOG_LINES = 600
TITLES = {"good": "Everything looks good", "watch": "Watch your laptop",
          "bad": "Something is wrong", "unknown": "Some readings are missing"}
CHECKS = ("mtp", "vision", "auto_summary", "allow_downloads", "keep_awake", "claude_simple",
          "notify_app", "notify_desktop", "animations", "context_shift",
          "mcp_allow_writes", "proxy_enabled")
LONG_REPLY_SECONDS = 20          # a reply this long triggers "reply finished" when you are away
DEMO_FLAG = "TERNDECK_DEMO"      # set to 1 to fill the app with sample data for screenshots


class Controller:
    def __init__(self):
        self.lock = threading.RLock()
        self.settings = core.load_settings()
        self.process = None
        self.reader = None
        self.stopping = False
        self.running_config = None
        self.running_mtp = False
        self.running_vision = False
        self.starts = 0                 # counts server starts, so the chat page reloads
        self.ready = False
        self.status = ("Stopped", "unknown")
        self.events = queue.Queue()
        self.closing = threading.Event()
        self.recent_log = deque(maxlen=LOG_LINES)     # (number, line)
        self.log_number = 0
        self.log_clears = 0
        self.errors = deque(maxlen=10)
        self.report_number = 0          # goes up when the window should show the report
        self.stats = (None, None)       # latest (gpu, ram)
        self.have_stats = False
        self.tracker = core.SpeedTracker()
        self.state = core.ServerState()
        self.awake = False
        self.testing = False
        self.test = ("Start the model, then press Test connection.", "unknown")
        self.models = []
        self.demo = os.environ.get(DEMO_FLAG) == "1"
        self.stage = 0                  # load step while the model starts
        self.started_at = 0.0
        self.pc = None                  # (info, judgement) once detected
        self.pc_busy = False
        self.benching = False
        self.bench = ("Start the model, then press Speed test.", "unknown", "")
        self.bench_text = ""            # last finished result, for the report
        self.claude_note = ("", "unknown")
        self._conflict = (0.0, "")
        self.window_active = True
        self.notes = deque(maxlen=50)   # pop-ups: dict(n, level, title, text, app)
        self.note_number = 0
        self._announced_ready = False
        self._ctx_alert = "good"
        self._busy_since = None
        self._shift_cache = ("", True)   # (server_exe, supports --context-shift)
        try:
            self.job, job_error = winjob.KillOnClose(), ""
        except OSError as e:
            self.job, job_error = None, str(e)
        self.add_log(f"--- App started (v{core.APP_VERSION}) ---")
        if job_error:
            self.add_log(f"Note: the server may stay open if this app crashes ({job_error}).")
        self.refresh_models()
        if self.demo:
            self._fill_demo()

    def run_background(self):
        threading.excepthook = self._thread_error
        if self.demo:
            return
        for target in (self._health_loop, self._slots_loop, self._tick_loop):
            threading.Thread(target=target, daemon=True).start()
        self.detect_pc()

    # ---------- pop-up notifications ----------
    def notify(self, level, title, text, app=True, desktop=True):
        """Queue a pop-up. 'app' = show inside the window, 'desktop' = Windows notification
        (only sent when the window is not the active one and the switch is on)."""
        with self.lock:
            self.note_number += 1
            self.notes.append({"n": self.note_number, "level": level, "title": title,
                               "text": text, "app": app})
            send = (desktop and self.settings["notify_desktop"] and not self.window_active
                    and not self.demo)
        if send:
            threading.Thread(target=self._desktop, args=(title, text), daemon=True).start()

    def _desktop(self, title, text):
        problem = core.desktop_notify(title, text)
        if problem:
            self.add_log("Notification: " + problem)

    def set_focus(self, active):
        self.window_active = bool(active)

    def test_notification(self):
        """Settings page button: show both kinds of pop-up once."""
        self.notify("good", "TernDeck test", "If you can read this, pop-ups work.",
                    desktop=False)
        problem = core.desktop_notify("TernDeck test", "If you can read this, Windows "
                                      "notifications work.")
        if problem:
            self.notify("bad", "Windows notification failed", problem, desktop=False)
            self.add_log("Notification: " + problem)

    # ---------- this PC ----------
    def detect_pc(self):
        with self.lock:
            if self.pc_busy:
                return
            self.pc_busy = True
        folder = self.settings["model_dir"]

        def worker():
            try:
                info = core.detect_pc(folder)
                self.events.put(("pc", (info, core.assess_pc(info))))
            except Exception as e:
                self.events.put(("pc", (None, repr(e))))

        threading.Thread(target=worker, daemon=True).start()

    # ---------- settings ----------
    def save(self):
        if self.demo:
            return
        try:
            core.save_settings(self.settings)
        except OSError as e:
            self.add_log(f"Could not save settings: {e}")

    def set_value(self, key: str, value):
        with self.lock:
            if key in CHECKS:
                self.settings[key] = bool(value)
                # Image input and MTP need more GPU memory together than 8 GB has.
                if key == "vision" and value and self.settings["mtp"]:
                    self.settings["mtp"] = False
                    self.add_log("Note: Image input and MTP cannot be used together, so MTP is now off.")
                elif key == "mtp" and value and self.settings["vision"]:
                    self.settings["vision"] = False
                    self.add_log("Note: Image input and MTP cannot be used together, so Image input is now off.")
            elif key == "preset" and value in core.PRESET_PROFILES:
                self.settings["preset"] = value
                (self.settings["context"], self.settings["cache"],
                 self.settings["placement"]) = core.PRESET_PROFILES[value]
            elif key in ("agent_folder", "search_key", "searxng_url", "github_token") and isinstance(value, str):
                self.settings[key] = value.strip()[:500]
            elif key == "search_provider" and value in tools.PROVIDERS:
                self.settings["search_provider"] = value
            elif key == "memory_dir" and isinstance(value, str):
                self.settings["memory_dir"] = value.strip()
            elif key == "thinking" and value in core.THINKING_LEVELS:
                self.settings["thinking"] = value
            elif key == "active_project" and isinstance(value, str):
                self.refresh_projects()
                if value == "" or value in {p["id"] for p in self.settings["projects"]}:
                    self.settings["active_project"] = value
            elif key == "summary_at":
                try:
                    self.settings["summary_at"] = min(98, max(50, int(value)))
                except (TypeError, ValueError):
                    return
            elif key == "context":
                self.settings["context"] = self._clamp_context(value)
            elif key == "cache" and value in core.CACHE_LEVELS:
                self.settings["cache"] = value
                self.settings["context"] = self._clamp_context(self.settings["context"])
            elif key == "placement" and value in core.PLACEMENTS:
                self.settings["placement"] = value
            elif key == "model_name" and value in [name for name, _size in self.models]:
                self.settings[key] = value
            elif key in ("server_exe", "model_dir") and isinstance(value, str):
                self.settings[key] = os.path.normpath(value) if value else ""
            elif key == "port":
                text = str(value).strip()
                if not (text.isdigit() and 1024 <= int(text) <= 65535):
                    return
                self.settings[key] = int(text)
            elif key == "proxy_port":
                text = str(value).strip()
                if not (text.isdigit() and 1024 <= int(text) <= 65535):
                    return
                port = int(text)
                if port == self.settings["port"]:
                    return
                self.settings["proxy_port"] = port
            else:
                return
            if key == "model_dir":
                self.refresh_models()
            self.check_mtp()
            self.check_vision()
            if key in ("proxy_enabled", "proxy_port", "port", "context", "summary_at", "api_key"):
                self._sync_proxy()
            self.save()

    def ram_mib(self):
        """Total system RAM in MiB from the live reading or PC check, or None."""
        ram = self.stats[1] if self.stats else None
        if ram and ram.get("total"):
            return float(ram["total"]) * 1024  # stats use GB
        if self.pc and self.pc[0] and self.pc[0].get("ram_gb"):
            try:
                return float(self.pc[0]["ram_gb"]) * 1024
            except (TypeError, ValueError):
                pass
        return None

    def _model_bytes(self) -> int:
        path, _mtp = self.model_to_run()
        try:
            return Path(path).stat().st_size if path else 0
        except OSError:
            return 0

    def _clamp_context(self, value) -> int:
        return core.clamp_context_to_ram(
            value, self.settings.get("cache") or core.DEFAULT_CACHE,
            self._model_bytes() or int(5.99e9), self.ram_mib())

    def refresh_models(self):
        with self.lock:
            found = core.list_models(self.settings["model_dir"])
            names = {name.lower() for name, _size in found}
            # An -mtp file next to its normal file is chosen by the MTP switch, not the menu.
            self.models = [
                (name, size) for name, size in found
                if not (core.is_mtp_model(name) and name[:-9].lower() + ".gguf" in names)]
            listed = [name for name, _size in self.models]
            saved = self.settings["model_name"]
            if core.is_mtp_model(saved) and saved not in listed:
                saved = saved[:-9] + saved[-5:]
            if saved not in listed:
                saved = listed[0] if listed else ""
            self.settings["model_name"] = saved
            self.check_mtp()
            self.check_vision()
            self.save()

    def check_mtp(self):
        """Switch MTP off if its file is gone."""
        folder, name = self.settings["model_dir"], self.settings["model_name"]
        if name and self.settings["mtp"] and not core.model_pair(folder, name)[1]:
            self.settings["mtp"] = False
            self.add_log("Note: the -mtp model file was not found, so MTP is now off.")
            self.save()

    # ---------- Tern Harness: saved chats and memory notes ----------
    def memory_folder(self) -> str:
        return self.settings["memory_dir"] or str(core.default_memory_dir())

    def refresh_projects(self):
        """Drop projects whose folder is gone. Never deletes anything on disk."""
        alive = core.live_projects(self.settings.get("projects"))
        self.settings["projects"] = alive
        if self.settings.get("active_project") not in {""} | {p["id"] for p in alive}:
            self.settings["active_project"] = ""

    def projects_info(self) -> dict:
        self.refresh_projects()
        return {"projects": list(self.settings["projects"]),
                "active": self.settings.get("active_project") or ""}

    def add_project(self, folder: str) -> dict:
        """Add a real folder as a project. Returns projects_info."""
        folder = str(folder or "").strip()
        try:
            path = Path(folder)
            if not path.is_dir():
                return self.projects_info()
            folder = str(path.resolve())
        except OSError:
            return self.projects_info()
        with self.lock:
            self.refresh_projects()
            for p in self.settings["projects"]:
                if p["folder"].lower() == folder.lower():
                    self.settings["active_project"] = p["id"]
                    self.save()
                    return self.projects_info()
            pid = secrets.token_hex(4)
            name = Path(folder).name
            self.settings["projects"].append({"id": pid, "name": name, "folder": folder})
            self.settings["active_project"] = pid
            try:
                core.project_store_dir(folder).mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
            self.save()
            return self.projects_info()

    def remove_project(self, project_id: str) -> dict:
        """Remove a project from the list only. The folder on disk is never deleted."""
        with self.lock:
            self.refresh_projects()
            self.settings["projects"] = [p for p in self.settings["projects"]
                                         if p["id"] != str(project_id or "")]
            if self.settings.get("active_project") == project_id:
                self.settings["active_project"] = ""
            self.save()
            return self.projects_info()

    def active_project_folder(self) -> str:
        """Folder of the open Tern Harness project, or '' for General."""
        self.refresh_projects()
        pid = self.settings.get("active_project") or ""
        for p in self.settings["projects"]:
            if p["id"] == pid:
                return p["folder"]
        return ""

    def effective_agent_folder(self) -> str:
        """File tools use the open project folder; General falls back to Agents folder."""
        return self.active_project_folder() or (self.settings.get("agent_folder") or "")

    def tool_settings(self) -> dict:
        s = dict(self.settings)
        s["agent_folder"] = self.effective_agent_folder()
        return s

    def store(self, project_id=None):
        """Chat store for General (memory folder) or a project (.terndeck under its folder)."""
        if project_id is None:
            project_id = self.settings.get("active_project") or ""
        if project_id:
            self.refresh_projects()
            for p in self.settings["projects"]:
                if p["id"] == project_id:
                    return chatstore.ChatStore(core.project_store_dir(p["folder"]))
        return chatstore.ChatStore(self.memory_folder())

    def chat_list(self):
        return self.store().list()

    def chat_load(self, chat_id):
        return self.store().load(chat_id)

    def chat_save(self, chat):
        if isinstance(chat, dict):
            chat = dict(chat)
            chat["project"] = self.settings.get("active_project") or ""
        return self.store().save(chat)

    def chat_delete(self, chat_id):
        return self.store().delete(chat_id)

    def memory_read(self):
        return chatstore.ChatStore(self.memory_folder()).memory_text()

    def memory_prompt(self):
        return chatstore.ChatStore(self.memory_folder()).memory_for_prompt()

    def memory_write(self, text):
        return chatstore.ChatStore(self.memory_folder()).write_memory(text)

    def memory_add(self, title, summary):
        return chatstore.ChatStore(self.memory_folder()).add_summary(title, summary)

    # ---------- agent tools ----------
    def tool_schemas(self, research=False):
        return tools.schemas(self.tool_settings(), bool(research))

    def tool_describe(self, name, args):
        return tools.describe(str(name), args, self.tool_settings())

    def tool_run(self, name, args, approved=False):
        # Not under self.lock: a slow web request must not freeze the window.
        return tools.run(str(name), args, self.tool_settings(), approved is True)

    def test_search(self):
        text = tools.run("web_search", {"query": "llama.cpp github"}, dict(self.settings))
        return text

    def save_report(self, title, text):
        """Save a Research mode report in <memory folder>/reports. Returns the file path or ''."""
        folder = Path(self.memory_folder()) / "reports"
        slug = "".join(ch if ch.isalnum() else "-" for ch in str(title).lower()).strip("-")[:50] or "report"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{time.strftime('%Y-%m-%d-%H%M')}-{slug}.md"
            path.write_text(str(text)[:300_000], encoding="utf-8")
            return str(path)
        except OSError:
            return ""

    def tools_info(self) -> dict:
        s = self.settings
        return {"folder": s["agent_folder"], "effective_folder": self.effective_agent_folder(),
                "provider": s["search_provider"],
                "key_set": bool(s["search_key"]), "searxng_url": s["searxng_url"],
                "github_token_set": bool(s["github_token"]), "allow_downloads": s["allow_downloads"],
                "providers": [{"key": k, "label": v[0], "needs_key": v[1], "url": v[2]}
                              for k, v in tools.PROVIDERS.items()]}

    def context_shift_info(self) -> dict:
        exe = self.settings.get("server_exe") or ""
        if exe != self._shift_cache[0]:
            supported = True
            if exe and Path(exe).is_file():
                help_text = core.server_help(exe)
                if core.lacks_context_shift(help_text):
                    supported = False
            self._shift_cache = (exe, supported)
        supported = self._shift_cache[1]
        return {"supported": supported,
                "note": ("When the context is full, the server drops the oldest half and keeps going. "
                         "The model may forget the oldest messages. Helps other apps that call the API "
                         "directly. Experimental.")
                if supported else
                "This llama-server does not support --context-shift, so the switch is hidden."}

    def check_vision(self):
        """Switch Image input off if its file is gone."""
        if self.settings["vision"] and not core.find_mmproj(self.settings["model_dir"]):
            self.settings["vision"] = False
            self.add_log("Note: the image (mmproj) file was not found, so Image input is now off.")
            self.save()

    def vision_info(self) -> dict:
        found = core.find_mmproj(self.settings["model_dir"])
        if not found:
            note = ("Not available. It needs the mmproj file in the model folder "
                    f"({core.MMPROJ_NAME}). See Downloads.")
        elif self.settings["vision"]:
            note = (f"On. Start loads: {Path(found).name} (on the CPU, so images are read "
                    "a little slower). Faster replies (MTP) is off while this is on.")
        else:
            note = f"Off. Found: {Path(found).name}"
        return {"available": bool(found), "note": note}

    def mtp_info(self) -> dict:
        folder, name = self.settings["model_dir"], self.settings["model_name"]
        fast = core.model_pair(folder, name)[1] if name else None
        run_name, use_mtp = core.model_to_run(folder, name, self.settings["mtp"])
        if not name:
            note = "Choose a model file first."
        elif not fast:
            note = ("Not available. It needs this file in the model folder: "
                    f"{name[:-5]}-mtp.gguf")
        elif use_mtp:
            note = f"On. Start loads: {run_name}"
        elif core.is_mtp_model(run_name):
            note = f"Off. Start loads {run_name} without drafting."
        else:
            note = f"Off. Start loads: {run_name}"
        return {"available": bool(fast), "note": note}

    # ---------- what will run / what is running ----------
    def model_to_run(self):
        """(full path of the file Start will load, use MTP)."""
        name, use_mtp = core.model_to_run(
            self.settings["model_dir"], self.settings["model_name"],
            self.settings["mtp"] and not self.settings["vision"])
        return str(Path(self.settings["model_dir"]) / name) if name else "", use_mtp

    def vram_mib(self):
        """Total GPU memory in MiB (from the live reading, else from the PC check), or None."""
        gpu = self.stats[0] if self.stats else None
        if gpu and gpu.get("mem_total"):
            return float(gpu["mem_total"])
        if self.pc and self.pc[0]:
            nvidia = [g["vram_mb"] for g in self.pc[0].get("gpus", [])
                      if g.get("vendor") == "NVIDIA" and g.get("vram_mb")]
            if nvidia:
                return float(max(nvidia))
        return None

    def memory_plan(self) -> dict:
        """Where the chat memory goes for the chosen settings, with a plain-words reason."""
        s = self.settings
        path, use_mtp = self.model_to_run()
        try:
            size = Path(path).stat().st_size if path else 0
        except OSError:
            size = 0
        return core.resolve_profile(s["context"], s["cache"], s["placement"], self.vram_mib(),
                                    size or 5.99e9, use_mtp, self.ram_mib())

    def mcp_exe_path(self) -> str:
        """Path of TernDeckMCP.exe next to the main exe, or mcp_app.py for development."""
        if getattr(sys, "frozen", False):
            return str(Path(sys.executable).with_name("TernDeckMCP.exe"))
        return str(Path(__file__).resolve().parent / "mcp_app.py")

    def mcp_info(self) -> dict:
        """Ready-to-copy MCP client snippets. Sources recorded in REPORT.md."""
        exe = self.mcp_exe_path()
        if exe.lower().endswith(".exe"):
            command, args = exe, []
        else:
            command, args = sys.executable, [exe]
        entry = {"command": command, "args": args}
        claude = {"mcpServers": {"terndeck": dict(entry)}}
        cursor = {"mcpServers": {"terndeck": dict(entry)}}
        if args:
            args_toml = ", ".join(f'"{a.replace(chr(92), "/")}"' for a in args)
            codex = (f'[mcp_servers.terndeck]\ncommand = "{command.replace(chr(92), "/")}"\n'
                     f"args = [{args_toml}]\n")
        else:
            codex = f'[mcp_servers.terndeck]\ncommand = "{command.replace(chr(92), "/")}"\n'
        return {
            "exe": exe,
            "allow_writes": bool(self.settings.get("mcp_allow_writes")),
            "claude_json": json.dumps(claude, indent=2),
            "cursor_json": json.dumps(cursor, indent=2),
            "codex_toml": codex,
            "claude_path": r"%APPDATA%\Claude\claude_desktop_config.json",
            "cursor_path": r"%USERPROFILE%\.cursor\mcp.json",
            "codex_path": r"%USERPROFILE%\.codex\config.toml",
        }

    def _sync_proxy(self):
        """Start or stop the smart-context proxy to match settings and server state."""
        s = self.settings
        want = bool(s.get("proxy_enabled") and self.process and self.ready and not self.stopping)
        if want:
            ok, msg = proxy.start_proxy(
                int(s.get("proxy_port") or core.DEFAULT_PROXY_PORT),
                int(s["port"]), s["api_key"], self.context_size(),
                int(s.get("summary_at") or 90))
            if not ok:
                self.add_log(msg)
                self.settings["proxy_enabled"] = False
                self.notify("bad", "Smart context proxy", msg, app=True)
            else:
                proxy.update_settings(s["api_key"], self.context_size(),
                                      int(s.get("summary_at") or 90), int(s["port"]))
        else:
            proxy.stop_proxy()

    def config(self):
        path, use_mtp = self.model_to_run()
        mmproj = (core.find_mmproj(self.settings["model_dir"]) or "") \
            if self.settings["vision"] else ""
        plan = self.memory_plan()
        profile = (plan["context"], plan["cache"], plan["kv_on_gpu"])
        shift = bool(self.settings.get("context_shift"))
        return (self.settings["server_exe"], path, profile,
                self.settings["port"], use_mtp, mmproj, shift)

    def active_config(self):
        """The settings the server runs with, or the chosen ones when it is stopped."""
        return self.running_config if self.process and self.running_config else self.config()

    def context_size(self) -> int:
        return self.active_config()[2][0]

    def check_files(self):
        if self.demo:
            return "good", "Model and server found."
        return core.check_files(self.settings["server_exe"], self.model_to_run()[0])

    # ---------- server control ----------
    def start(self):
        with self.lock:
            if self.process is not None:
                return
            self.check_mtp()
            self.check_vision()
            level, text = self.check_files()
            if level == "bad":
                self.fail(text)
                return
            config = self.config()
            exe, model_path, preset, port, use_mtp, mmproj, context_shift = config
            if core.port_in_use(port):
                self.fail(f"Port {port} is already in use. Close the other server "
                          "or change the port.")
                return
            help_text = core.server_help(exe)
            if use_mtp and core.lacks_mtp(help_text):
                self.fail("This llama-server is too old for MTP. Switch Faster replies "
                          "(MTP) off, then press Start.")
                return
            if context_shift and core.lacks_context_shift(help_text):
                self.settings["context_shift"] = False
                self.save()
                self.add_log("Note: this llama-server does not support --context-shift, so it is now off.")
                context_shift = False
            if mmproj:
                if core.lacks_vision(help_text):
                    self.fail("This llama-server cannot read images. Switch Image input off, "
                              "then press Start.")
                    return
                cpu = help_text is None or "--no-mmproj-offload" in help_text
            else:
                cpu = True
            command = core.build_command(exe, model_path, preset, port, mtp=use_mtp,
                                         mmproj=mmproj, mmproj_cpu=cpu,
                                         context_shift=context_shift)
            try:
                process = subprocess.Popen(
                    command, cwd=str(Path(exe).parent),
                    env=core.server_env(self.settings["api_key"]),
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace", creationflags=core.NO_WINDOW)
            except OSError as e:
                self.fail(f"Could not start the server: {e}")
                return
            job_error = ""
            if self.job is not None:
                try:
                    self.job.add(process)
                except OSError as e:
                    job_error = str(e)
            self.process, self.stopping, self.ready = process, False, False
            self.running_config, self.running_mtp = config, use_mtp
            self.running_vision = bool(mmproj)
            self.starts += 1
            self.stage, self.started_at = 0, time.monotonic()
            self._announced_ready, self._ctx_alert, self._busy_since = False, "good", None
            self.bench = ("Wait for Ready, then press Speed test.", "unknown", "")
            self._clear_log_lines()
            self.tracker.reset()
            self.state.reset()
            self.add_log("> " + subprocess.list2cmdline(command))
            if job_error:
                self.add_log("Note: the server may stay open if this app crashes "
                             f"({job_error}).")
            self.test = ("Wait for Ready, then press Test connection.", "unknown")
            self.status = ("Loading the model...", "watch")
            self.reader = threading.Thread(target=self._read_output, args=(process,),
                                           daemon=True)
            self.reader.start()

    def stop(self, then_start: bool = False):
        with self.lock:
            process = self.process
            if process is None or self.stopping:
                return
            self.stopping, self.ready = True, False
            self.status = ("Stopping...", "watch")

        def worker():
            try:
                self._kill(process)
            except (OSError, subprocess.SubprocessError) as e:
                self.events.put(("error", f"Could not stop the server: {e!r}"))
            self.events.put(("stopped", (process, then_start)))

        threading.Thread(target=worker, daemon=True).start()

    def restart(self):
        self.stop(then_start=True)

    @staticmethod
    def _kill(process):
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

    def _finished(self, process):
        if process is self.process:
            self.process, self.ready, self.stopping = None, False, False
            self.tracker.feed_slots(False, 0, time.monotonic())
            self.state.reset()
            if not self.testing:
                self.test = ("Start the model, then press Test connection.", "unknown")
            self._sync_proxy()

    def fail(self, text):
        self.status = (text, "bad")
        self.errors.append(text)
        self.add_log("ERROR: " + text)
        self.notify("bad", "TernDeck: the model did not run", text)

    def shutdown(self):
        """Stop the server and let the laptop sleep again. Safe to call twice."""
        self.closing.set()
        proxy.stop_proxy()
        if self.demo:
            return
        with self.lock:
            process = self.process
            self.stopping = True
        if process is not None:
            try:
                self._kill(process)
            except (OSError, subprocess.SubprocessError):
                pass
        with self.lock:
            self._finished(process)

    # ---------- agents ----------
    def claude_setup(self) -> str:
        with self.lock:
            port = self.active_config()[3]
            return core.claude_snippet(port, self.settings["api_key"], self.context_size(),
                                       self.settings["claude_simple"])

    def write_claude_folder(self, folder: str):
        """Write the settings file Claude Code reads in that folder (beats global settings)."""
        with self.lock:
            port = self.active_config()[3]
            context, key = self.context_size(), self.settings["api_key"]
            simple = self.settings["claude_simple"]
        try:
            path = core.write_claude_folder_settings(folder, port, key, context, simple)
            self.claude_note = (f"Saved: {core.redact(path)}\nOpen a new PowerShell window in "
                                "that folder and run: claude", "good")
            self.add_log("Claude Code settings written for a folder.")
        except (OSError, ValueError) as e:
            self.claude_note = (f"Not saved: {e}", "bad")
            self.add_log(f"Claude Code settings not written: {e}")

    def claude_conflict(self) -> str:
        now = time.monotonic()
        if now - self._conflict[0] > 3:
            self._conflict = (now, core.claude_global_conflict(self.active_config()[3]))
        return self._conflict[1]

    def can_test(self) -> bool:
        return bool(self.process and self.ready and not self.testing and not self.benching
                    and not self.state.busy)

    def test_connection(self):
        with self.lock:
            if not self.can_test():
                return
            process = self.process
            port = self.running_config[3]
            simple, key = self.settings["claude_simple"], self.settings["api_key"]
            self.testing = True
            self.test = ("Sending a question and a tool call. This can take a few minutes.",
                         "unknown")

        def worker():
            try:
                results = core.test_connection(port, key, simple)
            except Exception as e:      # always give the button back
                results = [("Test", False, repr(e), 0.0)]
            self.events.put(("test", (process, results)))

        threading.Thread(target=worker, daemon=True).start()

    def _show_test(self, process, results):
        self.testing = False
        if process is not self.process or self.stopping:
            self.test = ("The server stopped or restarted. Test again.", "watch")
            return
        text = "\n".join(f"{name}: {'PASS' if ok else 'FAIL'} ({seconds:.0f} s) {detail}"
                         for name, ok, detail, seconds in results)
        passed = all(ok for _name, ok, _detail, _seconds in results)
        self.test = (text, "good" if passed else "bad")
        self.add_log("Connection test\n" + text)
        self.notify("good" if passed else "bad", "Test connection",
                    "All checks passed." if passed else "A check failed. See Agents.")

    # ---------- speed test ----------
    def speed_test(self):
        with self.lock:
            if not self.can_test():
                return
            process, port = self.process, self.running_config[3]
            key, context = self.settings["api_key"], self.context_size()
            preset, model = core.profile_label(self.running_config[2]), Path(self.running_config[1]).name
            self.benching = True
            self.bench = ("Running the speed test: 3 short replies. Please wait...", "unknown", "")

        def progress(number, total):
            self.events.put(("bench_step", (process, number, total)))

        def worker():
            try:
                result = core.speed_test(port, key, progress=progress)
            except Exception as e:
                result = {"runs": [], "prompt_tps": None, "gen_tps": None, "error": repr(e)}
            text = core.speed_test_text(result, context, preset, model)
            self.events.put(("bench", (process, result, text)))

        threading.Thread(target=worker, daemon=True).start()

    def _show_bench(self, process, result, text):
        self.benching = False
        if process is not self.process or self.stopping:
            self.bench = ("The server stopped or restarted. Test again.", "watch", "")
            return
        if result["error"]:
            self.bench = (text, "bad", "")
        else:
            self.bench = (text, core.speed_level(result["gen_tps"]), text)
            self.bench_text = text
            self.tracker.last_gen = result["gen_tps"]
            if result["prompt_tps"]:
                self.tracker.last_prompt = result["prompt_tps"]
        self.add_log(text)
        self.notify("bad" if result["error"] else "good", "Speed test finished",
                    text.splitlines()[1] if not result["error"] else text)

    # ---------- logs and errors ----------
    def add_log(self, text):
        with self.lock:
            for line in text.splitlines():
                self.log_number += 1
                self.recent_log.append((self.log_number, line))
            if not self.demo:
                core.write_log(text, self.settings["api_key"])

    def _clear_log_lines(self):
        self.recent_log.clear()
        self.log_clears += 1

    def clear_log(self):
        with self.lock:
            self._clear_log_lines()
            self.errors.clear()

    def log_text(self) -> str:
        with self.lock:
            return core.redact("\n".join(line for _n, line in self.recent_log),
                               self.settings["api_key"])

    def report_text(self) -> str:
        with self.lock:
            context = core.context_summary(self.state, self.context_size(),
                                           self.process is not None)["title"]
            return core.build_report(
                {**self.settings, "preset": core.profile_label(self.config()[2])}, self.status[0], self.errors,
                [line for _n, line in self.recent_log], *self.stats,
                speed_text=self.tracker.report_text(), extra=context,
                pc_text=core.pc_report_text(self.pc[0]) if self.pc and self.pc[0] else "",
                bench_text=self.bench_text)

    def app_error(self, text):
        """Record a bug in this app and show the report."""
        with self.lock:
            if self.errors and self.errors[-1] == text:
                return
            self.errors.append(text)
            self.add_log(text)
            self.report_number += 1

    def _thread_error(self, info):
        text = "".join(traceback.format_exception(info.exc_type, info.exc_value,
                                                  info.exc_traceback))
        self.events.put(("error", "Background error:\n" + text))

    # ---------- background work ----------
    def _read_output(self, process):
        for line in process.stdout:
            self.events.put(("log", line.rstrip()))

    def _health_loop(self):
        while not self.closing.is_set():
            try:
                process, config = self.process, self.running_config
                health = core.server_health(config[3]) if process and config else "offline"
                self.events.put(("stats", (process, health, core.read_gpu(), core.read_ram())))
            except Exception as e:  # keep monitoring if one reading fails
                self.events.put(("error", f"Monitor error: {e!r}"))
            self.closing.wait(2)

    def _slots_loop(self):
        """Once a second, ask the server whether it is writing a reply (for the live meter)."""
        while not self.closing.is_set():
            try:
                process, config = self.process, self.running_config
                if process and config and not self.stopping:
                    reading = core.read_slots(config[3], self.settings["api_key"])
                    if reading is not None:
                        self.events.put(("slots", (process, reading, time.monotonic())))
            except Exception as e:
                self.events.put(("error", f"Speed reading error: {e!r}"))
            self.closing.wait(1.0)

    def _tick_loop(self):
        # Keep-awake belongs to the thread that asked for it, so only this thread sets it.
        while not self.closing.is_set():
            try:
                self.tick()
            except Exception:
                self.app_error("App error:\n" + traceback.format_exc())
            self.closing.wait(0.2)
        self._set_awake(False)

    def tick(self):
        """Take in everything the other threads reported."""
        restart = False
        with self.lock:
            for _ in range(500):
                try:
                    kind, data = self.events.get_nowait()
                except queue.Empty:
                    break
                if kind == "log":
                    self.add_log(data)
                    self.stage = core.load_step(data, self.stage)
                    self.tracker.feed_line(data)
                    was_busy = self.state.busy
                    self.state.feed_line(data)
                    if was_busy and not self.state.busy:        # reply finished
                        self.tracker.feed_slots(False, 0, time.monotonic())
                        self._reply_finished()
                elif kind == "slots":
                    process, (processing, decoded, used), when = data
                    if process is self.process and not self.stopping:
                        self.tracker.feed_slots(processing, decoded, when)
                        self.state.feed_slots(processing, used)
                elif kind == "stats":
                    self._take_stats(*data)
                elif kind == "test":
                    self._show_test(*data)
                elif kind == "bench":
                    self._show_bench(*data)
                elif kind == "bench_step":
                    process, number, total = data
                    if process is self.process and self.benching:
                        self.bench = (f"Running the speed test: reply {number} of {total}. "
                                      "Please wait...", "unknown", "")
                elif kind == "pc":
                    info, judged = data
                    self.pc_busy = False
                    if info is None:
                        self.add_log("PC detection failed: " + str(judged))
                        self.pc = (None, {"level": "unknown", "title": "PC detection failed",
                                          "items": [("unknown", str(judged))]})
                    else:
                        self.pc = (info, judged)
                elif kind == "error":
                    self.app_error(data)
                elif kind == "stopped":
                    process, then_start = data
                    if process is self.process:
                        self._finished(process)
                        self.status = ("Stopped", "unknown")
                        restart = restart or then_start
            self._check_process()
            self._busy_watch()
            self._context_watch()
            self.update_awake()
        if restart:
            self.start()

    def _busy_watch(self):
        """Remember when a reply started, so a long one can announce itself."""
        if self.state.busy and self._busy_since is None:
            self._busy_since = time.monotonic()

    def _reply_finished(self):
        began, self._busy_since = self._busy_since, None
        if began is not None and time.monotonic() - began >= LONG_REPLY_SECONDS:
            self.notify("good", "Reply finished", "The model finished writing.", app=False)

    def _context_watch(self):
        if not self.process or self.stopping:
            return
        level = core.context_summary(self.state, self.context_size(), True)["level"]
        if level not in ("watch", "bad"):
            self._ctx_alert = "good" if level == "good" else self._ctx_alert
            return
        if level != self._ctx_alert and not (level == "watch" and self._ctx_alert == "bad"):
            self._ctx_alert = level
            self.notify(level, "Context " + ("almost full" if level == "bad" else "filling up"),
                        core.context_summary(self.state, self.context_size(), True)["title"])

    def _take_stats(self, process, health, gpu, ram):
        self.stats, self.have_stats = (gpu, ram), True
        self.check_mtp()            # the -mtp file may have been removed
        self.check_vision()         # so may the mmproj file
        if process is None or process is not self.process or self.stopping:
            return
        was_ready = self.ready
        self.ready = health == "ready"
        if self.ready and not self._announced_ready:
            self._announced_ready = True
            self.notify("good", "Model ready", f"Context {self.context_size():,} tokens. "
                        "You can chat now.")
        if self.ready != was_ready:
            self._sync_proxy()
        if self.ready:
            extras = (", MTP on" if self.running_mtp else "") + \
                (", Image input on" if self.running_vision else "")
            self.status = (f"Ready - context {self.context_size():,} tokens{extras}", "good")
        else:
            self.status = ("Loading the model...", "watch")

    def _check_process(self):
        process = self.process
        if process is None or self.stopping or process.poll() is None:
            return
        # Wait until the last server messages have arrived.
        if (self.reader and self.reader.is_alive()) or not self.events.empty():
            return
        mtp = self.running_mtp
        text = "\n".join(line for _n, line in self.recent_log).lower()
        self._finished(process)
        if "out of memory" in text or "failed to allocate" in text:
            message = "Not enough memory. Pick a RAM preset or lower context, and close apps."
        else:
            message = f"Server stopped unexpectedly (code {process.returncode}). See the log."
        if mtp:
            message += " To go back, switch Faster replies (MTP) off and press Start."
        if self.running_vision:
            message += " To go back, switch Image input off and press Start."
        self.fail(message)
        self.report_number += 1

    def _set_awake(self, want: bool):
        if want != self.awake:
            self.awake = want
            core.keep_awake(want)

    def update_awake(self):
        self._set_awake(bool(self.settings["keep_awake"] and self.process
                             and not self.stopping and self.state.busy))

    # ---------- what the window shows ----------
    def snapshot(self, after: int = 0, notes_after: int = -1) -> dict:
        """Everything on screen. 'after' is the last log line number the window has;
        'notes_after' the last pop-up it has (-1: first call, send none)."""
        with self.lock:
            s = self.settings
            running = self.process is not None
            level, file_text = self.check_files()
            gpu, ram = self.stats
            context = core.context_summary(self.state, self.context_size(),
                                           running and not self.stopping)
            speed = core.speed_summary(self.tracker, running and not self.stopping)
            if self.state.draft is not None:
                speed["detail"] += f"   Draft guesses accepted: {self.state.draft * 100:.0f}%"
            port = self.active_config()[3]
            return {
                "settings": {**{k: s[k] for k in ("server_exe", "model_dir", "model_name",
                                                  "port", "proxy_port", "context", "cache",
                                                  "placement", "thinking", *CHECKS)},
                             "preset": core.profile_label(self.config()[2])},
                "presets": list(core.PRESET_PROFILES),
                "context_steps": list(core.CONTEXT_STEPS),
                "cache_levels": [{"key": k, "label": v[0]} for k, v in core.CACHE_LEVELS.items()],
                "thinking_levels": list(core.THINKING_LEVELS),
                "plan": self.memory_plan(),
                "tools": self.tools_info(),
                "projects": self.projects_info(),
                "mcp": self.mcp_info(),
                "proxy": {"enabled": bool(s.get("proxy_enabled")),
                          "running": proxy.running(),
                          "port": int(s.get("proxy_port") or core.DEFAULT_PROXY_PORT),
                          "note": ("Point the other app to port "
                                   f"{s.get('proxy_port') or core.DEFAULT_PROXY_PORT} "
                                   "instead of 8080.")},
                "context_shift": self.context_shift_info(),
                "chat": {"memory_dir": self.memory_folder(), "auto_summary": s["auto_summary"],
                         "summary_at": s["summary_at"], "port": port,
                         "ready": bool(running and self.ready and not self.stopping),
                         "starts": self.starts, "context": self.context_size(),
                         "vision": bool(running and self.running_vision),
                         "thinking": s.get("thinking") or core.DEFAULT_THINKING},
                "models": [{"name": n, "label": f"{n}  ({size / 1e9:.2f} GB)"}
                           for n, size in self.models],
                "mtp": self.mtp_info(),
                "vision": self.vision_info(),
                "files": {"level": level, "text": file_text},
                "server": {
                    "status": self.status[0], "level": self.status[1], "running": running,
                    "stopping": self.stopping, "ready": running and self.ready,
                    "can_start": not running and level != "bad",
                    "pending": bool(running and not self.stopping
                                    and self.config() != self.running_config),
                    "busy": self.state.busy, "starts": self.starts,
                    "stage": self.stage, "steps": core.LOAD_STEPS,
                    "elapsed": (time.monotonic() - self.started_at)
                               if running and not self.ready else 0},
                "bench": {"text": self.bench[0], "level": self.bench[1],
                          "running": self.benching, "can": self.can_test()},
                "claude": {"conflict": self.claude_conflict(), "note": self.claude_note[0],
                           "level": self.claude_note[1]},
                "pc": self._pc(),
                "notes": {"last": self.note_number,
                          "items": [] if notes_after < 0 else
                          [n for n in self.notes if n["n"] > notes_after]},
                "demo": self.demo, "version": core.APP_VERSION,
                "api": {"base": f"http://{core.HOST}:{port}",
                        "openai": f"http://{core.HOST}:{port}/v1",
                        "model": core.MODEL_ALIAS},
                "test": {"text": self.test[0], "level": self.test[1],
                         "running": self.testing, "can": self.can_test()},
                "speed": speed,
                "context": context,
                "health": self._health(gpu, ram),
                "downloads": core.download_status(s, gpu, self.have_stats),
                "log": {"clears": self.log_clears, "last": self.log_number,
                        "lines": [core.redact(line, s["api_key"])
                                  for n, line in self.recent_log if n > after]},
                "report": self.report_number,
            }

    def _pc(self) -> dict:
        if self.pc is None:
            return {"title": "Checking your PC...", "level": "unknown", "items": [],
                    "busy": True}
        judged = self.pc[1]
        return {"title": judged["title"], "level": judged["level"],
                "items": [{"level": lv, "text": core.redact(t)} for lv, t in judged["items"]],
                "busy": self.pc_busy}

    def _fill_demo(self):
        """Sample data for screenshots (TERNDECK_DEMO=1). Nothing is saved or started."""
        class Sleeper:          # stands in for the server process
            def poll(self): return None
        s = self.settings
        base = r"C:\Users\you\Desktop\TernDeck"
        s.update(server_exe=base + r"\llama-server\llama-server.exe", model_dir=base + r"\models",
                 model_name="Ternary-Bonsai-2.5-27B-PTQ1_0.gguf", port=8080,
                 preset="Agent - 32K compressed q8 (GPU)", context=32768, cache="q8_0",
                 placement="gpu", api_key="local-demo-key")
        self.models = [(s["model_name"], 5.93e9)]
        self.process, self.ready, self.starts = Sleeper(), True, 1
        self.running_config = self.config()
        self.status = ("Ready - context 32,768 tokens", "good")
        self.stats = ({"name": "NVIDIA GeForce RTX 4070 Laptop GPU", "mem_used": 7066.0,
                       "mem_total": 8188.0, "load": 96.0, "temp": 64.0},
                      {"used": 20.5, "total": 31.7, "percent": 64.7})
        self.have_stats = True
        self.tracker.last_gen, self.tracker.last_prompt = 34.4, 753.0
        self.tracker.replies, self.tracker.gen_tokens, self.tracker.gen_seconds = 2, 4376, 133.0
        self.state.used = 4376
        self.test = ("Question: PASS (2 s) It answered: 'pong'\nTool call: PASS (3 s) "
                     "It called get_weather for Paris.", "good")
        info = {"cpu": "13th Gen Intel(R) Core(TM) i7-13620H", "cores": 10, "threads": 16,
                "os": "Windows-11-10.0.26100-SP0", "ram_gb": 31.7, "disk_free_gb": 312.0,
                "gpus": [{"name": "NVIDIA GeForce RTX 4070 Laptop GPU", "vram_mb": 8188.0,
                          "driver": "566.36", "vendor": "NVIDIA"}]}
        self.pc = (info, core.assess_pc(info))
        result = {"runs": [{"prompt_tps": 750.0, "gen_tps": g, "prompt_n": 640, "gen_n": 128,
                            "seconds": 5.0} for g in (34.4, 33.9, 32.6)],
                  "prompt_tps": 750.0, "gen_tps": 33.9, "error": ""}
        text = core.speed_test_text(result, 32768, s["preset"], s["model_name"])
        self.bench, self.bench_text = (text, "good", text), text
        for line in (
                r"> C:\Users\you\Desktop\TernDeck\llama-server\llama-server.exe -m [HOME]\models\Ternary-Bonsai-2.5-27B-PTQ1_0.gguf -ngl 99 -c 32768 -np 1 --host 127.0.0.1 --port 8080 --alias bonsai --min-p 0 --cache-type-k q8_0 --cache-type-v q8_0",
                "0.00.186.983 I srv  llama_server: initializing ...",
                "0.03.043.574 I srv    load_model: initializing, n_slots = 1, n_ctx_slot = 32768",
                "0.03.048.781 I srv  server_on_li: listening on http://127.0.0.1:8080",
                "12.14.462.872 I slot launch_slot_: id  0 | task 721 | processing task, is_child = 0",
                "12.16.292.103 I slot print_timing: id  0 | task 721 |       total time =    1829.18 ms /    88 tokens"):
            self.add_log(line)

    def _health(self, gpu, ram) -> dict:
        if not self.have_stats:
            return {"title": "Checking laptop health...", "level": "unknown", "gpu": "",
                    "meters": [], "advice": []}
        tight_ok = bool(self.ready and self.process and (self.running_mtp or self.running_vision))
        levels, overall, messages = core.assess(gpu, ram, tight_ok)
        g = gpu or {}
        meters = []
        used, total = g.get("mem_used"), g.get("mem_total")
        if used is not None and total:
            meters.append(("GPU memory", f"{used / 1024:.1f} / {total / 1024:.1f} GB",
                           used / total, levels["gpu_mem"]))
        else:
            meters.append(("GPU memory", "-", 0, "unknown"))
        for title, field, unit, lvl in (
                ("GPU load", "load", "%", "good"),
                ("GPU temperature", "temp", " °C", levels.get("gpu_temp", "unknown"))):
            value = g.get(field)
            meters.append((title, "-", 0, "unknown") if value is None
                          else (title, f"{value:.0f}{unit}", value / 100, lvl))
        if ram:
            meters.append(("RAM", f"{ram['used']:.1f} / {ram['total']:.1f} GB",
                           ram["percent"] / 100, levels["ram"]))
        return {"title": TITLES[overall], "level": overall,
                "gpu": g.get("name") or "No NVIDIA GPU reading",
                "meters": [{"title": t, "value": v, "fraction": max(0.0, min(1.0, f)),
                            "level": lv} for t, v, f, lv in meters],
                "advice": messages}
