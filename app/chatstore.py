"""Saved chats and the memory notes of TernDeck chat.

Everything is plain files in the memory folder, so you can read and back them up:
    <memory folder>/memory.md            notes and summaries (you may edit it)
    <memory folder>/chats/<id>.json      one file per chat
"""
import json
import os
import re
import time
from pathlib import Path

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
MAX_CHAT_BYTES = 25 * 1024 * 1024     # a chat with many pictures can be big
MAX_MEMORY_BYTES = 400 * 1024
MEMORY_PROMPT_CHARS = 6000            # how much of memory.md goes to the model (the newest part)


def new_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-" + os.urandom(2).hex()


def _clean_title(text: str) -> str:
    text = " ".join(str(text or "").split())
    return (text[:57] + "...") if len(text) > 60 else (text or "New chat")


class ChatStore:
    def __init__(self, folder):
        self.folder = Path(folder)

    @property
    def chats_dir(self) -> Path:
        return self.folder / "chats"

    @property
    def memory_file(self) -> Path:
        return self.folder / "memory.md"

    def _path(self, chat_id: str):
        if not isinstance(chat_id, str) or not ID_RE.match(chat_id):
            return None
        return self.chats_dir / (chat_id + ".json")

    # ---------- chats ----------
    def list(self) -> list:
        found = []
        try:
            files = list(self.chats_dir.glob("*.json"))
        except OSError:
            return []
        for f in files:
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                found.append({"id": f.stem, "title": _clean_title(data.get("title")),
                              "updated": float(data.get("updated", f.stat().st_mtime)),
                              "count": len(data.get("messages", []))})
            except (OSError, ValueError, AttributeError, TypeError):
                continue           # a damaged file never breaks the list
        return sorted(found, key=lambda c: c["updated"], reverse=True)

    def load(self, chat_id: str):
        path = self._path(chat_id)
        if path is None:
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def save(self, chat) -> str:
        """Save a chat (a dict) and return its id, or '' if it could not be saved."""
        if not isinstance(chat, dict) or not isinstance(chat.get("messages"), list):
            return ""
        chat_id = chat.get("id") or new_id()
        path = self._path(chat_id)
        if path is None:
            return ""
        clean = {"id": chat_id, "title": _clean_title(chat.get("title")),
                 "updated": time.time(), "created": chat.get("created") or time.time(),
                 "summary": str(chat.get("summary") or "")[:20000],
                 "summary_upto": int(chat.get("summary_upto") or 0),
                 "mode": "research" if chat.get("mode") == "research" else "",
                 "project": str(chat.get("project") or "")[:48],
                 "messages": chat["messages"]}
        try:
            text = json.dumps(clean, ensure_ascii=False)
            if len(text.encode("utf-8")) > MAX_CHAT_BYTES:
                return ""
            self.chats_dir.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(".tmp")
            temp.write_text(text, encoding="utf-8")
            os.replace(temp, path)
        except (OSError, TypeError, ValueError):
            return ""
        return chat_id

    def delete(self, chat_id: str) -> bool:
        path = self._path(chat_id)
        try:
            if path is not None and path.is_file():
                path.unlink()
                return True
        except OSError:
            pass
        return False

    # ---------- memory notes ----------
    def memory_text(self) -> str:
        try:
            return self.memory_file.read_text(encoding="utf-8")
        except (OSError, ValueError):
            return ""

    def memory_for_prompt(self) -> str:
        """The newest part of memory.md that goes into the model's first message."""
        text = self.memory_text().strip()
        if len(text) <= MEMORY_PROMPT_CHARS:
            return text
        cut = text[-MEMORY_PROMPT_CHARS:]
        first_heading = cut.find("\n## ")
        return cut[first_heading + 1:] if first_heading >= 0 else cut

    def write_memory(self, text: str) -> bool:
        text = str(text or "")
        if len(text.encode("utf-8")) > MAX_MEMORY_BYTES:
            return False
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            temp = self.memory_file.with_suffix(".tmp")
            temp.write_text(text, encoding="utf-8")
            os.replace(temp, self.memory_file)
        except OSError:
            return False
        return True

    def add_summary(self, title: str, summary: str) -> bool:
        """Append a summary of a chat to memory.md. The oldest notes are dropped if it grows too big."""
        summary = str(summary or "").strip()
        if not summary:
            return False
        block = f"## {time.strftime('%Y-%m-%d %H:%M')} - {_clean_title(title)}\n{summary}\n"
        text = (self.memory_text().rstrip() + "\n\n" + block).lstrip()
        while len(text.encode("utf-8")) > MAX_MEMORY_BYTES // 2 and "\n## " in text[3:]:
            text = text[text.find("\n## ", 3) + 1:]      # drop the oldest section
        return self.write_memory(text)
