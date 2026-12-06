"""Logic with no window code: settings, models, server command, health checks."""
import html
import json
import os
import platform
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime
from pathlib import Path

import psutil

APP_NAME = "TernDeck"
APP_VERSION = "7.1"
OLD_APP_NAME = "LocalModelPanel"     # earlier versions; their settings are copied over once
MODEL_ALIAS = "bonsai"
HOST = "127.0.0.1"          # this laptop only
LARGE_MODEL_BYTES = 7.0e9   # likely tight on an 8 GB GPU
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# Extra RAM kept free for Windows when judging big context steps (MiB).
WINDOWS_RAM_MARGIN_MIB = 4096
DEFAULT_PROXY_PORT = 8081
GPU_CONTEXT_SOFT_MAX = 65536   # above this, cache is expected to live in RAM on 8 GB GPUs

# name: (context tokens, keep the context cache on the GPU?)
PRESETS = {
    "Fast chat - 16K (GPU)": (16384, True),
    "Agent - 32K (RAM)": (32768, False),
    "Agent - 32K compressed q8 (GPU)": (32768, True),
    "Agent - 32K compressed q4 (GPU)": (32768, True),
    "Large project - 64K (RAM)": (65536, False),
}
DEFAULT_PRESET = "Agent - 32K (RAM)"

# Presets that store the context cache in a smaller number format (experimental).
CACHE_TYPES = {
    "Agent - 32K compressed q8 (GPU)": "q8_0",
    "Agent - 32K compressed q4 (GPU)": "q4_0",
}

# Faster replies: "-mtp" model files carry a small draft head. Settings are the ones
# PrismML uses on NVIDIA GPUs (SPECULATIVE.md in their Bonsai-demo project).
MTP_FLAGS = ["--spec-type", "draft-mtp", "--spec-draft-n-max", "3",
             "--spec-draft-p-min", "0.1"]
# ---- context slider, cache compression and automatic memory placement ----
# Model listing: Ternary Bonsai 2.5 27B supports 256K (262144) context.
CONTEXT_STEPS = (8192, 16384, 24576, 32768, 40960, 49152, 57344, 65536,
                 98304, 131072, 196608, 262144)
MAX_CONTEXT = 262144
DEFAULT_CONTEXT = 32768
THINKING_LEVELS = ("off", "low", "medium", "high")
DEFAULT_THINKING = "medium"
# cache type: (menu text, bits per value). f16 = no compression.
CACHE_LEVELS = {
    "f16": ("Off (f16): best quality, most memory", 16.0),
    "q8_0": ("Light (q8): recommended", 8.5),
    "q4_0": ("Strong (q4): smallest, not tested yet", 4.5),
}
DEFAULT_CACHE = "q8_0"
PLACEMENTS = ("auto", "gpu", "ram")
# Estimates, in MiB. The cache of Ternary Bonsai 27B takes about 64 KiB per token when
# it is not compressed. The numbers fit what was measured on an 8 GB laptop
# (32K, q8, GPU: 7.0 GB used; with MTP: 7.8 GB).
KV_F16_MIB_PER_TOKEN = 0.0625
GPU_RESERVE_MIB = 900           # Windows desktop, compute buffers, safety margin
MTP_EXTRA_MIB = 450             # the MTP file is bigger and keeps a small extra cache

# Quick presets: name -> (context, cache type, placement)
PRESET_PROFILES = {
    "Fast chat - 16K (GPU)": (16384, "f16", "gpu"),
    "Agent - 32K (RAM)": (32768, "f16", "ram"),
    "Agent - 32K compressed q8 (GPU)": (32768, "q8_0", "gpu"),
    "Agent - 32K compressed q4 (GPU)": (32768, "q4_0", "gpu"),
    "Large project - 64K (RAM)": (65536, "f16", "ram"),
}


def default_memory_dir() -> Path:
    return settings_path().parent / "memory"


