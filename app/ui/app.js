"use strict";
// The page only shows what Python reports and sends button presses back (see app.py).
const $ = (id) => document.getElementById(id);
const LOG_LIMIT = 600;
const CHECKS = ["mtp", "vision", "auto_summary", "keep_awake", "claude_simple", "notify_app", "notify_desktop", "animations", "context_shift", "proxy_enabled", "mcp_allow_writes"];
let api = null;
let last = null;            // latest snapshot
let logAfter = 0;
let logClears = null;
let logLines = [];
let reportSeen = 0;
let chatKey = "";           // which server start the chat frame shows
let notesAfter = -1;        // last pop-up seen (-1: none yet)
let firstRender = true;
let contextSteps = [8192, 16384, 24576, 32768, 40960, 49152, 57344, 65536];

function showContext(tokens) {
  const words = Math.round(tokens * 0.75 / 1000) * 1000;
  text("context_value", `${tokens / 1024}K (${tokens.toLocaleString("en-US")} tokens)`);
  text("context_hint", `About ${words.toLocaleString("en-US")} words of chat and files at once. `
    + "More context needs more memory.");
}

function text(id, value) {
  const el = $(id);
  if (el.textContent !== value) el.textContent = value;
}
function field(id, value) {
  const el = $(id);
  if (el !== document.activeElement && el.value !== String(value)) el.value = value;
}
function color(id, level, kind) {
  const el = $(id);
  for (const name of ["good", "watch", "bad", "unknown"]) el.classList.remove(kind + name);
  el.classList.add(kind + level);
}
function bar(id, fraction, level) {
  $(id).style.width = Math.round(fraction * 100) + "%";
  color(id, level, "bg-");
}
function fill(select, options, chosen) {
  const signature = JSON.stringify(options);
  if (select.dataset.signature !== signature) {
    select.dataset.signature = signature;
    select.replaceChildren(...options.map(([value, label]) => new Option(label, value)));
  }
  if (select.value !== chosen) select.value = chosen;
}
function make(tag, content, className) {
  const el = document.createElement(tag);
  if (content !== undefined) el.textContent = content;
  if (className) el.className = className;
  return el;
}

async function copy(value, button) {
  try {
    await navigator.clipboard.writeText(value);
  } catch (e) {
    const box = make("textarea");
    box.value = value;
    document.body.append(box);
    box.select();
    const done = document.execCommand("copy");
    box.remove();
    // Not the focused window (or the browser refused): let the app copy it instead.
    if (!done && !(api && await api.copy_text(value))) throw new Error("Copy failed");
  }
  if (button) {
    if (!button.dataset.label) button.dataset.label = button.textContent;
    button.textContent = "Copied";
    setTimeout(() => { button.textContent = button.dataset.label; }, 2000);
  }
}

function showPage(name) {
  for (const tab of document.querySelectorAll(".tab")) {
    tab.classList.toggle("active", tab.dataset.page === name);
  }
  for (const page of document.querySelectorAll(".page")) page.hidden = page.id !== "page_" + name;
  if (name === "logs") $("log").scrollTop = $("log").scrollHeight;
}

const LEVEL_ICON = { good: "good", watch: "watch", bad: "bad", unknown: "unknown" };

function toast(level, title, body) {
  const box = $("toasts");
  while (box.children.length >= 4) box.firstChild.remove();
  const el = make("div", undefined, "toast " + (LEVEL_ICON[level] || "unknown"));
  el.append(make("b", title), make("span", body));
  const close = () => {
    el.classList.add("leaving");
    setTimeout(() => el.remove(), 300);
  };
  el.onclick = close;
  box.append(el);
  setTimeout(close, level === "bad" ? 14000 : 7000);
}

function renderSteps(server) {
  const loading = server.running && !server.ready && !server.stopping;
  $("load_steps").hidden = $("load_time").hidden = !loading;
  $("loadbar").hidden = !loading;
  if (!loading) return;
  const items = server.steps.map((label, index) => {
    const li = make("li", label);
    li.className = index < server.stage ? "done" : index === server.stage ? "now" : "";
    return li;
  });
  const signature = items.map((li) => li.className).join();
  if ($("load_steps").dataset.signature !== signature) {
    $("load_steps").dataset.signature = signature;
    $("load_steps").replaceChildren(...items);
  }
  text("load_time", "Loading for " + Math.round(server.elapsed) + " s. The first start after a restart of Windows can take longer.");
}

