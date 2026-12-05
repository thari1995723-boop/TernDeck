"""Saved chats and memory notes."""
import os
import time

import chatstore
import core
import controller


def test_chat_round_trip(tmp_path):
    st = chatstore.ChatStore(tmp_path)
    assert st.list() == [] and st.memory_text() == ""
    cid = st.save({"title": "  Hello   there  ", "messages": [{"role": "user", "content": "hi"}]})
    assert cid and chatstore.ID_RE.match(cid)
    ch = st.load(cid)
    assert ch["title"] == "Hello there" and ch["messages"][0]["content"] == "hi"
    assert [c["id"] for c in st.list()] == [cid]
    time.sleep(0.02)
    cid2 = st.save({"messages": []})
    assert st.list()[0]["id"] == cid2
    assert st.save({"id": cid, "title": "T", "messages": [1, 2]}) == cid
    assert all(st.load(x) is None for x in ("../x", "a/b", "", "A", None, "x" * 80))
    assert st.save({"id": "../evil", "messages": []}) == ""
    assert st.save("x") == "" and st.save({"messages": "no"}) == ""
    assert not os.path.exists(os.path.join(tmp_path, "..", "evil.json"))
    (st.chats_dir / "broken.json").write_text("{not json", encoding="utf-8")
    assert len(st.list()) == 2 and st.load("broken") is None
    big = {"messages": [{"role": "user", "content": "x" * (chatstore.MAX_CHAT_BYTES + 10)}]}
    assert st.save(big) == ""
    assert not any(f.name.endswith(".tmp") for f in st.chats_dir.iterdir())
    assert st.delete(cid2) and st.load(cid2) is None and not st.delete(cid2)


def test_memory(tmp_path):
    st = chatstore.ChatStore(tmp_path)
    assert st.add_summary("My chat", "- fact one\n- fact two")
    assert "## " in st.memory_text() and "My chat" in st.memory_text()
    assert not st.add_summary("x", "   ")
    st.add_summary("Second", "- another")
    text = st.memory_text()
    assert "fact one" in text and "another" in text
    assert st.write_memory("## note\nhello\n") and st.memory_text() == "## note\nhello\n"
    assert not st.write_memory("x" * (chatstore.MAX_MEMORY_BYTES + 1))
    long = "".join(f"## {i:03d} old section\n" + ("word " * 60) + "\n\n" for i in range(200))
    st.write_memory(long)
    p = st.memory_for_prompt()
    assert len(p) <= chatstore.MEMORY_PROMPT_CHARS and "199 old" in p and p.startswith("## ")


def test_controller_memory(isolated_home, tmp_path):
    c = controller.Controller()
    assert c.memory_folder() == str(core.default_memory_dir())
    c.set_value("memory_dir", str(tmp_path))
    assert c.memory_folder() == str(tmp_path)
    i = c.chat_save({"title": "via controller", "messages": []})
    assert c.chat_load(i)["title"] == "via controller" and c.chat_delete(i)
    assert c.memory_write("## a\nb\n") and c.memory_read() == "## a\nb\n"
    assert c.memory_add("t", "s") and "t" in c.memory_prompt()
    c.set_value("summary_at", 5)
    assert c.settings["summary_at"] == 50
    c.set_value("summary_at", 150)
    assert c.settings["summary_at"] == 98
    snap = c.snapshot()
    assert snap["chat"]["memory_dir"] == str(tmp_path)
    assert snap["chat"]["ready"] is False