def nearest_context(value) -> int:
    """The slider step closest to a number (default if it is not a number).
    Never above MAX_CONTEXT (256K)."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return DEFAULT_CONTEXT
    number = min(MAX_CONTEXT, max(0, number))
    return min(CONTEXT_STEPS, key=lambda step: abs(step - number))


def kv_mib(context: int, cache: str) -> float:
    return context * KV_F16_MIB_PER_TOKEN * CACHE_LEVELS.get(cache, CACHE_LEVELS["f16"])[1] / 16


def ram_need_mib(context: int, cache: str, model_bytes: int) -> float:
    """Estimated RAM needed for this context step: KV + model + Windows margin."""
    return kv_mib(context, cache) + (model_bytes or 0) / 1048576 + WINDOWS_RAM_MARGIN_MIB


def context_fits_ram(context: int, cache: str, model_bytes: int, ram_mib) -> bool:
    """False when the step needs more RAM than the PC has (unknown RAM = allow)."""
    if ram_mib is None:
        return True
    try:
        total = float(ram_mib)
    except (TypeError, ValueError):
        return True
    return ram_need_mib(context, cache, model_bytes) <= total


def allowed_context_steps(cache: str, model_bytes: int, ram_mib) -> list:
    """Slider steps that fit in system RAM for the chosen compression.
    Always keeps at least the smallest step so the slider never empties."""
    cache = cache if cache in CACHE_LEVELS else DEFAULT_CACHE
    allowed = [step for step in CONTEXT_STEPS
               if context_fits_ram(step, cache, model_bytes, ram_mib)]
    return allowed or [CONTEXT_STEPS[0]]


def clamp_context_to_ram(context, cache: str, model_bytes: int, ram_mib) -> int:
    """Nearest allowed step; falls back to the smallest step if none fit."""
    step = nearest_context(context)
    allowed = allowed_context_steps(cache, model_bytes, ram_mib)
    if not allowed:
        return CONTEXT_STEPS[0]
    if step in allowed:
        return step
    # Pick the largest allowed step that is still <= the wanted one, else the smallest allowed.
    below = [s for s in allowed if s <= step]
    return below[-1] if below else allowed[0]


def big_context_note(context: int, cache: str) -> str:
    """Plain-words advice for contexts above 64K (RAM, speed, compression)."""
    if context <= GPU_CONTEXT_SOFT_MAX:
        return ""
    tip = ("Above 64K the chat memory lives in RAM on this kind of laptop, so replies are slower "
           "(about 9 to 10 tokens/s at 64K in RAM, versus about 36 on the GPU). ")
    if context >= 196608:
        tip += "For 192K and 256K, strong compression (q4) is suggested to save RAM. "
    elif context >= 65536:
        tip += "For 64K to 128K, light compression (q8) is suggested. "
    if cache == "q4_0":
        tip += "q4 lowers quality a little. "
    return tip


def resolve_profile(context: int, cache: str, placement: str, vram_mib, model_bytes: int,
                    mtp: bool = False, ram_mib=None) -> dict:
    """Decide where the chat memory (KV cache) lives and say why, in plain words.
    Returns {"context", "cache", "kv_on_gpu", "where", "level", "message", "ram_ok", "ram_block"}."""
    cache = cache if cache in CACHE_LEVELS else DEFAULT_CACHE
    context = clamp_context_to_ram(context, cache, model_bytes, ram_mib)
    kv = kv_mib(context, cache)
    free = None
    if vram_mib:
        free = vram_mib - GPU_RESERVE_MIB - model_bytes / 1048576 - (MTP_EXTRA_MIB if mtp else 0) - kv
    allowed = allowed_context_steps(cache, model_bytes, ram_mib)
    ram_ok = context in allowed if allowed else True
    ram_block = ""
    if ram_mib is not None and allowed and max(CONTEXT_STEPS) not in allowed:
        top = allowed[-1]
        need = ram_need_mib(MAX_CONTEXT, cache, model_bytes)
        ram_block = (f"Some larger context steps are blocked: they need more RAM than this PC has "
                     f"(about {need / 1024:.1f} GB for 256K with this compression, "
                     f"including the model and 4 GB for Windows; this PC has "
                     f"{float(ram_mib) / 1024:.1f} GB). Largest step that fits: "
                     f"{top // 1024}K.")
    if placement == "gpu":
        where = "gpu"
        if free is not None and free < 0:
            level, why = "bad", (f"Chat memory on the GPU (you chose this). It needs about {kv / 1024:.1f} GB "
                                 "and probably does not fit. Choose Auto, a smaller context or more compression.")
        else:
            level, why = "good", f"Chat memory on the GPU (you chose this): fast. About {kv / 1024:.1f} GB."
    elif placement == "ram":
        where, level = "ram", "watch"
        why = f"Chat memory in RAM (you chose this): slower, about 4 times. About {kv / 1024:.1f} GB of RAM."
    elif free is None:
        where, level = "ram", "watch"
        why = "Chat memory in RAM (slower): the GPU memory size is not known yet."
    elif free >= 0:
        where, level = "gpu", "good"
        why = (f"Chat memory on the GPU: fast. It needs about {kv / 1024:.1f} GB and "
               f"about {free / 1024:.1f} GB should stay free.")
    else:
        where, level = "ram", "watch"
        why = (f"Chat memory in RAM: slower. It needs about {kv / 1024:.1f} GB, "
               "too much for your GPU. A smaller context or more compression can bring it back to the GPU.")
    why += big_context_note(context, cache)
    if cache == "q4_0":
        why += " Strong compression (q4) is not tested yet."
    if ram_block and context == (allowed[-1] if allowed else context):
        why = why + " " + ram_block
    return {"context": context, "cache": cache, "kv_on_gpu": where == "gpu",
            "where": where, "level": level, "message": why.strip(),
            "ram_ok": ram_ok, "ram_block": ram_block,
            "allowed_steps": allowed}


def profile_label(profile) -> str:
    """Short text for a profile tuple (context, cache, kv_on_gpu)."""
    context, cache, on_gpu = profile
    for name, (c, k, p) in PRESET_PROFILES.items():
        if (c, k) == (context, cache) and (p == "gpu") == on_gpu:
            return name
    return f"Custom - {context // 1024}K {cache} ({'GPU' if on_gpu else 'RAM'})"


# Image input: the vision part is a separate optional "mmproj" file. It runs on the CPU
# (--no-mmproj-offload) so the GPU keeps its free memory.
MMPROJ_NAME = "Ternary-Bonsai-2.5-27B-mmproj-Q8_0.gguf"
CONTEXT_LIMITS = (75, 90)       # percent of context used: watch, bad

# value < first = good, value <= second = watch, above = bad
LIMITS = {"gpu_temp": (80, 86), "gpu_mem": (90, 96), "ram": (80, 90)}

# Speed colours (tokens per second): below first = slow (red), up to second = ok (amber),
# above = good (green). The bar is full at SPEED_BAR_MAX. Edit to taste.
SPEED_LIMITS = (3.0, 8.0)
SPEED_BAR_MAX = 40.0

# Things to download. "status" names the check shown next to the title (see download_status).
BONSAI_HF = "https://huggingface.co/prism-ml/Ternary-Bonsai-2.5-27B-GGUF"
DOWNLOADS = [
    {"key": "server", "title": "llama-server (PrismML version)", "status": "server",
     "note": "Needed. Download the Windows x64 CUDA zip, plus the CUDA DLLs zip with the same "
             "CUDA number, and unzip both into one folder. Pick a CUDA 12 pair if your "
             "NVIDIA driver is old.",
     "links": [("Open releases", "https://github.com/PrismML-Eng/llama.cpp/releases/latest")]},
    {"key": "model", "title": "Ternary Bonsai 2.5 27B model", "status": "model",
     "note": "Needed. The PTQ1_0 file (5.93 GB) is the smallest one and is made for NVIDIA "
             "GPUs. Save it in your model folder.",
     "links": [("Download file", BONSAI_HF + "/resolve/main/Ternary-Bonsai-2.5-27B-PTQ1_0.gguf"),
               ("Model page", BONSAI_HF)]},
    {"key": "mtp", "title": "Faster model file, MTP (optional)", "status": None,
     "note": "Only for the \"Faster replies (MTP)\" switch. Same model with a draft head "
             "(6.23 GB). Save it in your model folder, next to the normal model file.",
     "links": [("Download file",
                BONSAI_HF + "/resolve/main/Ternary-Bonsai-2.5-27B-PTQ1_0-mtp.gguf")]},
    {"key": "vision", "title": "Image input file, mmproj (optional)", "status": None,
     "note": "Only for the \"Image input\" switch. The vision part of the model (0.63 GB). Save "
             "it in your model folder. Keep the file name as downloaded. It cannot be used "
             "together with Faster replies (MTP).",
     "links": [("Download file", BONSAI_HF + "/resolve/main/" + MMPROJ_NAME)]},
    {"key": "driver", "title": "NVIDIA driver", "status": "driver",
     "note": "Needed for the GPU readings and for CUDA. Skip it if the health box already "
             "shows your GPU.",
     "links": [("Open download page", "https://www.nvidia.com/Download/index.aspx")]},
    {"key": "claude", "title": "Claude Code (optional)", "status": None,
     "note": "Only if you want to use the model as a coding agent.",
     "links": [("Open install guide", "https://code.claude.com/docs/en/setup")]},
    {"key": "python", "title": "Python 3 (only to rebuild this app)", "status": None,
     "note": "Not needed to run TernDeck.exe. Tick \"py launcher\" when installing.",
     "links": [("Open download page", "https://www.python.org/downloads/windows/")]},
    {"key": "guide", "title": "PrismML setup guide (official)", "status": None,
     "note": "Kept up to date by the model makers. Check it if a command or file name changes.",
     "links": [("Open guide", "https://github.com/PrismML-Eng/Bonsai-demo")]},
]


# ---------- settings ----------
def settings_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / APP_NAME / "settings.json"


def migrate_old_settings() -> None:
    """First run only: copy settings (and saved chats) from the app's old name."""
    new = settings_path().parent
    old = new.with_name(OLD_APP_NAME)
    try:
        if not old.is_dir():
            return
        if not (new / "settings.json").exists() and (old / "settings.json").is_file():
            new.mkdir(parents=True, exist_ok=True)
            shutil.copy2(old / "settings.json", new / "settings.json")
        if not (new / "webview").exists() and (old / "webview").is_dir():
            shutil.copytree(old / "webview", new / "webview")
    except OSError:
        pass


