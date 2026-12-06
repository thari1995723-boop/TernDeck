<p align="center"><img src="docs/logo.png" width="110" alt="TernDeck logo"></p>

# TernDeck

A Windows app that runs a **local AI model** on your own PC and keeps everything in one window:
chat, model settings, a connection for coding agents, PC health, speed test and logs.

It was made for **Ternary Bonsai 2.5 27B** on a laptop with an **8 GB NVIDIA GPU**, using
the PrismML build of `llama-server` (llama.cpp). Nothing leaves your PC: the model listens on
`127.0.0.1` only.

> **Status: early release, tested on one laptop** (HP Victus 16, RTX 4070 Laptop 8 GB, 32 GB RAM,
> Windows 11). See [what was tested and what was not](docs/TESTING.md). AMD and Intel GPUs are not tested.

![Loading the model](docs/screenshots/loading.png)

## What it does

- **Chat inside the app.** "Chat" is the same page you get at `http://127.0.0.1:8080`. **Tern Harness (beta)** is our own chat, see below.
- **One-click Start / Stop**, with loading steps while the model starts.
- **Context slider** (8K to 256K) and **chat memory compression** (off, light q8, strong q4). TernDeck decides **automatically** whether the chat memory goes on the GPU (fast) or in RAM (slower) and tells you why. Steps that need more RAM than your PC has are blocked. Quick presets are still there under Advanced.
- **MCP** so Claude Desktop, Cursor and Codex can ask the local model (Agents page). **Smart context proxy** (experimental) for other apps that fill the context.
- **Context used bar.** Warns you before the model's memory of the chat is full.
- **Agents page.** Addresses and API key for OpenAI-style and Claude-style tools, a
  **Test connection** button (one question and one tool call), and a **Claude Code** setup.
- **Health page.** Checks your PC (GPU, memory, driver, RAM, disk) and shows live GPU memory,
  temperature and RAM. Has a **Speed test** button that prints a result you can copy.
- **Keep laptop awake** while the model is writing a reply.
- **Closes with the app.** The server ends when the app ends, even after a crash (Windows).
- **Pop-ups** when the model is ready, when something fails, when the context fills up, and
  when a test finishes. Optional Windows notifications (experimental).
- **Report button.** Copies a clean system and log report for a bug report. Your API key
  and Windows user name are hidden.
- **Faster replies (MTP)** switch, off by default. It needs the optional `-mtp` model file (6.23 GB).
  On the test laptop it gave **62 tokens/s instead of 36** in the Speed test, but it uses almost all of the
  8 GB GPU memory (7.8 GB). A long story and a Claude Code test worked on this laptop at 32K (about 1.5 times faster
  in the long story), but only one PC was tested.

- **Image input** switch, off by default. It needs the optional vision file
  `Ternary-Bonsai-2.5-27B-mmproj-Q8_0.gguf` (0.63 GB) in the model folder. The vision part runs on the CPU.
  It cannot be used together with MTP. Tested by hand on one PC (see `docs/TESTING.md`).

## Tern Harness (beta)

A second chat tab, built into the app. It talks to the local model directly and keeps your chats as plain files:

