# Testing: what was tested, how, and the results

Everything here was tested on **one laptop**. Numbers from other PCs will differ.
Things that were not tested are marked **not tested**.

## Test setup

| | |
|---|---|
| Laptop | HP Victus 16 |
| CPU | Intel Core i7-13620H (10 cores, 16 threads) |
| GPU | NVIDIA GeForce RTX 4070 Laptop, 8 GB |
| RAM | 32 GB |
| System | Windows 11 |
| Model | Ternary Bonsai 2.5 27B, `PTQ1_0` file (5.93 GB) |
| Server | PrismML llama.cpp fork, CUDA build (`llama-server.exe`) |
| Claude Code | 2.1.86 (Windows). 2.1.332 was also used on Linux against a fake server. |

Server flags the app uses: `-ngl 99 -c <context> -np 1 --host 127.0.0.1 --port 8080 --alias bonsai --min-p 0`
plus one of `--no-kv-offload` (chat memory in RAM) or `--cache-type-k/v q8_0` (compressed, on the GPU).

## 1. Speed results

Speed is "tokens per second" while the model writes its reply (higher is faster).

| Date | App | Preset (context) | Reply speed | Prompt reading |
|---|---|---|---|---|
| 2026-11-29 | earlier version | Fast chat 16K, GPU | 33.4 t/s | - |
| 2026-11-29 | earlier version | Agent 32K, chat memory in RAM | 8.62 t/s | - |
| 2026-11-29 | earlier version | Agent 32K compressed q8, GPU | 35.2 t/s | - |
| 2026-11-29 | earlier version | 32K RAM, after a 20,000-token prompt | 4.58 t/s | 494 t/s |
| 2026-11-29 | earlier version | 32K q8, after a 20,000-token prompt | 32.3 t/s | 753 t/s |
| 2026-12-01 | v5 | 32K q8, long story, 1st answer (2,064 tokens) | 34.4 t/s | - |
| 2026-12-01 | v5 | 32K q8, long story, 2nd answer (2,312 tokens) | 32.6 t/s | - |
| 2026-12-01 | v5 | 32K q8, whole story (4,376 tokens in 2 min 11 s) | 33.4 t/s average | - |
| 2026-12-03 | v6 | Speed test button, 32K q8 (3 runs, 564-token prompt, 128 tokens written) | **36.1 t/s** (median; 36.0 to 36.1) | 690 t/s (first run 409 t/s while warming up) |
| 2026-12-03 | v6 | Claude Code session, 32K q8, about 8,700 tokens of context | 31.8 to 33.8 t/s | 800 to 875 t/s on a 7,200-token prompt |
| 2026-12-03 | v6 | **MTP on**, 32K q8, Speed test button (same prompt as above) | **62.2 t/s** (median; 61.1 to 62.4) | 584 t/s |

MTP ("Faster replies") on the same laptop and the same Speed test: **62.2 t/s instead of 36.1 t/s (about 1.7 times faster)**.
The server reported that 55% of the draft guesses were accepted. GPU memory rose to **7.8 of 8.0 GB** (it was 6.9 GB without MTP during the long story), so the app showed its red "GPU memory full" warning. It still ran. Prompt reading was a little slower (584 against 690 t/s).
Limits of this result: the Speed test is one short test with a fixed prompt. Speed gains from MTP change with the kind of text, so real chats may differ.

**MTP safety test (2026-12-04, same laptop, 32K q8, MTP on):**

| Case | Result |
|---|---|
| Long story in the chat (two long generations) | No crash, no out-of-memory. 48.6 to 53.0 t/s (about 33 t/s without MTP, so about 1.5 times faster). Draft acceptance 36% and 45%. GPU memory 7.7 to 7.8 of 8.0 GB. The app showed its red "GPU memory full" warning, but the model kept working. |
| Claude Code (Simple mode) asked to create `hello4.txt` with the text `MTP test` and read it | **Worked.** The file was created with the right text. A 7,214-token prompt was read at 734 t/s. Replies ran at 50 to 65 t/s. Draft acceptance 47% to 87% (higher on short, predictable text). The app still said Ready. |

So on this PC, MTP is safe for long chats and Claude Code at 32K, but the GPU has almost no spare memory (about 0.2 to 0.3 GB). Closing other programs that use the GPU (games, video, browsers with hardware acceleration) is wise.

During the long story (without MTP): GPU memory 6.9 of 8.0 GB, GPU temperature 64 C, RAM 20.5 of 31.7 GB.

What the numbers say: keeping the chat memory on the GPU in compressed (q8) form is about 4 times faster than keeping it in RAM, and it stays fast with a long prompt.

### How to measure your own speed
Open **Health**, wait for **Ready**, and press **Run speed test**. It sends the same prompt
three times and reads the server's own timing, then shows the median. Press **Copy result** to share it.

The speed-test prompt (a fixed paragraph about a lighthouse keeper, repeated 8 times, then):
`Continue this story in the same style, with at least ten more sentences.`
Each run writes 128 tokens, with temperature 0 and the prompt cache off.

## 2. Function tests on the laptop (v5, Windows)

