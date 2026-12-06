"""TernDeck v6: one window with the chat, model, agent, health and log pages.

The window is a local web page (folder "ui") shown with pywebview, which uses Microsoft
Edge WebView2 on Windows. controller.py does the work; core.py holds the logic."""
import ctypes
import os
import sys
import traceback
import webbrowser
from pathlib import Path

import core
from controller import Controller

TITLE = f"TernDeck {core.APP_VERSION}"
CLOSE_QUESTION = "The model is running. Stop it and close the app?"


def resource(name: str) -> str:
    """A file that ships with the app, also inside the packaged .exe."""
    return str(Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / name)


def free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind((core.HOST, 0))
        return s.getsockname()[1]


def _set_clipboard(text: str) -> bool:
    """Windows only: write plain text to the clipboard."""
    import ctypes
    from ctypes import wintypes
    kernel, user = ctypes.windll.kernel32, ctypes.windll.user32
    kernel.GlobalAlloc.argtypes, kernel.GlobalAlloc.restype = [wintypes.UINT, ctypes.c_size_t], wintypes.HGLOBAL
    kernel.GlobalLock.argtypes, kernel.GlobalLock.restype = [wintypes.HGLOBAL], ctypes.c_void_p
    kernel.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel.GlobalFree.argtypes = [wintypes.HGLOBAL]
    user.OpenClipboard.argtypes = [wintypes.HWND]
    user.SetClipboardData.argtypes, user.SetClipboardData.restype = [wintypes.UINT, wintypes.HANDLE], wintypes.HANDLE
    data = (text + "\0").encode("utf-16-le")
    handle = kernel.GlobalAlloc(0x0002, len(data))        # GMEM_MOVEABLE
    if not handle:
        return False
    pointer = kernel.GlobalLock(handle)
    if not pointer:
        kernel.GlobalFree(handle)
        return False
    ctypes.memmove(pointer, data, len(data))
    kernel.GlobalUnlock(handle)
    if not user.OpenClipboard(None):
        kernel.GlobalFree(handle)
        return False
    try:
        user.EmptyClipboard()
        done = bool(user.SetClipboardData(13, handle))     # CF_UNICODETEXT; Windows owns it now
    finally:
        user.CloseClipboard()
    if not done:
        kernel.GlobalFree(handle)
    return done