- Streaming replies, **Stop**, a folding "Thinking" section, a **thinking on/off** switch (the light bulb), code blocks with a copy button, and pictures (paperclip or drag and drop; needs Image input on).
- **Projects** on the left: pick a real folder as a project; its chats are saved in `<folder>\.terndeck\chats\`. **General** keeps older chats and chats with no project (in the memory folder). Removing a project from the list never deletes the folder. If the folder is gone, the project disappears from the list.
- **Memory folder** you choose (default: `%APPDATA%\TernDeck\memory`). It holds General chats (`chats\*.json`), a `memory.md` notes file you can edit, and research reports.
- **Automatic summary.** After a reply, when the context passes 90%, the model writes a short summary. It is saved to `memory.md`, and the chat goes on with the summary plus your last messages. If the context is full, TernDeck shows a clear message and a button to start a **new chat with summary**.
- **Tools** are always available; the model should use them only when your message needs them (web search, pages, GitHub, project files, downloads). Writing a file and downloading a file **always ask you first**. Downloaded files are never run. Web text is marked as untrusted. File tools use the open project's folder (or the Agents fallback folder for General).
- **Research mode:** you give a topic, the model plans searches, reads pages and GitHub repositories, and writes a report with sources into the memory folder. It uses at most 10 searches and 15 pages. Check important facts yourself.
- **Keep going when full** (Model page, experimental, off by default): starts the server with `--context-shift` so a full context drops the oldest half instead of stopping. The model may forget the oldest messages.
- **Web search services** (Agents page): keyless (experimental, uses the optional [`ddgs`](https://pypi.org/project/ddgs/) library; it can be blocked), Tavily, Serper, Brave, Exa, Jina, or your own SearXNG. Free tiers change, so check each service's site.

### Context up to 256K
The model listing supports 256K tokens. On an 8 GB GPU, contexts above 64K put the chat memory in **RAM**, so replies are slower (about **9 to 10 tokens/s** at 64K in RAM on the test laptop, versus about **36** on the GPU). Suggest **q8** for 64K–128K and **q4** for 192K–256K. TernDeck blocks a slider step if chat memory + model + about 4 GB for Windows needs more RAM than the PC has.

### MCP (other apps → local model)
Agents page → **Connect other apps (MCP)**. Use **TernDeckMCP.exe** (built next to TernDeck.exe) or `python app.py --mcp`. Copy the snippet for Claude Desktop, Cursor or Codex. The main app must be running with the model Ready. Treat answers as untrusted help. Writes need the off-by-default switch plus `allow_writes` and a project folder; downloads are always denied through MCP.

**Folders:** other apps can only use a `project_folder` that YOU added as a Tern Harness project (or set as the Agents folder), or a folder inside one. Folders like `.git`, `.vscode`, `.cursor`, `.github`, `.env` files and key files are never read or written by the tools. Writes also need the "Allow other apps to write files" switch. Downloads are always off through MCP.

### Smart context proxy (experimental)
Model page switch, off by default. When on, TernDeck listens on a second port (default **8081**) and summarises old messages when the prompt nears 90% of the context. Point the other app at that port instead of 8080.

The classic chat stays as it was. See [docs/TESTING.md](docs/TESTING.md) for what is tested.

## Screenshots

These use **demo data** (a "DEMO DATA" label is shown in the app). Real numbers are in
[docs/TESTING.md](docs/TESTING.md).

| Model | Agents |
|---|---|
| ![Model page](docs/screenshots/demo-model.png) | ![Agents page](docs/screenshots/demo-agents.png) |
| **Health** | **Logs** |
| ![Health page](docs/screenshots/demo-health.png) | ![Logs page](docs/screenshots/demo-logs.png) |

## Requirements

- Windows 11 (64-bit; Windows 10 should work but is not tested) with the Microsoft Edge **WebView2 Runtime** (included in Windows 11).
- An **NVIDIA GPU** with about 8 GB of memory, and a current NVIDIA driver.
- 16 GB RAM or more (32 GB recommended; more helps for 128K–256K context).
- About 8 GB of free disk space for the model and server.

The Health page checks these for you and says **Good**, **May be slow** or **Not supported**.
The limits are estimates from one laptop.

## Quick start

1. Download **TernDeck.exe** from the [Releases](../../releases) page and put it in its own folder.
   Windows SmartScreen may warn about an unknown app, because the file is not code-signed.
   You can check the file against `SHA256SUMS.txt` in the release.
2. Open the **Downloads** page in the app. Get:
   - the **llama-server** zip from PrismML (CUDA build for Windows x64, plus the CUDA DLLs zip),
     unzipped into one folder;
   - the **model file** `Ternary-Bonsai-2.5-27B-PTQ1_0.gguf` (5.93 GB) into a models folder.
3. Open **Model**, press **Browse** for `llama-server.exe` and for the model folder.
4. Pick a preset and press **Start**. When the top says **Ready**, open **Chat**.
5. The first time, the chat asks for an API key. Press **Copy API key** above the chat, paste
   it into the chat's key box and save. This is needed once.

### Presets (measured on the test laptop)

| Preset | Where the chat memory lives | Reply speed |
|---|---|---|
| Fast chat - 16K (GPU) | GPU | about 33 tokens/s |
| Agent - 32K (RAM) | RAM | about 9 tokens/s, slower on long chats |
| **Agent - 32K compressed q8 (GPU)** | GPU, compressed | **about 32 to 36 tokens/s** |
| Same, with MTP on | GPU, compressed | about 62 tokens/s in the Speed test (GPU memory 7.8 of 8 GB) |
| Agent - 32K compressed q4 (GPU) | GPU, more compressed | experimental, not tested |
| Large project - 64K (RAM) | RAM | not tested |

Speed depends on your PC. Use the **Speed test** button to measure yours.

## Using Claude Code with the model

Claude Code is not made for non-Claude models and Anthropic does not support this setup. It works
for small tasks (tested: creating and reading a file).

1. Install Claude Code.
2. In TernDeck open **Agents**, keep **Simple mode** on (best up to 32K) and press
   **Write settings for a folder**. Pick your project folder.
3. Open PowerShell in that folder, run `claude`, and answer the folder-trust question.

If another tool has changed Claude Code's own settings file, the Health and Agents pages
warn you. The folder settings file wins over it. More help: [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

## Privacy and safety

- The server listens on `127.0.0.1` only, and needs the API key. The key is stored as plain text in
  `%APPDATA%\TernDeck\settings.json`. Do not share that file.
- The app does not send data anywhere. It only talks to the local server. Links open in your browser
  only when you press them.
- The file `.claude\settings.local.json` that the app can write contains your API key too.
  Claude Code keeps it out of git automatically, but do not share it.

## Build from source

You need Python 3.11 or newer.

```
cd app
build.bat
```

The programs appear in `app\dist\TernDeck.exe` and `app\dist\TernDeckMCP.exe`. To run without building:

```
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe app.py
.venv\Scripts\python.exe app.py --mcp
```

Set `TERNDECK_DEMO=1` to fill the app with sample data (used for the screenshots above).

## Known limits

- Tested only on Windows 11 with one NVIDIA laptop. Please report your results (see below).
- MTP was tested on one PC only (Speed test, long story, Claude Code at 32K). It leaves almost no free GPU memory. The q4 preset is not tested. Windows notifications worked on the test laptop but are still marked experimental.
- The Windows `.exe` is not code-signed.
- The app does not download files for you; it gives you the links.

## Help the project: report your results

Run the **Speed test** and press **Report for GitHub** on the Logs page, then paste the
report into a new issue. The report shows your PC parts, the settings and the log, but not your
API key or user name. Read it before posting.

## Credits and licences

- TernDeck is under the [MIT licence](LICENSE).
- Ideas from [Strata](https://github.com/Niko1221/Strata) (MIT). See [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt).
- Uses [pywebview](https://pywebview.flowrl.com/), [psutil](https://github.com/giampaolo/psutil) and PyInstaller.
- The model and `llama-server` are **not** part of this project. They have their own licences:
  check the [Ternary Bonsai model page](https://huggingface.co/prism-ml/Ternary-Bonsai-2.5-27B-GGUF)
  and the [PrismML llama.cpp fork](https://github.com/PrismML-Eng/llama.cpp).
- TernDeck is **not affiliated with or endorsed by** PrismML, Anthropic, llama.cpp or Microsoft.
  "Claude" and "Claude Code" belong to Anthropic.
