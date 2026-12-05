# CURSOR PROMPT - TernDeck 7.0 finish (Gauntlet Loop)

You are the developer. Work alone until the goal is met 100%. Do not ask the owner questions while looping.
First read `HANDOFF.md`, then the code in `app/`. Then run the loop below.

## GOAL
Finish TernDeck 7.0 by adding the items below, all tested and working, with no regression.
Version stays "7.0" (`APP_VERSION` in `app/core.py`). Do NOT push to GitHub, do NOT publish a release,
do NOT run `git push`. Local commits are fine.

## TASKS

### T1. Tools become automatic
- Remove the "Use tools" switch from the TernDeck chat bar.
- Tools are always available to the model but used only when the user's message needs them
  (web search, read a page, GitHub, project files, downloads, Research).
- Add a short instruction to the system prompt that says when to use tools and when not to.
- Write and download approvals stay exactly as now. The web search service settings stay on the Agents page.
- Keep Research mode (own button/dialog).

### T2. Pictures: paperclip + drag and drop
- A paperclip button beside the message box. Also drag and drop a picture onto the chat area.
- Small previews before sending, each with a remove (X) button. Accept png, jpg, jpeg, webp, gif. Limit size (use 8 MB each, max 4 pictures).
- Works only when Image input is on; otherwise show a clear short message saying how to turn it on.
- Existing picture sending keeps working.

### T3. Projects (left side)
- Left panel in TernDeck chat: a list of projects plus a "General" group for chats with no project.
- "New project": the user picks a real folder. The project appears in the list. Its chats are saved inside that folder (suggest `<folder>/.terndeck/chats/`). Project list itself is stored in settings.
- Inside a project the user can start a new chat or open old chats.
- If the folder no longer exists, the project disappears from the list automatically (check when the list is loaded and on focus). Do not delete anything on disk.
- Agent file tools work only inside the open project's folder (replace the global "agent folder" for TernDeck chat; keep it as the fallback for General).
- Remove project from the list = button with a confirm; it never deletes the folder.
- Old chats from before this change must still appear under General.

### T4. Context full message
- In TernDeck chat, if the context is full or a request fails because the context is full, show a clear message: "Context is full. Start a new chat." with a button that starts a new chat carrying the summary (use the existing summary/memory logic).
- The 90% automatic summary stays as it is.

### T5. "Keep going when full" (experimental)
- New switch on the Model page, off by default, marked experimental. When on, the server starts with `--context-shift`.
- Add a short plain note: the model may forget the oldest messages; it helps other apps that call the API directly.
- Add to `core.build_command` with tests for the exact flags, on and off.
- Check that the PrismML `llama-server` actually accepts the flag (run `llama-server --help` if the exe is present, or read `docs`). If the flag is not accepted by this server version, keep the switch hidden and report it.

### T6. Light bulb: thinking level
- A light bulb button near the message box with Off, Low, Medium, High.
- Find out how this server/model controls thinking (look at how the chat page and server accept it, for example `chat_template_kwargs`, `reasoning_effort` or `enable_thinking`). Use what actually works. If the model cannot do levels, offer Off/On only and say so in the report.
- The choice is saved in settings. The folding "Thinking" section stays.

### T7. Limits
- Context maximum stays 64K. Add a test that proves the slider and `load_settings` clamp to 65536.

### T8. Docs
- Update `README.md` (TernDeck chat section), `CHANGELOG.md` (7.0 entry), `docs/TESTING.md` (new tests, honest "not tested" list), `docs/TROUBLESHOOTING.md` if needed.

## THE LOOP (Gauntlet Loop)
Repeat until every acceptance check passes, maximum 15 rounds:
1. **Plan** the smallest next step. Write it in `REPORT.md` under "Rounds".
2. **Implement.**
3. **Test:** run the full test suite, run the app (`python app/app.py`) and exercise the UI. On Windows, use the real window (pywebview/Edge WebView2). Take screenshots into `report_shots/`.
4. **Audit yourself like an enemy:** try to break it (empty input, huge input, deleted folder, no model running, server stopped mid-reply, double click, tiny window). Honest PASS or FAIL only. Never claim success without evidence (command output, test output, screenshot).
5. **Fix** every failure, then go back to step 3.
Stop early and write the report if you are blocked for 3 rounds on the same problem.

## TESTS YOU MUST HAVE
- Move the useful ideas from `tests_reference/` into a `tests/` folder that runs on Windows (`python -m pytest tests` or plain python). They need a fake llama-server (`fake_llama.py` is a start). Keep tests fast and not dependent on a real model.
- Add tests for T1 to T7. Every old behaviour in `HANDOFF.md` safety rules must keep a test (approval required, private IP blocked, key not in logs/snapshot, file tools stay inside the project folder, no run_command).
- Run `app/build.bat` at the end and confirm `TernDeck.exe` builds. Start the built exe, check the title says "TernDeck 7.0", close it.

## ACCEPTANCE CHECKS (all must PASS)
1. All tests pass (list the counts).
2. No "Use tools" switch. A message that needs no tool is answered without tools; a message asking to search triggers the search tool (test with the fake server).
3. Write and download still stop and wait for approval. A refused approval writes nothing.
4. Paperclip and drag and drop add a picture preview; remove works; blocked with a clear message when Image input is off.
5. A project can be added, chats are saved inside its folder, deleting the folder makes it vanish from the list, old chats show under General, the folder on disk is never deleted by the app.
6. Context-full message and "new chat with summary" button work (fake server returns a context-full error).
7. `--context-shift` flag appears only when the switch is on (or is reported as unsupported).
8. Thinking level control sends what the server accepts (or the Off/On fallback is explained).
9. Context never goes above 65536.
10. `build.bat` builds the exe; the exe starts and shows "TernDeck 7.0".
11. No new warnings or errors in the app log or the browser console during a normal run.

## RULES
- Keep it simple. No new heavy libraries. Do not copy code from other projects.
- Keep Windows paths safe: use `pathlib`, never build paths with string joins; reject `..` escapes.
- Do not weaken any safety rule. Do not store keys outside settings. Do not log keys.
- Keep `app/build.bat` in CRLF.
- Do not touch files outside this repository.
- File names you deliver use only letters, digits, spaces and `. _ -`.

## FINAL OUTPUT (at the end, escape the loop and do this)
1. Write `REPORT.md` with these sections:
   - **Result:** PASS or FAIL for each acceptance check 1 to 11, with evidence.
   - **Problems found:** each problem, in which round it appeared, and what caused it.
   - **How each was fixed:** the change that fixed it.
   - **Still open / not tested:** anything not verified, and anything that needs the owner (real model, real GPU, real search keys).
   - **Test counts:** before and after.
   - **Files changed.**
2. Append a line to the "Handoff log" in `HANDOFF.md`.
3. Make a zip named `TernDeck-7.0-source.zip` of the repository without `.git`, `dist`, `build`, `__pycache__`, `venv*` and `report_shots` bigger than 20 MB. Put it in the repository root.
4. Print the path of the zip and a 5-line summary. Stop.
