"""T3 projects: list, chats path, missing folder vanishes, never deletes disk."""
import json
from pathlib import Path

import core
import controller


def test_live_projects_drops_missing(tmp_path):
    alive = tmp_path / "alive"
    alive.mkdir()
    gone = tmp_path / "gone"
    gone.mkdir()
    items = [
        {"id": "a1", "name": "Alive", "folder": str(alive)},
        {"id": "g1", "name": "Gone", "folder": str(gone)},
    ]
    gone.rmdir()
    out = core.live_projects(items)
    assert len(out) == 1 and out[0]["name"] == "Alive"
    assert alive.is_dir()


def test_add_remove_project_keeps_folder(isolated_home, tmp_path):
    proj = tmp_path / "MyCode"
    proj.mkdir()
    marker = proj / "keep.txt"
    marker.write_text("stay", encoding="utf-8")
    c = controller.Controller()
    info = c.add_project(str(proj))
    assert len(info["projects"]) == 1
    assert info["active"] == info["projects"][0]["id"]
    store_dir = core.project_store_dir(str(proj))
    assert store_dir.is_dir()
    cid = c.chat_save({"title": "proj chat", "messages": [{"role": "user", "content": "hi"}]})
    assert cid
    chat_file = store_dir / "chats" / f"{cid}.json"
    assert chat_file.is_file()
    # General chats stay in memory folder
    c.set_value("active_project", "")
    gid = c.chat_save({"title": "old general", "messages": [{"role": "user", "content": "g"}]})
    assert (Path(c.memory_folder()) / "chats" / f"{gid}.json").is_file()
    assert chat_file.is_file()  # project chat untouched
    # remove from list only
    pid = info["projects"][0]["id"]
    c.set_value("active_project", pid)
    c.remove_project(pid)
    assert c.projects_info()["projects"] == []
    assert proj.is_dir() and marker.read_text(encoding="utf-8") == "stay"
    assert chat_file.is_file()


def test_missing_folder_vanishes_on_refresh(isolated_home, tmp_path):
    proj = tmp_path / "tempproj"
    proj.mkdir()
    c = controller.Controller()
    info = c.add_project(str(proj))
    assert info["projects"]
    # Simulate deleted folder (remove tree but leave settings)
    for child in proj.rglob("*"):
        if child.is_file():
            child.unlink()
    for child in sorted(proj.rglob("*"), reverse=True):
        if child.is_dir():
            child.rmdir()
    proj.rmdir()
    info = c.projects_info()
    assert info["projects"] == []
    assert info["active"] == ""


def test_effective_folder_uses_project(isolated_home, tmp_path):
    proj = tmp_path / "p"
    proj.mkdir()
    c = controller.Controller()
    c.set_value("agent_folder", str(tmp_path / "fallback"))
    (tmp_path / "fallback").mkdir()
    assert c.effective_agent_folder() == str((tmp_path / "fallback").resolve()) or c.effective_agent_folder().endswith("fallback")
    c.add_project(str(proj))
    assert Path(c.effective_agent_folder()).resolve() == proj.resolve()
    schemas = c.tool_schemas()
    names = [s["function"]["name"] for s in schemas]
    assert "list_files" in names and "web_search" in names


def test_settings_persist_projects(isolated_home, tmp_path):
    proj = tmp_path / "saved"
    proj.mkdir()
    c = controller.Controller()
    assert not c.demo
    c.add_project(str(proj))
    path = core.settings_path()
    assert path.is_file()
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["projects"] and raw["active_project"]