function renderPc(pc) {
  text("pc_title", pc.title);
  color("pc_title", pc.level, "");
  color("pc_dot", pc.level, "bg-");
  const signature = JSON.stringify(pc.items);
  if ($("pc_items").dataset.signature !== signature) {
    $("pc_items").dataset.signature = signature;
    $("pc_items").replaceChildren(...pc.items.map((item) => {
      const row = make("div");
      const dot = make("span", undefined, "dot");
      color_el(dot, item.level);
      row.append(dot, make("span", item.text));
      return row;
    }));
  }
  $("pc_detect").disabled = pc.busy;
}
function color_el(el, level) { el.classList.add("bg-" + level); }

function renderChat(server, base) {
  const frame = $("chat");
  const key = server.starts + " " + base;
  if (server.ready && chatKey !== key) {
    chatKey = key;
    frame.src = base + "/";
  }
  if (!server.running || server.stopping) {
    if (chatKey) frame.removeAttribute("src");
    chatKey = "";
  }
  const show = chatKey !== "" && chatKey === key;
  frame.hidden = $("chat_tools").hidden = !show;
  $("chat_empty").hidden = show;
  if (server.running) {
    text("chat_title", server.stopping ? "Stopping the model..." : "Loading the model...");
    text("chat_text", "This can take a minute. The chat appears here when the model is ready.");
  } else {
    const failed = server.level === "bad";
    text("chat_title", failed ? "The model did not run" : "The model is not running");
    text("chat_text", failed ? server.status
      : last.files.level === "bad" ? last.files.text + " (Open the Model page.)"
      : "Press Start. The chat appears here when the model is ready.");
  }
  $("chat_start").hidden = server.running;
  $("chat_start").classList.toggle("primary", !server.running);
}

function renderLog(log) {
  if (log.clears !== logClears) {
    logClears = log.clears;
    logLines = [];
  } else if (!log.lines.length) {
    return;
  }
  logLines = logLines.concat(log.lines).slice(-LOG_LIMIT);
  logAfter = log.last;
  const box = $("log");
  const atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 30;
  box.textContent = logLines.join("\n");
  if (atEnd) box.scrollTop = box.scrollHeight;
}

