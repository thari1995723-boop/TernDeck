# Changelog

## 7.1 (Tern Harness, 256K, MCP, smart context)
- Renamed **TernDeck chat** to **Tern Harness** (beta). Classic **Chat** is unchanged.
- **Context slider** up to **256K** (262144): new steps 96K, 128K, 192K, 256K. Automatic GPU/RAM placement unchanged. Steps that need more RAM than the PC has (chat memory + model + 4 GB for Windows) are blocked with a plain message. Above 64K the cache lives in RAM on 8 GB GPUs (about 9 to 10 tokens/s at 64K in RAM vs about 36 on the GPU); q8 suggested for 64K–128K, q4 for 192K–256K.
- **MCP server** (`TernDeckMCP.exe` / `python app.py --mcp`): stdio JSON-RPC for Claude Desktop, Cursor and Codex. Tools: `local_model_status`, `ask_local_model`, `run_task` (headless Tern Harness). Writes need a new off-by-default setting plus `allow_writes` and a project folder; downloads always denied. Answers are labelled untrusted.
- **Smart context for other apps** (Model page, experimental, off by default): optional proxy on a second port (default 8081) that summarises old messages when the prompt nears the summary threshold. Point the other app at that port instead of 8080.
- Safety (found in audit): through MCP the calling app can only use folders you added as projects (or the Agents folder). The file tools never touch `.git`, `.vscode`, `.cursor`, `.github`, `.env` or key files.
- Window tests (Playwright) for Tern Harness labels, slider, MCP card and proxy switch.
- `build.bat` builds both `TernDeck.exe` (windowed) and `TernDeckMCP.exe` (console), including the `finish_exe.py` fallback.

## 7.0 (TernDeck chat, memory, tools)
- **Context slider** (8K to 64K, hard max 65536), **compression** (f16, q8, q4) and **automatic GPU or RAM placement** with a plain-words message. Old presets stay as quick presets; saved settings are converted.
- **Tight but working** note: with MTP or Image input on, full GPU memory is shown as a watch (amber) when the model runs fine.
- **TernDeck chat (beta)**: own chat tab with streaming, Stop, chat list, saved chats, pictures (paperclip + drag and drop), **thinking on/off**, **projects**, **memory folder** and **automatic summary** at 90% of the context. Context-full shows a clear message and "new chat with summary".
- **Agent tools** always available in TernDeck chat (used when the message needs them): web search (keyless experimental, Tavily, Serper, Brave, Exa, Jina, SearXNG), page reading, GitHub search and repository tools, project-folder file tools and optional downloads. Writes and downloads ask first. Private network addresses are blocked. Web results are marked untrusted.
- **Projects**: chats saved under `<folder>\.terndeck\chats\`; General keeps old chats; removing a project never deletes the folder.
- **Keep going when full** (experimental): optional `--context-shift` on the Model page.
- **Research mode**: searches, reads, and saves a Markdown report with sources.
- New files: `chatstore.py`, `tools.py`, `ui/chat.js`, Windows `tests/`. `build.bat` adds the optional `ddgs` library when it can be installed.

## 6.1 (Image input)
- New **Image input** switch (Model page, off by default). The model can look at pictures in the chat.
  It needs the optional vision file `Ternary-Bonsai-2.5-27B-mmproj-Q8_0.gguf` (0.63 GB) in the model folder.
  The vision part runs on the CPU, so the GPU keeps its free memory; images are read a little slower.
- Image input and Faster replies (MTP) cannot be on together (too much GPU memory for 8 GB). Turning one on turns the other off.
- The switch turns itself off if the vision file is removed, and Start stops with a clear message if the llama-server is too old for images.
- Downloads page lists the vision file.

## 6.0 (first public version, named TernDeck)
- New name and logo (earlier versions were called Local Model Panel; your settings and saved chats are copied on the first run).
- Loading animation and loading steps while the model starts. Animations can be turned off.
- Pop-ups inside the app, and optional Windows notifications (experimental).
- Health page checks your PC and says Good, May be slow or Not supported.
- Speed test button (3 runs, reply and prompt speed, copyable result).
- Claude Code: the compact setting was wrong in v5 (it made Claude Code compact too early); fixed.
  New button writes `.claude\settings.local.json` for a folder, and a warning shows when Claude Code's
  own settings send it to another address.
- Copy buttons have a Windows backup, so they work even when the window is not focused.
- Report button hides the API key and the Windows user folder.
- Demo mode (`TERNDECK_DEMO=1`) for screenshots.

## 5.0 (as Local Model Panel)
- One window with Chat, Model, Agents, Health, Logs and Downloads.
- Test connection, context used bar, keep awake, close with the app, MTP switch (off by default).
