# TernDeck 7.0 - Handoff

Read this file fully before touching anything. Then read `CURSOR_PROMPT.md`.

## What TernDeck is
A Windows desktop app (Python + pywebview, HTML/JS UI) that starts and controls a local `llama-server`
(PrismML fork) running Ternary Bonsai 2.5 27B. Owner: Thari. His PC: Windows 11, HP Victus 16,
RTX 4070 Laptop 8 GB VRAM, 32 GB RAM, i7-13620H. Reply language rules: the owner wants plain English,
short and simple instructions.

## Layout
- `app/core.py` settings, presets, memory/VRAM maths, `build_command`, `assess`
- `app/controller.py` the logic behind the UI (server start/stop, snapshot, chat store and tool wrappers)
- `app/app.py` the pywebview `Api` class (methods the JS calls)
- `app/chatstore.py` saved chats + `memory.md` (plain files in the memory folder)
- `app/tools.py` agent tools: web search, page reading, GitHub, project files, downloads, approvals
- `app/ui/index.html`, `app/ui/app.js`, `app/ui/chat.js` (TernDeck chat, `TChat`), `app/ui/style.css`
- `app/build.bat` builds `TernDeck.exe` with PyInstaller `--onefile` (CRLF file, keep CRLF)
- `README.md`, `CHANGELOG.md`, `THIRD_PARTY_NOTICES.txt`, `docs/TESTING.md`, `docs/TROUBLESHOOTING.md`
- `tests_reference/` Linux tests from the previous developer. A guide only, they do not run on Windows as they are.

## State right now
TernDeck 7.0 is built and committed locally. It is NOT on GitHub yet. Do not push.
Passed on Linux (fake server): settings, chat store, memory and summary, tools backend, three window suites.
Passed on the owner's Windows laptop: context slider, GPU/RAM message, TernDeck chat, memory folder, keyless
search ("Test search" works).
Not yet tested on Windows: tool call in chat, write approval, Research mode, downloads, GitHub tools.

## Safety rules that MUST stay true (the Python side enforces them)
1. Writing a file and downloading a file always need the user's approval.
2. Private/local IP addresses are blocked for web tools, including after redirects.
3. All web/tool output is labelled untrusted and is never treated as instructions.
4. API keys are saved only in settings and never appear in logs, snapshots or reports.
5. Downloaded files are never run. File tools work only inside the chosen project folder.
6. No `run_command` tool. Do not add one.
7. MTP (faster replies) and Image input cannot be on together (existing rule, keep it).
8. Everything new is off or marked beta/experimental by default. Classic chat stays as a fallback.

## Context facts (llama-server)
- The cache costs about 64 KiB per token at f16. q8 about 8.5/16 of that, q4 about 4.5/16 (`core.kv_mib`).
- Placement rule: free = VRAM - 900 - model - (450 if MTP) - KV. Free >= 0 means GPU, else RAM.
- Maximum context in the app is 64K (65536). Do not raise it.
- Server flags in use: `--mmproj`, `--no-mmproj-offload`, `--cache-type-k/v`, `--no-kv-offload`.
  `--context-shift` exists in the server: when the context is full it drops the oldest half instead of stopping.
- Without context-shift, a full context stops the reply. Other apps that call the API directly then fail.

## Work to do (7.0 additions)
See `CURSOR_PROMPT.md` for the exact task list and the acceptance criteria.

## Handoff log (append here, newest last)
- 2026-12-05 (Claude): 7.0 built, tests pass on Linux, partial Windows tests pass. Next: items in CURSOR_PROMPT.md.