def load_settings() -> dict:
    migrate_old_settings()
    data = {"model_dir": "", "model_name": "", "server_exe": "",
            "port": 8080, "preset": DEFAULT_PRESET, "api_key": "",
            "context": DEFAULT_CONTEXT, "cache": DEFAULT_CACHE, "placement": "auto",
            "mtp": False, "vision": False, "memory_dir": "", "auto_summary": True,
            "agent_folder": "", "search_provider": "keyless", "search_key": "", "searxng_url": "",
            "github_token": "", "allow_downloads": False,
            "summary_at": 90, "keep_awake": True, "claude_simple": True,
            "notify_app": True, "notify_desktop": False, "animations": True,
            "context_shift": False, "thinking": DEFAULT_THINKING,
            "projects": [], "active_project": "",
            "mcp_allow_writes": False,
            "proxy_enabled": False, "proxy_port": DEFAULT_PROXY_PORT}
    saved_keys = set()
    try:
        saved = json.loads(settings_path().read_text(encoding="utf-8"))
        data.update({k: v for k, v in saved.items() if k in data})
        saved_keys = set(saved)
    except (OSError, ValueError, AttributeError):
        pass
    if data["preset"] not in PRESETS:
        data["preset"] = DEFAULT_PRESET
    if "preset" in saved_keys and "context" not in saved_keys:
        # Settings from an older version: turn the saved preset into the new settings.
        context, cache, placement = PRESET_PROFILES[data["preset"]]
        data.update(context=context, cache=cache, placement=placement)
    data["context"] = nearest_context(data["context"])
    try:
        data["summary_at"] = min(98, max(50, int(data["summary_at"])))
    except (TypeError, ValueError):
        data["summary_at"] = 90
    if not isinstance(data["memory_dir"], str):
        data["memory_dir"] = ""
    if data["cache"] not in CACHE_LEVELS:
        data["cache"] = DEFAULT_CACHE
    if data["placement"] not in PLACEMENTS:
        data["placement"] = "auto"
    if data.get("thinking") not in THINKING_LEVELS:
        data["thinking"] = DEFAULT_THINKING
    data["mcp_allow_writes"] = bool(data.get("mcp_allow_writes"))
    data["proxy_enabled"] = bool(data.get("proxy_enabled"))
    try:
        proxy_port = int(data.get("proxy_port") or DEFAULT_PROXY_PORT)
    except (TypeError, ValueError):
        proxy_port = DEFAULT_PROXY_PORT
    if not (1024 <= proxy_port <= 65535) or proxy_port == int(data.get("port") or 8080):
        proxy_port = DEFAULT_PROXY_PORT
    data["proxy_port"] = proxy_port
    data["projects"] = live_projects(data.get("projects"))
    if data.get("active_project") not in {""} | {p["id"] for p in data["projects"]}:
        data["active_project"] = ""
    if not data["api_key"]:
        data["api_key"] = "local-" + secrets.token_urlsafe(18)
    return data


def live_projects(projects) -> list:
    """Projects whose folder still exists. Missing folders are dropped from the list only."""
    out = []
    seen = set()
    for item in projects or []:
        if not isinstance(item, dict):
            continue
        folder = str(item.get("folder") or "").strip()
        if not folder:
            continue
        try:
            path = Path(folder)
            if not path.is_dir():
                continue
            folder = str(path.resolve())
        except OSError:
            continue
        pid = str(item.get("id") or "").strip()
        if not pid or not re.match(r"^[a-z0-9][a-z0-9-]{0,47}$", pid):
            pid = secrets.token_hex(4)
        if folder in seen:
            continue
        seen.add(folder)
        name = " ".join(str(item.get("name") or path.name).split())[:80] or path.name
        out.append({"id": pid, "name": name, "folder": folder})
    return out


def project_store_dir(folder: str) -> Path:
    """Where a project's chats are saved: <folder>/.terndeck/."""
    return Path(folder) / ".terndeck"


def save_settings(data: dict) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


# ---------- logs ----------
LOG_FILE_LIMIT = 2_000_000


def log_path() -> Path:
    return settings_path().with_name("panel.log")


def redact(text: str, api_key: str = "") -> str:
    """Hide the API key and the Windows user folder before text is saved or shared."""
    if api_key:
        text = text.replace(api_key, "[API KEY]")
    home = str(Path.home())
    if len(home) > 3:
        for form in (home, home.replace("\\", "/")):
            text = text.replace(form, "[HOME]")
    return text


def write_log(text: str, api_key: str = "") -> None:
    """Append to panel.log. Logging must never crash the app."""
    try:
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > LOG_FILE_LIMIT:
            path.replace(path.with_suffix(".old.log"))
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with path.open("a", encoding="utf-8", errors="replace") as f:
            for line in redact(text, api_key).splitlines():
                f.write(f"{stamp}  {line}\n")
    except OSError:
        pass


def build_report(settings: dict, status: str, errors, log_lines, gpu, ram,
                 speed_text: str = "", extra: str = "", pc_text: str = "",
                 bench_text: str = "") -> str:
    """Text to paste when asking for help."""
    model = settings["model_name"] or "none"
    try:
        size = (Path(settings["model_dir"]) / settings["model_name"]).stat().st_size
        if settings["model_name"]:
            model += f" ({size / 1e9:.2f} GB)"
    except OSError:
        pass
    gpu_text = "no reading"
    if gpu:
        gpu_text = (f"{gpu['name']}, memory {gpu['mem_used']}/{gpu['mem_total']} MiB, "
                    f"load {gpu['load']}%, temperature {gpu['temp']} C")
    ram_text = "no reading"
    if ram:
        ram_text = f"{ram['used']:.1f}/{ram['total']:.1f} GB ({ram['percent']:.0f}%)"
    lines = [
        f"=== TernDeck {APP_VERSION} report ===",
        f"Time: {datetime.now():%Y-%m-%d %H:%M:%S}",
        f"System: {platform.platform()}",
        *([pc_text] if pc_text else []),
        f"GPU now: {gpu_text}",
        f"RAM: {ram_text}",
        f"Speed: {speed_text or 'no reading'}",
        *([bench_text] if bench_text else []),
        f"Server: {settings['server_exe'] or 'none'}",
        f"Model: {model}",
        f"Preset: {settings['preset']}   Port: {settings['port']}",
        f"Options: MTP switch {'on' if settings.get('mtp') else 'off'}, "
        f"Image input {'on' if settings.get('vision') else 'off'}, "
        f"Claude simple mode {'on' if settings.get('claude_simple') else 'off'}",
        f"Context: {extra or 'no reading'}",
        f"Status: {status}",
        "",
        "--- Errors ---",
        *(list(errors) or ["none recorded"]),
        "",
        "--- Last server messages ---",
        *(list(log_lines)[-150:] or ["none"]),
    ]
    return redact("\n".join(lines), settings["api_key"])


# ---------- models ----------
def list_models(folder: str) -> list:
    """Return [(file name, size in bytes)], skipping vision (mmproj) files."""
    if not folder or not Path(folder).is_dir():
        return []
    found = []
    try:
        for f in Path(folder).iterdir():
            name = f.name.lower()
            if f.is_file() and name.endswith(".gguf") and "mmproj" not in name:
                found.append((f.name, f.stat().st_size))
    except OSError:
        return []
    return sorted(found, key=lambda item: item[0].lower())


def check_files(server_exe: str, model_path: str):
    """Return (level, message). Level 'bad' means Start must stay disabled."""
    if not server_exe or not Path(server_exe).is_file():
        return "bad", "Choose llama-server.exe (from the PrismML llama.cpp zip). Not downloaded yet? See Downloads below."
    if not model_path or not Path(model_path).is_file():
        return "bad", "No model selected. Choose a folder with a .gguf file, or see Downloads below."
    if Path(model_path).stat().st_size > LARGE_MODEL_BYTES:
        return "watch", "Large model: it may not fit in 8 GB of GPU memory."
    return "good", "Model and server found."