class Api:
    """The only things the window's page may ask for. Names starting with _ stay private."""

    def __init__(self, controller):
        self._c = controller
        self._window = None

    # reading
    def snapshot(self, after=0, notes_after=-1):
        data = self._c.snapshot(int(after), int(notes_after))
        if self._window is not None and not data["demo"]:
            # pywebview reads this when the close button is pressed.
            self._window.confirm_close = data["server"]["running"]
        return data

    def downloads(self):
        return core.DOWNLOADS

    def api_key(self):
        return self._c.settings["api_key"]

    def log_text(self):
        return self._c.log_text()

    def report_text(self):
        return self._c.report_text()

    def claude_setup(self):
        return self._c.claude_setup()

    # actions
    def set_value(self, key, value):
        self._c.set_value(key, value)

    def refresh_models(self):
        self._c.refresh_models()

    def start(self):
        self._c.start()

    def stop(self):
        self._c.stop()

    def restart(self):
        self._c.restart()

    def test_connection(self):
        self._c.test_connection()

    def speed_test(self):
        self._c.speed_test()

    def detect_pc(self):
        self._c.detect_pc()

    def set_focus(self, active):
        self._c.set_focus(active)

    def test_notification(self):
        self._c.test_notification()

    def browse_claude_folder(self):
        """Pick a project folder and write Claude Code's settings file there."""
        folder = self._pick("FOLDER", self._c.settings["model_dir"], ())
        if folder:
            self._c.write_claude_folder(folder)

    # Tern Harness: saved chats and memory notes (plain files in the memory folder)
    def chat_list(self):
        return self._c.chat_list()

    def chat_load(self, chat_id):
        return self._c.chat_load(chat_id)

    def chat_save(self, chat):
        return self._c.chat_save(chat)

    def chat_delete(self, chat_id):
        return self._c.chat_delete(chat_id)

    def memory_read(self):
        return self._c.memory_read()

    def memory_prompt(self):
        return self._c.memory_prompt()

    def memory_write(self, text):
        return self._c.memory_write(text)

    def memory_add(self, title, summary):
        return self._c.memory_add(title, summary)

    def tool_schemas(self, research=False):
        return self._c.tool_schemas(research)

    def tool_describe(self, name, args):
        return self._c.tool_describe(name, args)

    def tool_run(self, name, args, approved=False):
        return self._c.tool_run(name, args, approved)

    def test_search(self):
        return self._c.test_search()

    def save_report(self, title, text):
        return self._c.save_report(title, text)

    def browse_agent_folder(self):
        path = self._pick("FOLDER", self._c.settings["agent_folder"] or self._c.memory_folder(), ())
        if path:
            self._c.set_value("agent_folder", path)

    def projects(self):
        return self._c.projects_info()

    def add_project(self):
        path = self._pick("FOLDER", self._c.memory_folder(), ())
        if path:
            return self._c.add_project(path)
        return self._c.projects_info()

    def remove_project(self, project_id):
        return self._c.remove_project(project_id)

    def set_active_project(self, project_id):
        self._c.set_value("active_project", project_id or "")
        return self._c.projects_info()

    def open_reports_folder(self):
        folder = Path(self._c.memory_folder()) / "reports"
        folder.mkdir(parents=True, exist_ok=True)
        self._open_folder(str(folder))

    def browse_memory_folder(self):
        path = self._pick("FOLDER", self._c.memory_folder(), ())
        if path:
            self._c.set_value("memory_dir", path)

    def open_memory_folder(self):
        folder = Path(self._c.memory_folder())
        folder.mkdir(parents=True, exist_ok=True)
        self._open_folder(str(folder))

    def clear_log(self):
        self._c.clear_log()

    def app_error(self, text):
        self._c.app_error("Window error:\n" + str(text)[:3000])

    def browse_server(self):
        # pywebview only accepts filters written exactly like this: "Words (*.ext)".
        path = self._pick("OPEN", self._c.settings["server_exe"],
                          ("Programs (*.exe)", "All files (*.*)")
                          if sys.platform == "win32" else ())
        if path:
            self._c.set_value("server_exe", path)

    def browse_folder(self):
        path = self._pick("FOLDER", self._c.settings["model_dir"], ())
        if path:
            self._c.set_value("model_dir", path)

    def _pick(self, kind, current, file_types):
        import webview
        start = Path(current) if current else None
        folder = ""
        if start is not None:
            folder = str(start if start.is_dir() else start.parent)
        chosen = self._window.create_file_dialog(
            getattr(webview.FileDialog, kind), directory=folder, file_types=file_types)
        if not chosen:
            return ""
        return chosen if isinstance(chosen, str) else chosen[0]

    def open_model_folder(self):
        self._open_folder(self._c.settings["model_dir"])

    def open_log_folder(self):
        folder = core.log_path().parent
        folder.mkdir(parents=True, exist_ok=True)
        self._open_folder(str(folder))

    @staticmethod
    def _open_folder(folder):
        if not folder or not Path(folder).is_dir():
            return
        if sys.platform == "win32":
            os.startfile(folder)
        else:
            import subprocess
            subprocess.Popen(["xdg-open", folder])

    def copy_text(self, text):
        """Backup for the page's own copy: put text on the Windows clipboard directly.
        The page cannot copy while its window is not the focused one."""
        if sys.platform != "win32" or not isinstance(text, str):
            return False
        try:
            return _set_clipboard(text)
        except Exception:      # never let a copy button crash the app
            return False

    def open_link(self, url):
        """Open one of the app's own links in the normal browser."""
        allowed = {link for item in core.DOWNLOADS for _text, link in item["links"]}
        allowed.add(self._c.snapshot()["api"]["base"] + "/")
        if url in allowed:
            webbrowser.open(url)


def run():
    import webview

    controller = Controller()
    api = Api(controller)
    webview.settings["ALLOW_DOWNLOADS"] = True      # the chat's "export" saves a file
    window = webview.create_window(
        TITLE, url=resource("ui/index.html"), js_api=api, width=1180, height=760,
        min_size=(940, 600), background_color="#16181d", text_select=True, zoomable=True,
        localization={"global.quitConfirmation": CLOSE_QUESTION})
    api._window = window
    window.events.closed += controller.shutdown
    # Not private, so the chat page keeps its saved chats and API key between runs.
    storage = core.settings_path().parent / "webview"
    try:
        webview.start(
            controller.run_background, gui="edgechromium" if sys.platform == "win32" else "qt",
            private_mode=False, storage_path=str(storage), http_server=True,
            http_port=free_port())
    finally:
        controller.shutdown()


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("--mcp", "mcp"):
        import mcp as mcp_server
        raise SystemExit(mcp_server.main())
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        # Stop the packaged app's DLL folder from affecting llama-server.exe.
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    try:
        run()
    except Exception:
        # A windowed .exe has no console, so save the error and show it.
        text = traceback.format_exc()
        core.write_log("Startup error:\n" + text)
        message = (f"{core.redact(text)[-1200:]}\nSaved in: {core.log_path()}\n\n"
                   "The window needs the Microsoft Edge WebView2 Runtime.")
        if sys.platform == "win32":
            ctypes.windll.user32.MessageBoxW(0, message, "TernDeck could not run", 0x10)
        else:
            print(message, file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