| Test | What was done | Result |
|---|---|---|
| Build | `build.bat` on Windows | Pass |
| Start / Ready | Start with 32K q8 | Pass: Ready, context 32,768 tokens |
| Chat | Long story in the built-in chat | Pass (the log shows two generations for one answer; cause not confirmed) |
| Test connection | Press the button | Pass: question answered `pong` in 2 s, tool call `get_weather` for Paris in 3 s |
| File dialogs | Browse for server and model folder | Pass after one fix (file filter format) |
| Restart flow | Change preset, press Restart model | Pass: restarted with the new setting |
| Log copy | Copy log | Pass |
| Settings persist | Close and reopen the app | Pass |
| Keep awake | Reply for about 2 minutes, watch `powercfg` | Pass: the app showed under SYSTEM during the reply, `None` before and after |
| Close with the app | Kill the app, look for `llama-server` | Pass: server was gone |
| Claude Code | Create and read a file | Pass after a fix (see section 4) |

### v6 on Windows (2026-12-03, same laptop)

| Test | Result |
|---|---|
| Start screen, then the app opens | Pass |
| Settings copied from the old app (server, model folder, preset) | Pass |
| Saved chats still there | Pass |
| Loading steps and moving bar while the model starts | Pass |
| "Model ready" pop-up | Pass |
| Windows notification (Send a test notification) | Pass: the notification appeared |
| "Reply finished" Windows notification after a long reply (app minimised) | Pass |
| Animations switch | Pass |
| Health: PC check matches the PC | Pass (CPU and System lines have a grey dot because they are information, not a check) |
| Speed test | Pass: 36.1 t/s, see section 1 |
| Claude Code warning about another address in Claude's own settings | Pass: shown |
| Write settings for a folder, then Claude Code creates and reads a file | Pass |
| Copy Claude Code PowerShell setup | Pass: includes `CLAUDE_CODE_AUTO_COMPACT_WINDOW="32768"` |
| Report for GitHub hides the Windows user folder and the API key | Pass |
| Close with the app, no server left | Pass |

### Image input test (2026-12-04, same laptop, MTP off, 32K q8)

llama-server was started by hand with `--mmproj Ternary-Bonsai-2.5-27B-mmproj-Q8_0.gguf --no-mmproj-offload`
(vision part on the CPU), then a photo of a black-and-tan dog on grass was attached in the chat with the question "What is in this image?".

| What | Result |
|---|---|
| Answer | Correct: black-and-tan dog lying on grass, mouth open, yellow collar with a tag, fence, trees with yellow leaves, grey sky. Nothing invented. |
| Reading the image and prompt | 644 tokens in 5.2 s (123 t/s, includes the vision part on the CPU) |
| Reply speed | 35.6 t/s (same as text only) |
| Whole answer | 16.4 s, 1,041 tokens, no crash |
| GPU memory | 7,033 of 8,188 MiB used (about 1.1 GB free) |
| Log notes | `non-consecutive token position` lines appear for image tokens. They are normal. |

**TernDeck 6.1 on the same laptop (Image input switch on, MTP off):** the app started the server with the same flags by itself. The same photo and question gave a correct answer: 644 tokens read in 5.0 s (128 t/s), reply 304 tokens at 35.95 t/s, 8.5 s. Turning on Faster replies (MTP) turned Image input off, as designed.
The server log also warns that Qwen-VL models "require at minimum 1024 image tokens" for grounding tasks (finding where things are). Plain descriptions worked without it. The option `--image-min-tokens 1024` is not used by TernDeck.

## 3. PowerShell commands used

Keep awake (run in a normal PowerShell window; start a long reply in the chat; it prints the
Windows "power requests" every 5 seconds):

```powershell
1..60 | ForEach-Object { Get-Date -Format "HH:mm:ss"; powercfg /requests | Select-String -Pattern "SYSTEM:" -Context 0,2; Start-Sleep -Seconds 5 }
```

While a reply is being written, `TernDeck.exe` should appear under `SYSTEM:`. Before and after it should say `None.`

Close with the app (the server must disappear when the app is killed):

```powershell
Stop-Process -Name TernDeck -Force
Start-Sleep -Seconds 3
Get-Process llama-server -ErrorAction SilentlyContinue
```

Nothing should be printed by the last line.

Server health, and a direct call with the API key (replace the key):

```powershell
Invoke-RestMethod http://127.0.0.1:8080/health
```

Claude Code, in the test folder, with debug output written to a file (a plain `> file` redirect produced an empty file, `--debug-file` works):

```powershell
claude --version
claude -p "Say hi"
claude -p "Say hi" --debug-file C:\path\to\debug.txt
```

## 4. Test prompts

| Where | Prompt |
|---|---|
| Test connection (question) | `Reply with exactly one word: pong` |
| Test connection (tool call) | Asks for the weather in Paris with a `get_weather` tool available |
| Speed test | See section 1 |
| Claude Code | `Create hello.txt with the text Hello, then read it` and `Create hello2.txt with the text Hello again, then read it` |
| Long story | A request for a long story, to produce several thousand tokens (the exact wording was not saved) |
| Long prompt | About 20,000 tokens of text pasted into the chat, to test prompt reading and the 32K presets |

