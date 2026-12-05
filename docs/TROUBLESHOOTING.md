# Troubleshooting

## The model does not start
- The **Logs** page shows what the server said. Press **Report for GitHub** to copy it.
- **Out of memory:** pick a smaller preset (for example Fast chat 16K), or close other programs that use the GPU. The model file alone needs about 6 GB of GPU memory.
- **Port already in use:** another copy of the server (or an old version of the app) is running. Stop it, or change the port on the Model page.
- **llama-server.exe missing DLLs:** download the CUDA DLLs zip with the same CUDA number as the server and unzip both into the same folder.
- **MTP switch is grey:** it needs the `-mtp` model file in the model folder, next to the normal one.

## The window does not open
The app needs the Microsoft Edge **WebView2 Runtime** (included in Windows 11). If a message box appears, install the runtime from Microsoft and try again.

## Windows says "unknown publisher" (SmartScreen)
The `.exe` is not code-signed. Choose **More info**, then **Run anyway**, or build it yourself from the source. Compare the file with `SHA256SUMS.txt` from the release:

```powershell
Get-FileHash .\TernDeck.exe -Algorithm SHA256
```

## The chat asks for an API key
Press **Copy API key** above the chat, paste it in the chat's key box and save. Only needed once.

## Claude Code cannot connect

Symptoms: `Unable to connect to API (ConnectionRefused)` or just `Execution error`, and the Logs page shows no request.

**Cause 1: Claude Code's own settings send it somewhere else.** Another tool may have written `ANTHROPIC_BASE_URL` into `%USERPROFILE%\.claude\settings.json`. Settings files **win over** the PowerShell setup. TernDeck shows a warning on the Health and Agents pages when it sees this.

Fix: Agents page, **Write settings for a folder**. That writes `.claude\settings.local.json` in your project folder, which wins over the global file. You do not need to change the global file.

To see where Claude Code connects, run:

```powershell
claude -p "Say hi" --debug-file C:\path\to\debug.txt
```

and look for `ANTHROPIC_BASE_URL=` in the file. (`> file` or `2>&1 | Out-File` gave an empty file in testing; use `--debug-file`.)

**Cause 2: `401 Invalid API Key`.** The key in the settings file is not the one in TernDeck. When you copy a code block, it replaces what you copied before. Use **Write settings for a folder** so the app writes the key for you.

**Cause 3: the model is not running.** Wait for **Ready** at the top of the app.

## Claude Code says "Conversation compacted" all the time
The compact window must equal the real context (32768 for the 32K presets) and the reply limit should be small. The settings that TernDeck writes do this. Do not set `CLAUDE_CODE_AUTO_COMPACT_WINDOW` lower than the context. Claude Code keeps a fixed reserve, so with a 32K model it compacts after about 15,000 tokens. A bigger context (64K) gives more room but is slower on an 8 GB laptop.

## Replies are slow
- Chat memory in RAM (the "(RAM)" presets) is about 4 times slower than the GPU presets on the test laptop. Try **Agent - 32K compressed q8 (GPU)**.
- Check the Health page: if GPU memory is near full, the model may be using shared memory.
- Press **Run speed test** and compare with the table in [TESTING.md](TESTING.md).

## The laptop went to sleep during a long reply
**Keep laptop awake** only stops idle sleep. Closing the lid or pressing the power button still sleeps the laptop.

## Web search says "blocked" or finds nothing
- The keyless option (`ddgs`) is experimental. Search sites can block it or limit how often you use it. Wait a few minutes, or choose Tavily, Serper, Brave, Exa, Jina or your own SearXNG on the Agents page and press **Test search**.
- "ddgs is not installed": the exe was built without it. Run `build.bat` again with internet on, or use a search service with a key.
- Private or local addresses (for example `192.168...`) are blocked on purpose.

## TernDeck chat does not use tools
Tools are always available. Ask clearly to search, read a page, or work with files, and check the model is Ready. File tools need an open **project** (or the fallback folder on the Agents page). Small models sometimes ignore tools; try again with a clearer request.

## "Context is full. Start a new chat."
Press **New chat with summary**, or turn on **Keep going when full** on the Model page (experimental; the model may forget the oldest messages). The 90% automatic summary still runs when that switch is on.

## A project disappeared from the list
The folder no longer exists on disk. TernDeck only removes it from the list; it never deletes project folders. Add the folder again with **New project** if you moved it.

## Reset everything
Close the app and delete the folder `%APPDATA%\TernDeck`. This removes settings, the API key and saved chats. Your model files are not touched.

## Build says "failed" at "set_exe_build_timestamp" (but there is an exe)
PyInstaller could not rewrite the finished exe (a virus scanner or locked file; seen on Windows 11 build 26300). `build.bat` now notices this and runs `finish_exe.py`, which sets the build time and the checksum on a fresh copy. If it still fails, add the `app` folder to Windows Security exclusions and run `build.bat` again.
