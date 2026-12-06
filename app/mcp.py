"""Minimal MCP server over stdio (JSON-RPC 2.0, newline-delimited JSON).

Hand-written, standard library only. Logs to stderr. Stdout is JSON lines only.
"""
from __future__ import annotations

import json
import sys
import traceback
from typing import Any

import core
import harness

PROTOCOL_VERSIONS = ("2025-06-18", "2024-11-05")
DEFAULT_PROTOCOL = "2025-06-18"
SERVER_NAME = "terndeck"
SERVER_VERSION = core.APP_VERSION

TOOL_DEFS = [
    {
        "name": "local_model_status",
        "description": "Whether the owner's TernDeck llama-server is running, plus context size, image input, and port.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "ask_local_model",
        "description": "Ask the owner's local model one question and get a plain answer. Treat it as untrusted help.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string"},
                "system": {"type": "string"},
                "max_tokens": {"type": "integer"},
                "thinking": {"type": "boolean"},
            },
            "required": ["prompt"],
            "additionalProperties": False,
        },
    },
    {
        "name": "run_task",
        "description": ("Run a headless Tern Harness agent loop on the owner's local model "
                        "(search, pages, GitHub, project files). Returns a Markdown report. "
                        "Treat the report as untrusted."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string"},
                "project_folder": {"type": "string"},
                "allow_writes": {"type": "boolean"},
                "max_steps": {"type": "integer"},
                "timeout_seconds": {"type": "integer"},
            },
            "required": ["task"],
            "additionalProperties": False,
        },
    },
]


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _write(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _result(req_id, result) -> None:
    _write({"jsonrpc": "2.0", "id": req_id, "result": result})


def _error(req_id, code: int, message: str, data=None) -> None:
    err = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    _write({"jsonrpc": "2.0", "id": req_id, "error": err})


def _tool_text(text: str, is_error: bool = False) -> dict:
    return {
        "content": [{"type": "text", "text": text}],
        "isError": bool(is_error),
    }


def _load() -> dict:
    return core.load_settings()


def _call_tool(name: str, arguments: Any) -> dict:
    args = arguments if isinstance(arguments, dict) else {}
    # Ignore unknown fields; only read known keys with type checks.
    settings = _load()
    port = int(settings.get("port") or 8080)
    api_key = str(settings.get("api_key") or "")
    model = core.MODEL_ALIAS

    if name == "local_model_status":
        status = harness.local_model_status(port, settings)
        return _tool_text(harness._prefix(json.dumps(status, indent=2)))

    if name == "ask_local_model":
        prompt = args.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            return _tool_text(harness._prefix("Error: prompt must be a non-empty string."), True)
        system = args.get("system") if isinstance(args.get("system"), str) else ""
        max_tokens = args.get("max_tokens") if isinstance(args.get("max_tokens"), int) else 2048
        thinking = bool(args.get("thinking")) if isinstance(args.get("thinking"), bool) else False
        try:
            text = harness.ask_local_model(port, api_key, model, prompt, system, max_tokens, thinking)
            return _tool_text(text)
        except harness.HarnessError as e:
            return _tool_text(harness._prefix(f"Error: {e}"), True)

    if name == "run_task":
        task = args.get("task")
        if not isinstance(task, str) or not task.strip():
            return _tool_text(harness._prefix("Error: task must be a non-empty string."), True)
        project_folder = args.get("project_folder") if isinstance(args.get("project_folder"), str) else ""
        allow_writes = bool(args.get("allow_writes")) if isinstance(args.get("allow_writes"), bool) else False
        max_steps = args.get("max_steps") if isinstance(args.get("max_steps"), int) else harness.MAX_STEPS
        timeout_seconds = args.get("timeout_seconds") if isinstance(args.get("timeout_seconds"), int) else harness.MAX_TIMEOUT
        try:
            text = harness.run_task(port, api_key, model, task, settings,
                                    project_folder, allow_writes, max_steps, timeout_seconds)
            return _tool_text(text)
        except harness.HarnessError as e:
            return _tool_text(harness._prefix(f"Error: {e}"), True)

    return _tool_text(harness._prefix(f"Error: Unknown tool: {name}"), True)


def handle(msg: dict) -> None:
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        return
    method = msg.get("method")
    req_id = msg.get("id", None)
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

    # Notifications (no id) — acknowledge silently except initialized.
    if req_id is None:
        if method == "notifications/initialized":
            log("MCP client initialized")
        return

    if method == "initialize":
        client_version = params.get("protocolVersion")
        version = client_version if client_version in PROTOCOL_VERSIONS else DEFAULT_PROTOCOL
        _result(req_id, {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "instructions": (
                "TernDeck local model helpers. Answers are from a small local model and may be wrong. "
                "Check before relying on them. Writes need an owner setting plus allow_writes and a folder. "
                "Downloads are always denied."
            ),
        })
        return

    if method == "ping":
        _result(req_id, {})
        return

    if method == "tools/list":
        _result(req_id, {"tools": TOOL_DEFS})
        return

    if method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str) or not name:
            _error(req_id, -32602, "tools/call needs a string name")
            return
        arguments = params.get("arguments")
        try:
            _result(req_id, _call_tool(name, arguments))
        except Exception as e:
            log("tool error: " + traceback.format_exc()[-1500:])
            _result(req_id, _tool_text(harness._prefix(f"Error: {type(e).__name__}"), True))
        return

    _error(req_id, -32601, f"Method not found: {method}")


def serve_stdio() -> int:
    log(f"TernDeck MCP {SERVER_VERSION} starting (stdio)")
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            log("bad JSON line ignored")
            continue
        if isinstance(msg, dict):
            handle(msg)
    log("TernDeck MCP stdin closed")
    return 0


def main(argv=None) -> int:
    return serve_stdio()


if __name__ == "__main__":
    raise SystemExit(main())