### Claude Code results (Windows, v5 test)

| Step | Result |
|---|---|
| First try with PowerShell setup | `ConnectionRefused` / `Execution error` |
| Cause | Claude Code's own settings file (`%USERPROFILE%\.claude\settings.json`) was set by another tool to a different address, and **settings-file values win over environment variables**. The debug file showed the wrong address. |
| Fix | A settings file in the project folder (`.claude\settings.local.json`). v6 has a button that writes it. |
| Second problem | `401 Invalid API Key`: the key was not the one from the app |
| Third problem | Claude Code compacted the chat after almost every step. With `CLAUDE_CODE_AUTO_COMPACT_WINDOW=28000` it thought the memory was full (it keeps a fixed reserve). With the window at the real context (32768) and a 4096 reply limit it did not compact. |
| Final | Pass: created `hello.txt` and `hello2.txt` and read them back. Claude Code used a shell command for the write in one run. The second task took 43 s. |

## 5. Checks run by the developer (Linux, real server)

A Linux build of the PrismML `llama-server` with a tiny test model was used, so the speed numbers from
these runs mean nothing. They test the app's logic.

| Suite | Checks | Result |
|---|---|---|
| Server start/stop, API key, restart, logs, context bar, Claude snippet, keep-awake logic, crash messages, MTP switch logic | 41 | all pass |
| v6 logic: settings move from the old name, PC rules, Claude settings files, Windows notification text, loading steps, pop-ups, speed test, demo mode | 52 | all pass |
| v6 window (headless Qt browser): splash, loading steps, pop-ups, PC card, speed test button, Claude warning, switches, copy buttons, report, small window, Image input switch | 30 | all pass |
| v6.1 Image input logic: finding the vision file, command flags, MTP conflict, removed file, old server | 28 | all pass |
| v7 settings: context slider, compression, automatic GPU or RAM plan, presets migration | part1.py (Linux reference) | all pass |
| v7 chat store, memory folder, automatic summary | part2.py (Linux reference) | all pass |
| v7 tools: search providers, GitHub, files, downloads, approvals, private-address block, Research | 99 (Linux reference) | all pass |
| v7 window tests: settings page, Tern Harness (then named TernDeck chat), tools card | 40 + 50 (Linux reference) | all pass |
| Windows `tests/` (pytest): core/clamp/context-shift, chatstore, projects, tools safety, fake_llama tools/thinking/context-full | 22 | all pass (2026-12-05, v7.0) |
| Windows `tests/` v7.1: 256K clamp/RAM block, MCP protocol/safety/stdout, smart-context proxy, Tern Harness window (Playwright) | see REPORT.md | all pass (logic/fake; 2026-12-05) |

Claude Code 2.1.332 was run on Linux against a fake server: Simple mode sends 3 tools (about 3.9K characters of tool text), full mode about 12 tools (about 49K characters). This is why Simple mode is recommended at 32K.

## 6. Not tested yet

**Tested on Windows (logic / fake server, 2026-12-05):** context clamp to 65536 (v7.0) and to 262144 with RAM blocking (v7.1), `--context-shift` flag on/off, projects add/remove without deleting folders, missing project folder vanishes from the list, tools always offered in fake chat, search triggers a tool call, plain question does not, context-full HTTP error path, thinking kwargs logged, write/download approval required, private IP blocked, keys not in report/log, no `run_command` tool, MCP stdio protocol + safety, smart-context proxy compact/pass-through, Playwright window labels for Tern Harness / MCP / proxy. On the owner's laptop (2026-12-05, v7.0) these also passed with the real model: automatic tools, web search, write approval, pictures (paperclip), projects, Research, and thinking on and off (the first Low/Medium/High levels gave empty replies, so only on and off remain).

**Still not tested with the real model / real GPU / real keys on Windows:** 96K–256K on the real GPU/RAM, MCP against real Claude Desktop / Cursor / Codex, smart-context proxy with a real third-party app, Tern Harness end-to-end with Bonsai, write approval with the real model, Research mode, downloads, GitHub tools with a real token, keyless search inside the built exe under load, drag-and-drop of huge images, and long chats that actually hit a full context without context-shift.

- **Image input:** tested on one PC with one photo. Larger images, many images in one chat, grounding tasks (finding where things are) and the BF16 vision file are not tested. Image input with MTP is blocked on purpose.
- **MTP on other PCs, with 64K context, or with other GPU programs running.** On the test laptop it worked with a long story and Claude Code at 32K, but only 0.2 to 0.3 GB of GPU memory stayed free.
- **Windows notifications** passed on one PC (Windows 11). They stay marked experimental until more PCs confirm.
- **The Windows clipboard backup** for the copy buttons. The copy buttons work, but the page's own copy may have done the job, so the backup path was not proven.
- AMD and Intel GPUs, Windows 10, other NVIDIA cards.
- The q4 compressed preset and the 64K preset.
- Claude Code in full mode (not Simple) at 64K.

## How to add your results

See [CONTRIBUTING.md](../CONTRIBUTING.md). A speed-test result and the report from the Logs page are enough.