function render(data) {
  last = data;
  const { settings: s, server, health, speed, context, test, files } = data;

  document.body.classList.toggle("no-anim", !s.animations);
  text("version", "v" + data.version);
  $("demo_chip").hidden = !data.demo;
  text("status", server.status);
  color("status_dot", server.level, "bg-");
  $("status_dot").classList.toggle("pulse", server.busy);
  $("start").disabled = $("chat_start").disabled = !server.can_start;
  $("stop").disabled = !server.running || server.stopping;
  $("banner").hidden = !server.pending;
  $("restart").disabled = files.level === "bad";

  text("top_speed", speed.title);
  bar("top_speed_bar", speed.fraction, speed.level);
  text("top_context", context.title);
  $("top_context").title = context.title;
  $("top_speed").title = speed.title;
  bar("top_context_bar", context.fraction, context.level);

  // Problems stay visible on every page.
  const warnings = [];
  if (context.level === "bad" && context.advice) warnings.push(context.advice);
  if (health.level === "bad") warnings.push(...health.advice);
  if (server.level === "bad") warnings.push(server.status);
  $("warning").hidden = !warnings.length;
  text("warning", warnings.join("\n"));

  field("server_exe", s.server_exe);
  field("model_dir", s.model_dir);
  fill($("model_name"), data.models.length ? data.models.map((m) => [m.name, m.label])
    : [["", "No .gguf file found"]], s.model_name);
  const presetOptions = data.presets.map((p) => [p, p]);
  if (!data.presets.includes(s.preset)) presetOptions.unshift([s.preset, s.preset]);
  fill($("preset"), presetOptions, s.preset);
  contextSteps = (data.plan && data.plan.allowed_steps && data.plan.allowed_steps.length)
    ? data.plan.allowed_steps : data.context_steps;
  $("context").max = Math.max(0, contextSteps.length - 1);
  let ctxIndex = contextSteps.indexOf(s.context);
  if (ctxIndex < 0) ctxIndex = contextSteps.length - 1;
  if ($("context") !== document.activeElement) $("context").value = ctxIndex;
  showContext(s.context);
  fill($("cache"), data.cache_levels.map((c) => [c.key, c.label]), s.cache);
  fill($("placement"), [["auto", "Auto (recommended)"], ["gpu", "GPU (fast, needs free GPU memory)"],
                        ["ram", "RAM (about 4 times slower)"]], s.placement);
  text("plan_note", data.plan.message);
  color("plan_note", data.plan.level, "");
  field("port", s.port);
  field("proxy_port", s.proxy_port);
  if (data.proxy) text("proxy_note", data.proxy.note + (data.proxy.running ? " (proxy is running.)" : " (off until Start, or switch off.)"));
  if (data.mcp) {
    field("mcp_exe", data.mcp.exe);
    text("mcp_claude_path", data.mcp.claude_path);
    text("mcp_cursor_path", data.mcp.cursor_path);
    text("mcp_codex_path", data.mcp.codex_path);
    field("mcp_claude", data.mcp.claude_json);
    field("mcp_cursor", data.mcp.cursor_json);
    field("mcp_codex", data.mcp.codex_toml);
  }
  for (const name of CHECKS) $(name).checked = s[name];
  field("memory_dir", data.chat.memory_dir);
  if (typeof TChat !== "undefined" && api) TChat.update(data);
  $("mtp").disabled = !data.mtp.available;
  text("mtp_note", data.mtp.note);
  $("vision").disabled = !data.vision.available;
  text("vision_note", data.vision.note);
  const shift = data.context_shift || {};
  $("context_shift_row").hidden = shift.supported === false;
  if (shift.supported === false) $("context_shift").checked = false;
  text("context_shift_note", shift.note || "");
  text("files_text", files.text);
  color("files_text", files.level, "");

  field("api_openai", data.api.openai);
  field("api_base", data.api.base);
  text("api_model", data.api.model);
  $("test").disabled = !test.can;
  text("test", test.running ? "Testing..." : "Test connection");
  text("test_text", test.text);
  color("test_text", test.level, "");
  $("bench").disabled = !data.bench.can;
  text("bench", data.bench.running ? "Testing..." : "Run speed test");
  text("bench_text", data.bench.text);
  color("bench_text", data.bench.level, "");
  $("copy_bench").disabled = !data.bench.text.startsWith("Speed test (");
  $("claude_conflict").hidden = !data.claude.conflict;
  text("claude_conflict", data.claude.conflict);
  text("claude_note", data.claude.note);
  color("claude_note", data.claude.level, "");
  renderPc(data.pc);
  $("health_claude").hidden = !data.claude.conflict;
  text("health_claude", data.claude.conflict ? "Claude Code: " + data.claude.conflict : "");

  text("health_title", health.title);
  color("health_title", health.level, "");
  color("health_dot", health.level, "bg-");
  text("health_gpu", health.gpu);
  $("meters").replaceChildren(...health.meters.map((m) => {
    const box = make("div", undefined, "meter");
    const track = make("div", undefined, "bar");
    const inner = make("i", undefined, "bg-" + m.level);
    inner.style.width = Math.round(m.fraction * 100) + "%";
    track.append(inner);
    box.append(make("span", m.title + ": " + m.value), track);
    return box;
  }));
  text("health_advice", health.advice.join("\n"));
  $("health_advice").style.whiteSpace = "pre-line";
  text("speed", speed.title);
  bar("speed_bar", speed.fraction, speed.level);
  text("speed_detail", speed.detail);
  text("context", context.title);
  bar("context_bar", context.fraction, context.level);
  text("context_advice", context.advice);
  color("context_advice", context.level, "");

  let missing = false;
  for (const [key, [level, label]] of Object.entries(data.downloads)) {
    const el = $("download_" + key);
    if (!el) continue;
    el.textContent = label;
    el.className = level;
    missing = missing || level === "bad";
  }
  color("downloads_dot", missing ? "bad" : "unknown", "bg-");
  $("downloads_dot").hidden = !missing;

  renderChat(server, data.api.base);
  renderSteps(server);
  renderLog(data.log);
  if (s.notify_app) {
    for (const note of data.notes.items) if (note.app) toast(note.level, note.title, note.text);
  }
  notesAfter = data.notes.last;
  if (firstRender) {
    firstRender = false;
    const wait = Math.max(0, 1300 - performance.now());
    setTimeout(() => $("splash").classList.add("gone"), wait);
    setTimeout(() => $("splash").remove(), wait + 700);
  }
  if (data.report > reportSeen) {
    reportSeen = data.report;
    openReport();
  }
}

function buildDownloads(items) {
  $("downloads").replaceChildren(...items.map((item) => {
    const card = make("div", undefined, "card");
    const title = make("h2", item.title);
    if (item.status) {
      const status = make("span", "");
      status.id = "download_" + item.status;
      title.append(status);
    }
    const links = make("div", undefined, "links");
    for (const [label, url] of item.links) {
      const pair = make("div");
      const open = make("button", label);
      open.onclick = () => run(() => api.open_link(url));
      const copyButton = make("button", "Copy link");
      copyButton.onclick = () => run(() => copy(url, copyButton));
      pair.append(open, copyButton);
      links.append(pair);
    }
    card.append(title, make("p", item.note, "muted"), links);
    return card;
  }));
}

async function openReport() {
  text("report", await api.report_text());
  $("modal").hidden = false;
  $("copy_report").focus();
}