# ---------- server ----------
def is_mtp_model(name: str) -> bool:
    return name.lower().endswith("-mtp.gguf")


def model_pair(model_dir: str, name: str):
    """(normal file name or None, MTP file name or None) for the chosen model.
    Both files sit in the same folder and differ only by "-mtp" before ".gguf"."""
    if not name.lower().endswith(".gguf"):
        return name or None, None
    stem, ending = name[:-5], name[-5:]
    if is_mtp_model(name):
        normal, fast = stem[:-4] + ending, name
    else:
        normal, fast = name, f"{stem}-mtp{ending}"

    def present(file_name):
        return file_name if file_name == name or (Path(model_dir) / file_name).is_file() else None

    return present(normal), present(fast)


def model_to_run(model_dir: str, name: str, mtp: bool):
    """(file name to load, use MTP) for the chosen model and the MTP switch."""
    if not name:
        return name, False
    normal, fast = model_pair(model_dir, name)
    if mtp and fast:
        return fast, True
    return normal or name, False


def find_mmproj(model_dir: str):
    """Full path of the vision (mmproj) file in the model folder, or None.
    The Q8_0 file is preferred because it is smaller than the BF16 one."""
    if not model_dir or not Path(model_dir).is_dir():
        return None
    try:
        files = [f for f in Path(model_dir).iterdir()
                 if f.is_file() and f.name.lower().endswith(".gguf")
                 and "mmproj" in f.name.lower()]
    except OSError:
        return None
    if not files:
        return None
    files.sort(key=lambda f: ("q8_0" not in f.name.lower(), f.name.lower()))
    return str(files[0])