let reported = "";
function problem(error) {
  const message = String((error && (error.stack || error.message)) || error);
  if (message.startsWith("ResizeObserver loop")) return;      // harmless browser notice
  if (api && message !== reported) {
    reported = message;
    api.app_error(message);
  }
}
window.addEventListener("error", (e) => problem(e.error || e.message));
window.addEventListener("unhandledrejection", (e) => problem(e.reason));

let busy = null;
async function update() {
  // One snapshot at a time, so log lines are never added twice.
  while (busy) await busy;
  busy = (async () => render(await api.snapshot(logAfter, notesAfter)))();
  try {
    await busy;
  } finally {
    busy = null;
  }
}
async function run(action) {
  try {
    await action();
    await update();
  } catch (e) {
    problem(e);
  }
}
async function loop() {
  try {
    await update();
  } catch (e) {
    problem(e);
  }
  setTimeout(loop, 700);
}

function wire() {
  const on = (id, action) => { $(id).onclick = () => run(action); };
  for (const tab of document.querySelectorAll(".tab")) tab.onclick = () => showPage(tab.dataset.page);
  for (const id of ["start", "chat_start"]) on(id, () => api.start());
  on("stop", () => api.stop());
  on("restart", () => api.restart());
  on("browse_server", () => api.browse_server());
  on("browse_folder", () => api.browse_folder());
  on("refresh", () => api.refresh_models());
  on("open_models", () => api.open_model_folder());
  on("browse_memory", () => api.browse_memory_folder());
  on("open_memory", () => api.open_memory_folder());
  $("context").oninput = () => showContext(contextSteps[Number($("context").value)]);
  $("context").onchange = () => run(async () => {
    await api.set_value("context", contextSteps[Number($("context").value)]);
    $("context").blur();
  });
  for (const id of ["model_name", "preset", "port", "proxy_port", "cache", "placement"]) {
    $(id).onchange = () => run(async () => {
      await api.set_value(id, $(id).value);
      $(id).blur();
    });
  }
  $("port").onkeydown = (e) => { if (e.key === "Enter") $("port").blur(); };
  $("proxy_port").onkeydown = (e) => { if (e.key === "Enter") $("proxy_port").blur(); };
  for (const id of CHECKS) {
    $(id).onchange = () => run(() => api.set_value(id, $(id).checked));
  }
  for (const button of document.querySelectorAll("[data-copy]")) {
    button.onclick = () => run(() => copy($(button.dataset.copy).value, button));
  }
  on("show_key", async () => {
    const box = $("api_key");
    const hidden = box.type === "password";
    box.value = hidden ? await api.api_key() : "";
    box.type = hidden ? "text" : "password";
    box.placeholder = "********************";
    text("show_key", hidden ? "Hide" : "Show");
  });
  $("api_key").placeholder = "********************";
  for (const id of ["copy_key", "chat_key"]) on(id, async () => copy(await api.api_key(), $(id)));
  on("copy_claude", async () => copy(await api.claude_setup(), $("copy_claude")));
  on("test", () => api.test_connection());
  on("bench", () => api.speed_test());
  on("copy_bench", () => copy($("bench_text").textContent, $("copy_bench")));
  on("pc_detect", () => api.detect_pc());
  on("claude_folder", () => api.browse_claude_folder());
  on("test_notification", () => api.test_notification());
  on("chat_reload", () => { chatKey = ""; });
  on("chat_browser", () => api.open_link(last.api.base + "/"));
  on("show_report", () => openReport());
  on("copy_report", () => copy($("report").textContent, $("copy_report")));
  on("close_report", () => { $("modal").hidden = true; });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") $("modal").hidden = true; });
  on("copy_log", async () => copy(await api.log_text(), $("copy_log")));
  on("open_logs", () => api.open_log_folder());
  on("clear_log", () => api.clear_log());
}

// Tell Python when the window is in front (for Windows notifications). A short delay
// avoids a false "away" when the click only moved into the chat frame.
let focusTimer = null;
function reportFocus() {
  clearTimeout(focusTimer);
  focusTimer = setTimeout(() => {
    try { if (api) api.set_focus(document.hasFocus() && !document.hidden); } catch (e) { /* ignore */ }
  }, 150);
}
for (const name of ["focus", "blur"]) window.addEventListener(name, reportFocus);
document.addEventListener("visibilitychange", reportFocus);

let started = false;
async function start() {
  if (started || !(window.pywebview && window.pywebview.api && window.pywebview.api.snapshot)) return;
  started = true;
  api = window.pywebview.api;
  wire();
  TChat.init(api);
  reportFocus();
  buildDownloads(await api.downloads());
  loop();
}
window.addEventListener("pywebviewready", start);
start();