def server_help(server_exe: str):
    """The text of "llama-server --help", or None if it cannot be read."""
    try:
        out = subprocess.run(
            [server_exe, "--help"], cwd=str(Path(server_exe).parent), capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=20,
            stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    text = out.stdout + out.stderr
    return text if "--port" in text else None      # anything else is not the help page


def lacks_mtp(help_text) -> bool:
    """True only if the help page was read and it does not list MTP drafting."""
    return help_text is not None and "draft-mtp" not in help_text


def lacks_vision(help_text) -> bool:
    """True only if the help page was read and it does not list --mmproj."""
    return help_text is not None and "--mmproj" not in help_text


def lacks_context_shift(help_text) -> bool:
    """True only if the help page was read and it does not list --context-shift."""
    return help_text is not None and "--context-shift" not in help_text


def build_command(server_exe: str, model_path: str, profile, port: int,
                  mtp: bool = False, mmproj: str = "", mmproj_cpu: bool = True,
                  context_shift: bool = False) -> list:
    """profile: a preset name, or a tuple (context, cache type or None, chat memory on GPU?)."""
    if isinstance(profile, str):
        context, kv_on_gpu = PRESETS[profile]
        cache_type = CACHE_TYPES.get(profile)
    else:
        context, cache_type, kv_on_gpu = profile
        if cache_type == "f16":
            cache_type = None
    context = min(MAX_CONTEXT, int(context))
    cmd = [server_exe, "-m", model_path, "-ngl", "99", "-c", str(context),
           "-np", "1", "--host", HOST, "--port", str(port),
           "--alias", MODEL_ALIAS, "--min-p", "0"]
    if not kv_on_gpu:
        cmd.append("--no-kv-offload")
    if cache_type:
        cmd += ["--cache-type-k", cache_type, "--cache-type-v", cache_type]
    if mtp:
        cmd += MTP_FLAGS
    if mmproj:
        cmd += ["--mmproj", mmproj]
        if mmproj_cpu:
            cmd.append("--no-mmproj-offload")
    if context_shift:
        cmd.append("--context-shift")
    return cmd


def server_env(api_key: str) -> dict:
    # Passed as an environment variable so the key is not in the command line.
    env = dict(os.environ)
    env["LLAMA_API_KEY"] = api_key
    return env


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((HOST, port)) == 0


def server_health(port: int) -> str:
    """'ready', 'loading' or 'offline'."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://{HOST}:{port}/health", timeout=1.5) as r:
            return "ready" if r.status == 200 else "loading"
    except urllib.error.HTTPError as e:
        return "loading" if e.code == 503 else "offline"
    except (OSError, ValueError):
        return "offline"


# ---------- agents ----------
def reply_limit(context: int) -> int:
    """Longest reply Claude Code may ask for. Claude Code keeps this much of the context
    free and compacts earlier when it is larger, so it stays small: 4096 up to 32K,
    and is capped so huge contexts (128K+) do not ask for enormous replies."""
    return min(8192, max(4096, min(context, 65536) // 8))


def claude_env(port: int, api_key: str, context: int, simple: bool) -> dict:
    """Settings that point Claude Code at this server (same in the snippet and the file)."""
    values = {
        "ANTHROPIC_BASE_URL": f"http://{HOST}:{port}",
        "ANTHROPIC_AUTH_TOKEN": api_key,
        "ANTHROPIC_MODEL": MODEL_ALIAS,
        "ANTHROPIC_DEFAULT_HAIKU_MODEL": MODEL_ALIAS,
        "ANTHROPIC_DEFAULT_SONNET_MODEL": MODEL_ALIAS,
        "ANTHROPIC_DEFAULT_OPUS_MODEL": MODEL_ALIAS,
        "CLAUDE_CODE_MAX_CONTEXT_TOKENS": str(context),
        "CLAUDE_CODE_AUTO_COMPACT_WINDOW": str(context),
        "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(reply_limit(context)),
        "CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY": "0",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    }
    if simple:
        values["CLAUDE_CODE_SIMPLE"] = "1"
    return values


def claude_user_settings_path() -> Path:
    return Path.home() / ".claude" / "settings.json"


def claude_global_conflict(port: int, path=None) -> str:
    """A warning when Claude Code's own settings file sends it somewhere else.
    Settings-file values beat the PowerShell setup, which made it connect to the wrong
    address in testing. Returns "" when all is well."""
    path = Path(path) if path else claude_user_settings_path()
    try:
        env = json.loads(path.read_text(encoding="utf-8-sig")).get("env") or {}
        url = str(env.get("ANTHROPIC_BASE_URL") or "")
    except (OSError, ValueError, AttributeError):
        return ""
    ours = f"http://{HOST}:{port}"
    if url and url.rstrip("/") not in (ours, f"http://localhost:{port}"):
        return ("Claude Code's own settings file sends it to " + url + " instead of this "
                "model, and it wins over the PowerShell setup. On the Agents page, use "
                "\"Write settings for a folder\" for the folder you work in.")
    return ""


def write_claude_folder_settings(folder: str, port: int, api_key: str, context: int,
                                 simple: bool) -> str:
    """Write <folder>\\.claude\\settings.local.json for this server. Other entries stay.
    Returns the file path. Raises OSError/ValueError if it cannot be done safely."""
    target = Path(folder) / ".claude" / "settings.local.json"
    data = {}
    if target.exists():
        try:
            data = json.loads(target.read_text(encoding="utf-8-sig"))
        except ValueError:
            raise ValueError("The existing settings.local.json is not valid JSON, "
                             "so it was left alone.")
        if not isinstance(data, dict) or not isinstance(data.get("env", {}), dict):
            raise ValueError("The existing settings.local.json has an unexpected shape, "
                             "so it was left alone.")
    env = data.setdefault("env", {})
    env.pop("ANTHROPIC_API_KEY", None)
    if not simple:
        env.pop("CLAUDE_CODE_SIMPLE", None)
    env.update(claude_env(port, api_key, context, simple))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=2), encoding="utf-8")     # no BOM
    return str(target)


def claude_snippet(port: int, api_key: str, context: int, simple: bool) -> str:
    """PowerShell lines that point Claude Code at this server, in that window only.
    Note: a Claude Code settings file that sets the same names wins over these lines."""
    values = claude_env(port, api_key, context, simple)
    if simple:
        # Simple mode reads the key from ANTHROPIC_API_KEY instead of the auth token.
        values = {("ANTHROPIC_API_KEY" if k == "ANTHROPIC_AUTH_TOKEN" else k): v
                  for k, v in values.items()}
    other = "ANTHROPIC_AUTH_TOKEN" if simple else "ANTHROPIC_API_KEY"
    removed = [other] if simple else [other, "CLAUDE_CODE_SIMPLE"]
    lines = [f"Remove-Item Env:{name} -ErrorAction SilentlyContinue" for name in removed]
    lines += [f'$env:{name}="{value}"' for name, value in values.items()]
    return "\n".join(lines + ["claude"])


TEST_WORD = "pong"
TEST_CITY = "Paris"


def _messages(port: int, api_key: str, simple: bool, body: dict, timeout: float) -> dict:
    headers = {"Content-Type": "application/json", "anthropic-version": "2023-06-01"}
    if simple:
        headers["x-api-key"] = api_key
    else:
        headers["Authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(
        f"http://{HOST}:{port}/v1/messages", data=json.dumps(body).encode("utf-8"),
        headers=headers, method="POST")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", errors="replace"))


def _why(error: Exception) -> str:
    if isinstance(error, urllib.error.HTTPError):
        if error.code in (401, 403):
            return "The server refused the API key."
        return f"The server answered with error {error.code}."
    if isinstance(error, TimeoutError) or "timed out" in str(error):
        return "No answer in time."
    if isinstance(error, OSError):
        return "The server could not be reached."
    return f"The answer could not be read ({type(error).__name__})."


def test_connection(port: int, api_key: str, simple: bool = True, timeout: float = 300) -> list:
    """Send one question and one tool call the way Claude Code talks to the server.
    Returns [(name, passed, detail, seconds)]."""
    tool = {"name": "get_weather", "description": "Get the weather of a city",
            "input_schema": {"type": "object", "properties": {"city": {"type": "string"}},
                             "required": ["city"]}}
    checks = [
        ("Question", f"Reply with exactly one word: {TEST_WORD}", None),
        ("Tool call", f"What is the weather in {TEST_CITY}? Use the get_weather tool.", [tool]),
    ]
    results = []
    for name, prompt, tools in checks:
        body = {"model": MODEL_ALIAS, "max_tokens": 4096,
                "messages": [{"role": "user", "content": prompt}]}
        if tools:
            body["tools"] = tools
        began = time.monotonic()
        try:
            data = _messages(port, api_key, simple, body, timeout)
            blocks = [b for b in data.get("content") or [] if isinstance(b, dict)]
            if tools:
                calls = [b for b in blocks if b.get("type") == "tool_use"]
                passed = any(c.get("name") == "get_weather" and TEST_CITY.lower()
                             in json.dumps(c.get("input")).lower() for c in calls)
                detail = (f"It called get_weather for {TEST_CITY}." if passed else
                          "It used the tool wrongly." if calls else
                          "It answered without calling the tool.")
            else:
                text = "".join(b.get("text", "") for b in blocks
                               if b.get("type") == "text").strip()
                passed = TEST_WORD in text.lower()
                detail = (f"It answered: {text[:50]!r}" if text else
                          "No answer text came back.")
        except Exception as e:          # report every failure as a result
            passed, detail = False, _why(e)
        results.append((name, passed, detail, time.monotonic() - began))
    return results


# ---------- keep the laptop awake ----------
def keep_awake(on: bool) -> bool:
    """Windows only: stop idle sleep while 'on'. Always call from the same thread.
    The screen may still turn off. Closing the lid or pressing power still sleeps."""
    if sys.platform != "win32":
        return False
    import ctypes
    continuous, system_required = 0x80000000, 0x00000001
    flags = continuous | (system_required if on else 0)
    call = ctypes.windll.kernel32.SetThreadExecutionState
    call.argtypes, call.restype = [ctypes.c_uint32], ctypes.c_uint32
    return call(flags) != 0


# ---------- health ----------
def _number(text: str):
    try:
        return float(text.strip())
    except ValueError:
        return None


def parse_gpu_line(line: str):
    parts = [p.strip() for p in line.split(",")]
    if len(parts) != 5:
        return None
    return {"name": parts[0], "mem_used": _number(parts[1]),
            "mem_total": _number(parts[2]), "load": _number(parts[3]),
            "temp": _number(parts[4])}


def read_gpu():
    """First NVIDIA GPU from nvidia-smi, or None."""
    exe = shutil.which("nvidia-smi") or r"C:\Windows\System32\nvidia-smi.exe"
    query = "name,memory.used,memory.total,utilization.gpu,temperature.gpu"
    try:
        out = subprocess.run(
            [exe, f"--query-gpu={query}", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    lines = out.stdout.strip().splitlines()
    if out.returncode != 0 or not lines:
        return None
    return parse_gpu_line(lines[0])


def read_ram() -> dict:
    mem = psutil.virtual_memory()
    return {"used": (mem.total - mem.available) / 1024**3,
            "total": mem.total / 1024**3, "percent": mem.percent}


def level(kind: str, value) -> str:
    if value is None:
        return "unknown"
    good, watch = LIMITS[kind]
    if value < good:
        return "good"
    return "watch" if value <= watch else "bad"


def assess(gpu, ram, tight_ok: bool = False):
    """Return (levels per item, overall level, list of advice messages).
    tight_ok: the model is running fine with Faster replies (MTP) or Image input, which use
    almost all GPU memory on purpose. Full GPU memory is then shown as a watch, not as bad."""
    levels = {"gpu_temp": "unknown", "gpu_mem": "unknown",
              "ram": level("ram", ram["percent"])}
    if gpu:
        levels["gpu_temp"] = level("gpu_temp", gpu["temp"])
        if gpu["mem_used"] is not None and gpu["mem_total"]:
            levels["gpu_mem"] = level("gpu_mem", 100 * gpu["mem_used"] / gpu["mem_total"])
    tight = bool(tight_ok and levels["gpu_mem"] == "bad")
    if tight:
        levels["gpu_mem"] = "watch"
    advice = {
        ("gpu_temp", "watch"): "GPU is warm. Check that the laptop vents are clear.",
        ("gpu_temp", "bad"): "GPU is too hot. Stop the model and let the laptop cool.",
        ("gpu_mem", "watch"): "GPU memory is nearly full. Close video or game apps.",
        ("gpu_mem", "bad"): "GPU memory full: use a smaller context, more compression, or close apps.",
        ("ram", "watch"): "RAM is getting full. Close apps you do not need.",
        ("ram", "bad"): "RAM is almost full. Lower the context or close apps.",
    }
    messages = [advice[(k, v)] for k, v in levels.items() if (k, v) in advice]
    if tight:
        messages = [m for m in messages if m != advice[("gpu_mem", "watch")]]
        messages.append("Tight but working: GPU memory is almost full, and the model runs fine. "
                        "This is normal with Faster replies (MTP). Close other GPU apps (games, video).")
    if not gpu:
        messages.append("GPU status unavailable (nvidia-smi did not answer).")
    values = levels.values()
    for overall in ("bad", "watch", "unknown"):
        if overall in values:
            break
    else:
        overall = "good"
    return levels, overall, messages


# ---------- speed (tokens per second) ----------
_NUM = r"\d+(?:\.\d+)?"
# llama-server prints these two lines after every reply:
#   prompt eval time =  238.55 ms /  32 tokens (  7.45 ms per token,  134.15 tokens per second)
#          eval time = 3512.20 ms / 120 tokens ( 29.27 ms per token,   34.17 tokens per second)
_EVAL_RE = re.compile(
    rf"\b(prompt eval time|eval time)\s*=\s*({_NUM})\s*ms\s*/\s*(\d+)\s*(?:tokens|runs)\b"
    rf".*?({_NUM})\s*tokens per second", re.IGNORECASE)
# Some builds print one summary line instead: [ Prompt: 134.2 t/s | Generation: 34.2 t/s ]
_SUMMARY_RE = re.compile(
    rf"Prompt:\s*({_NUM})\s*t/s\s*\|\s*Generation:\s*({_NUM})\s*t/s", re.IGNORECASE)


def parse_speed_line(line: str) -> list:
    """Speeds found in one server log line: [{'kind': 'prompt'|'generation', 'tps', 'tokens', 'ms'}]."""
    try:
        m = _EVAL_RE.search(line)
        if m:
            kind = "prompt" if m.group(1).lower().startswith("prompt") else "generation"
            return [{"kind": kind, "ms": float(m.group(2)), "tokens": int(m.group(3)),
                     "tps": float(m.group(4))}]
        m = _SUMMARY_RE.search(line)
        if m:
            return [{"kind": "prompt", "ms": 0.0, "tokens": 0, "tps": float(m.group(1))},
                    {"kind": "generation", "ms": 0.0, "tokens": 0, "tps": float(m.group(2))}]
    except ValueError:
        pass
    return []


def _slot_decoded(slot: dict) -> int:
    nxt = slot.get("next_token")
    if isinstance(nxt, list):          # some versions wrap it in a list
        nxt = nxt[0] if nxt else None
    for source in (nxt, slot):
        if isinstance(source, dict) and isinstance(source.get("n_decoded"), (int, float)):
            return int(source["n_decoded"])
    return 0


def parse_slots(data):
    """(is_processing, tokens generated so far, context tokens in use or None) from a
    /slots answer, or None if unreadable."""
    if isinstance(data, dict):
        data = data.get("slots", data.get("data"))
    if not isinstance(data, list):
        return None
    processing, decoded, used = False, 0, None
    for slot in data:
        if isinstance(slot, dict) and slot.get("is_processing"):
            processing = True
            decoded += _slot_decoded(slot)
            if isinstance(slot.get("n_prompt_tokens"), int):
                used = (used or 0) + slot["n_prompt_tokens"]
    return processing, decoded, used


def read_slots(port: int, api_key: str = ""):
    """Ask the running server what it is doing right now. None if it will not say."""
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    request = urllib.request.Request(f"http://{HOST}:{port}/slots", headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=1.5) as r:
            return parse_slots(json.loads(r.read().decode("utf-8", errors="replace")))
    except (OSError, ValueError):
        return None


class SpeedTracker:
    """Collects speed from two places: live from /slots while a reply is being written,
    and exact numbers from the server log when a reply finishes."""
    WINDOW = 4          # samples (about 1 second apart) used for the live number

    def __init__(self):
        self.reset()

    def reset(self):
        self.last_gen = None        # tokens/s of the last finished reply
        self.last_prompt = None     # tokens/s reading the last prompt
        self.gen_tokens = 0
        self.gen_seconds = 0.0
        self.replies = 0
        self.live = None            # tokens/s right now, only while generating
        self.phase = "idle"         # idle | reading | generating
        self._samples = deque(maxlen=self.WINDOW)

    def feed_line(self, line: str) -> bool:
        """Read one server log line. True if the numbers changed."""
        changed = False
        for item in parse_speed_line(line):
            changed = True
            if item["kind"] == "prompt":
                self.last_prompt = item["tps"]
            elif item["tokens"] > 0:
                self.last_gen = item["tps"]
                self.replies += 1
                if item["ms"] > 0:
                    self.gen_tokens += item["tokens"]
                    self.gen_seconds += item["ms"] / 1000
            elif item["tps"] > 0:
                self.last_gen = item["tps"]
        return changed

    def feed_slots(self, processing: bool, decoded: int, now: float):
        if not processing:
            self._samples.clear()
            self.live, self.phase = None, "idle"
            return
        if self._samples and decoded < self._samples[-1][1]:
            self._samples.clear()           # a new reply started
        self._samples.append((now, decoded))
        if decoded <= 0:
            self.live, self.phase = None, "reading"
            return
        self.phase = "generating"
        (t0, n0), (t1, n1) = self._samples[0], self._samples[-1]
        if t1 > t0 and n1 > n0:
            self.live = (n1 - n0) / (t1 - t0)
        else:
            self.live = None

    @property
    def average(self):
        return self.gen_tokens / self.gen_seconds if self.gen_seconds > 0 else None

    def report_text(self) -> str:
        if self.last_gen is None:
            return "no replies yet"
        text = f"last reply {self.last_gen:.1f} tokens/s"
        if self.last_prompt is not None:
            text += f", prompt reading {self.last_prompt:.0f} tokens/s"
        if self.average is not None:
            text += f", session average {self.average:.1f} over {self.replies} replies"
        return text


def speed_level(tps) -> str:
    if tps is None:
        return "unknown"
    slow, ok = SPEED_LIMITS
    if tps < slow:
        return "bad"
    return "watch" if tps < ok else "good"


def speed_summary(tracker: SpeedTracker, running: bool) -> dict:
    """What the speed meter shows: title, bar fraction (0-1), colour level, detail text."""
    details = []
    if tracker.last_prompt is not None:
        details.append(f"Prompt reading: {tracker.last_prompt:.0f} tokens/s")
    if tracker.average is not None:
        details.append(f"Session average: {tracker.average:.1f} tokens/s")
    if tracker.replies:
        details.append(f"Replies: {tracker.replies}")
    detail = "   ".join(details)

    if not running:
        value, title = None, "Speed: - (server not running)"
    elif tracker.phase == "reading":
        value, title = None, "Speed: reading your prompt..."
    elif tracker.phase == "generating" and tracker.live is not None:
        value, title = tracker.live, f"Speed: {tracker.live:.1f} tokens/s (live)"
    elif tracker.last_gen is not None:
        value, title = tracker.last_gen, f"Speed: {tracker.last_gen:.1f} tokens/s (last reply)"
        if tracker.phase == "generating":
            title = f"Speed: writing... (last reply {tracker.last_gen:.1f} tokens/s)"
    elif tracker.phase == "generating":
        value, title = None, "Speed: writing the reply..."
    else:
        value, title = None, "Speed: waiting for the first reply"
    level = speed_level(value)
    if level == "bad":
        detail = (detail + "\n" if detail else "") + \
            "Slow. Try the Fast chat preset, or close other apps that use the GPU."
    fraction = 0.0 if value is None else min(1.0, value / SPEED_BAR_MAX)
    return {"title": title, "fraction": fraction, "level": level, "detail": detail}


# ---------- what the server is doing ----------
_RELEASE_RE = re.compile(r"stop processing: n_tokens = (\d+), truncated = (\d+)")
_READING_RE = re.compile(r"prompt processing, n_tokens =\s*(\d+)")
_DRAFT_RE = re.compile(rf"draft acceptance\s*=\s*({_NUM})")


class ServerState:
    """Busy or idle, context used and draft success, from the log and /slots."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.busy = False
        self.used = None            # context tokens in use
        self.truncated = False
        self.too_long = False       # the last request did not fit
        self.draft = None           # share of drafted tokens that were accepted (0-1)

    def feed_line(self, line: str) -> bool:
        """Read one server log line. True if something changed."""
        if "processing task, is_child" in line:
            self.busy, self.too_long, self.truncated = True, False, False
        elif m := _RELEASE_RE.search(line):
            self.busy, self.used = False, int(m.group(1))
            self.truncated = m.group(2) != "0"
        elif m := _READING_RE.search(line):
            self.used = int(m.group(1))
        elif m := _DRAFT_RE.search(line):
            self.draft = float(m.group(1))
        elif ("exceeds the available context size" in line
              or "larger than the max context size" in line):
            self.too_long = True
        else:
            return False
        return True

    def feed_slots(self, processing: bool, used):
        self.busy = processing
        if processing and used is not None:
            self.used = used


def context_summary(state: ServerState, context: int, running: bool) -> dict:
    """What the context meter shows: title, bar fraction (0-1), colour level, advice."""
    if not running or state.used is None:
        title = "Context used: -"
        if running:
            title = f"Context used: waiting for a message (limit {context:,})"
        level, fraction = "unknown", 0.0
        advice = ""
    else:
        percent = 100 * state.used / context
        watch, bad = CONTEXT_LIMITS
        level = "good" if percent < watch else "watch" if percent < bad else "bad"
        title = f"Context used: {state.used:,} / {context:,} ({percent:.0f}%)"
        fraction = min(1.0, percent / 100)
        advice = {"watch": "The context is filling up.",
                  "bad": "Context almost full. Start a new chat.", "good": ""}[level]
    if running and state.truncated:
        level, advice = "bad", "The last reply was cut off. Start a new chat."
    if running and state.too_long:
        level, advice = "bad", "The last request was too long. Start a new chat."
    return {"title": title, "fraction": fraction, "level": level, "advice": advice}


# ---------- downloads ----------
def download_status(settings: dict, gpu, stats_ready: bool = True) -> dict:
    """(level, text) for each downloads row that has a status."""
    server = settings.get("server_exe", "")
    model = settings.get("model_name", "")
    have_server = bool(server) and Path(server).is_file()
    have_model = bool(model) and (Path(settings.get("model_dir", "")) / model).is_file()
    if not stats_ready:
        driver = ("unknown", "Checking...")
    elif gpu:
        driver = ("good", "Found")
    else:
        driver = ("watch", "No GPU reading")
    return {"server": ("good", "Found") if have_server else ("bad", "Not chosen yet"),
            "model": ("good", "Found") if have_model else ("bad", "Not chosen yet"),
            "driver": driver}


# ---------- this PC ----------
def _cpu_name() -> str:
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                return " ".join(winreg.QueryValueEx(key, "ProcessorNameString")[0].split())
        except OSError:
            pass
    try:
        for line in Path("/proc/cpuinfo").read_text(errors="replace").splitlines():
            if line.lower().startswith("model name"):
                return " ".join(line.split(":", 1)[1].split())
    except OSError:
        pass
    return platform.processor() or "Unknown CPU"


def _nvidia_gpus() -> list:
    """Every NVIDIA GPU nvidia-smi lists: [{'name', 'vram_mb', 'driver', 'vendor'}]."""
    exe = shutil.which("nvidia-smi") or r"C:\Windows\System32\nvidia-smi.exe"
    try:
        out = subprocess.run(
            [exe, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=8, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return []
    found = []
    if out.returncode == 0:
        for line in out.stdout.strip().splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) == 3:
                found.append({"name": parts[0], "vram_mb": _number(parts[1]),
                              "driver": parts[2], "vendor": "NVIDIA"})
    return found


def _other_gpus(skip_names) -> list:
    """GPU names Windows knows about that nvidia-smi did not list (AMD, Intel...)."""
    if sys.platform != "win32":
        return []
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name }"],
            capture_output=True, text=True, timeout=12, creationflags=NO_WINDOW,
            stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return []
    names = [n.strip() for n in out.stdout.splitlines() if n.strip()]
    return [{"name": n, "vram_mb": None, "driver": "",
             "vendor": "other"} for n in names if n not in skip_names]


def detect_pc(model_dir: str = "") -> dict:
    """Read what this PC has. Takes a second or two, so call it from a background thread."""
    gpus = _nvidia_gpus()
    gpus += _other_gpus({g["name"] for g in gpus})
    folder = model_dir if model_dir and Path(model_dir).is_dir() else str(Path.home())
    try:
        free = shutil.disk_usage(folder).free / 1e9
    except OSError:
        free = None
    return {"cpu": _cpu_name(), "cores": psutil.cpu_count(logical=False),
            "threads": psutil.cpu_count(logical=True), "os": platform.platform(),
            "ram_gb": psutil.virtual_memory().total / 1024**3, "gpus": gpus,
            "disk_free_gb": free}


# One tested laptop (8 GB GPU, 32 GB RAM) decided these limits. They are estimates.
PC_LIMITS = {"vram_ok_mb": 7900, "vram_min_mb": 6100, "ram_ok_gb": 24, "ram_min_gb": 12,
             "disk_ok_gb": 10, "driver_min": 525}
_RANK = {"good": 0, "unknown": 1, "watch": 2, "bad": 3}


def assess_pc(info: dict) -> dict:
    """Judge a detect_pc() result for the 27B model: {'level', 'title', 'items': [(level, text)]}."""
    lim, items = PC_LIMITS, []
    nvidia = [g for g in info["gpus"] if g["vendor"] == "NVIDIA" and g["vram_mb"]]
    best = max(nvidia, key=lambda g: g["vram_mb"]) if nvidia else None
    if best:
        vram = best["vram_mb"]
        text = f"GPU: {best['name']}, {vram / 1024:.1f} GB memory"
        if vram >= lim["vram_ok_mb"]:
            items.append(("good", text))
        elif vram >= lim["vram_min_mb"]:
            items.append(("watch", text + ". Tight: the model file alone is about 6 GB. "
                          "Expect a smaller context or out-of-memory errors."))
        else:
            items.append(("bad", text + ". Too small: the model file is about 6 GB."))
        driver = best["driver"]
        major = int(driver.split(".")[0]) if driver.split(".")[0].isdigit() else None
        if major is not None and major < lim["driver_min"]:
            items.append(("watch", f"NVIDIA driver {driver} is old. Update it, or use a CUDA 12 "
                          "llama-server build."))
        elif driver:
            items.append(("good", f"NVIDIA driver {driver}"))
    elif info["gpus"]:
        names = ", ".join(g["name"] for g in info["gpus"])
        items.append(("bad", f"GPU: {names}. Only NVIDIA GPUs are supported for now. "
                      "AMD and Intel GPUs are not tested."))
    else:
        items.append(("bad", "No GPU found. An NVIDIA GPU is needed."))
    ram = info["ram_gb"]
    ram_text = f"RAM: {ram:.1f} GB"
    items.append(("good" if ram >= lim["ram_ok_gb"] else "watch" if ram >= lim["ram_min_gb"]
                  else "bad", ram_text + ("" if ram >= lim["ram_ok_gb"] else
                  ". The 32K and 64K RAM presets need plenty of RAM.")))
    cpu = f"CPU: {info['cpu']}"
    if info.get("cores"):
        cpu += f" ({info['cores']} cores, {info['threads']} threads)"
    items.append(("unknown", cpu))
    items.append(("unknown", f"System: {info['os']}"))
    free = info.get("disk_free_gb")
    if free is not None:
        items.append(("good" if free >= lim["disk_ok_gb"] else "watch",
                      f"Free disk space: {free:.0f} GB"
                      + ("" if free >= lim["disk_ok_gb"] else ". The model and server need about 8 GB.")))
    worst = max((lv for lv, _t in items), key=lambda lv: _RANK[lv])
    worst = "good" if worst == "unknown" else worst
    title = {"good": "This PC should run the model well", "watch": "This PC may be slow",
             "bad": "This PC is not supported"}[worst]
    return {"level": worst, "title": title, "items": items}


def pc_report_text(info: dict) -> str:
    gpus = "; ".join(f"{g['name']} ({g['vram_mb'] / 1024:.1f} GB, driver {g['driver']})"
                     if g["vram_mb"] else g["name"] for g in info["gpus"]) or "none found"
    free = info.get("disk_free_gb")
    return (f"PC: {info['cpu']}; {info['ram_gb']:.1f} GB RAM; GPU {gpus}; "
            f"free disk {free:.0f} GB" if free is not None else
            f"PC: {info['cpu']}; {info['ram_gb']:.1f} GB RAM; GPU {gpus}")


# ---------- speed test ----------
_BENCH_PARAGRAPH = (
    "The lighthouse keeper climbed the spiral stairs every evening, counting the steps "
    "as her father had taught her. At the top, the great lamp waited, its brass fittings "
    "polished and its glass clear. Far below, the sea folded itself against the black rocks, "
    "and a single fishing boat turned toward the harbour lights. ")
BENCH_PROMPT = (_BENCH_PARAGRAPH * 8 + "\n\nContinue this story in the same style, "
                "with at least ten more sentences.")
BENCH_TOKENS = 128
BENCH_RUNS = 3


def _median(values):
    ordered = sorted(values)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


def speed_test(port: int, api_key: str, runs: int = BENCH_RUNS, timeout: float = 600,
               progress=None) -> dict:
    """Run the same prompt several times and read the server's own timings.
    Returns {'runs': [...], 'prompt_tps', 'gen_tps', 'error'}; error is "" on success."""
    result = {"runs": [], "prompt_tps": None, "gen_tps": None, "error": ""}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for number in range(1, runs + 1):
        if progress:
            progress(number, runs)
        body = {"model": MODEL_ALIAS, "max_tokens": BENCH_TOKENS, "temperature": 0,
                "cache_prompt": False, "stream": False,
                "messages": [{"role": "user", "content": BENCH_PROMPT}]}
        request = urllib.request.Request(
            f"http://{HOST}:{port}/v1/chat/completions", data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {api_key}"}, method="POST")
        began = time.monotonic()
        try:
            with opener.open(request, timeout=timeout) as r:
                data = json.loads(r.read().decode("utf-8", errors="replace"))
        except Exception as e:
            result["error"] = _why(e)
            return result
        seconds = time.monotonic() - began
        timings = data.get("timings") or {}
        usage = data.get("usage") or {}
        gen_n = timings.get("predicted_n") or usage.get("completion_tokens") or 0
        prompt_n = timings.get("prompt_n") or usage.get("prompt_tokens") or 0
        gen_tps = timings.get("predicted_per_second")
        prompt_tps = timings.get("prompt_per_second")
        if not gen_tps and gen_n:
            gen_tps = gen_n / seconds          # rough: includes prompt time
        if not gen_tps:
            result["error"] = "The server did not report any speed numbers."
            return result
        result["runs"].append({"prompt_tps": prompt_tps, "gen_tps": gen_tps,
                               "prompt_n": prompt_n, "gen_n": gen_n, "seconds": seconds})
    gens = [r["gen_tps"] for r in result["runs"]]
    prompts = [r["prompt_tps"] for r in result["runs"] if r["prompt_tps"]]
    result["gen_tps"] = _median(gens)
    result["prompt_tps"] = _median(prompts) if prompts else None
    return result


def speed_test_text(result: dict, context: int = 0, preset: str = "", model: str = "") -> str:
    """Plain text for the screen, the report and GitHub issues."""
    if result["error"]:
        return "Speed test failed: " + result["error"]
    runs = result["runs"]
    gens = [r["gen_tps"] for r in runs]
    lines = [f"Speed test ({len(runs)} runs, same prompt of about {runs[0]['prompt_n']} tokens, "
             f"{runs[0]['gen_n']} tokens written each)",
             f"Reply speed: {result['gen_tps']:.1f} tokens/s (median; "
             f"{min(gens):.1f} to {max(gens):.1f})"]
    if result["prompt_tps"]:
        lines.append(f"Prompt reading: {result['prompt_tps']:.0f} tokens/s")
    extra = ", ".join(x for x in (model, preset, f"context {context:,}" if context else "") if x)
    if extra:
        lines.append("Settings: " + extra)
    return "\n".join(lines)


# ---------- load steps (what the server is doing while it starts) ----------
LOAD_STEPS = ["Starting the server", "Reading the model file", "Preparing memory for the chat",
              "Almost ready"]


def load_step(line: str, current: int) -> int:
    """Step number (0-3) after one more server log line. It only ever goes up."""
    low = line.lower()
    if "listening on" in low or "model loaded" in low:
        return max(current, 3)
    if "initializing, n_slots" in low or "n_ctx_slot" in low:
        return max(current, 2)
    if "load_model: loading model" in low or "loading model" in low:
        return max(current, 1)
    return current


# ---------- Windows notifications ----------
TOAST_APP_ID = "TernDeck"


def toast_script(title: str, body: str) -> str:
    """PowerShell that shows one Windows notification. Text is XML-escaped (no raw quotes)."""
    xml = ('<toast><visual><binding template="ToastGeneric"><text>%s</text><text>%s</text>'
           '</binding></visual></toast>' % (html.escape(title[:80]), html.escape(body[:200])))
    return (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, "
        "ContentType = WindowsRuntime] | Out-Null\n"
        "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, "
        "ContentType = WindowsRuntime] | Out-Null\n"
        "$xml = New-Object Windows.Data.Xml.Dom.XmlDocument\n"
        f"$xml.LoadXml('{xml}')\n"
        "$toast = New-Object Windows.UI.Notifications.ToastNotification $xml\n"
        f"[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{TOAST_APP_ID}')"
        ".Show($toast)\n")


def _register_toast_app() -> None:
    """Windows only shows a notification's name for registered apps; this needs no admin."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                          rf"Software\Classes\AppUserModelId\{TOAST_APP_ID}") as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_NAME)


def desktop_notify(title: str, body: str) -> str:
    """Show a Windows notification. Returns "" on success, or a short reason."""
    if sys.platform != "win32":
        return "Windows notifications only work on Windows."
    try:
        _register_toast_app()
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", "-"],
            input=toast_script(title, body), capture_output=True, text=True, timeout=20,
            creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as e:
        return f"Could not show a notification ({type(e).__name__})."
    if out.returncode != 0:
        return "Windows refused the notification: " + (out.stderr.strip()[:200] or "no details")
    return ""
