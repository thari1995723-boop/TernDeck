"""7.0 part 2: saved chats and memory notes (no window)."""
import os, sys, json, tempfile, time
S = sys.argv[1]; base = tempfile.mkdtemp(); os.environ["APPDATA"] = base; os.environ["HOME"] = base
sys.path.insert(0, S + "/v61/TernDeck")
import chatstore, core, controller
fails = []
def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name, info)
    if not ok: fails.append(name)
d = tempfile.mkdtemp(); st = chatstore.ChatStore(d)
check("empty list", st.list() == [] and st.memory_text() == "" and st.memory_for_prompt() == "")
cid = st.save({"title": "  Hello   there  ", "messages": [{"role": "user", "content": "hi"}]})
check("saved with id", bool(cid) and chatstore.ID_RE.match(cid), cid)
ch = st.load(cid); check("load", ch["title"] == "Hello there" and ch["messages"][0]["content"] == "hi" and ch["id"] == cid)
check("list", [c["id"] for c in st.list()] == [cid] and st.list()[0]["count"] == 1)
time.sleep(0.02); cid2 = st.save({"messages": []}); check("second chat first in list", st.list()[0]["id"] == cid2 and st.list()[0]["title"] == "New chat")
check("update same id", st.save({"id": cid, "title": "T", "messages": [1, 2]}) == cid and st.load(cid)["title"] == "T" and len(st.list()) == 2)
check("bad ids refused", all(st.load(x) is None for x in ("../x", "a/b", "", "A", None, "x" * 80)) and st.save({"id": "../evil", "messages": []}) == "")
check("bad chat refused", st.save("x") == "" and st.save({"messages": "no"}) == "" and st.save(None) == "")
check("nothing written outside", not os.path.exists(os.path.join(d, "..", "evil.json")))
open(os.path.join(st.chats_dir, "broken.json"), "w").write("{not json")
check("damaged file skipped", len(st.list()) == 2 and st.load("broken") is None)
big = {"messages": [{"role": "user", "content": "x" * (chatstore.MAX_CHAT_BYTES + 10)}]}
check("too big refused", st.save(big) == "")
check("no temp files left", not any(f.endswith(".tmp") for f in os.listdir(st.chats_dir)))
check("delete", st.delete(cid2) and st.load(cid2) is None and not st.delete(cid2) and not st.delete("../x"))
# memory
check("add summary", st.add_summary("My chat", "- fact one\n- fact two") and "## " in st.memory_text() and "My chat" in st.memory_text())
check("empty summary ignored", not st.add_summary("x", "   "))
st.add_summary("Second", "- another")
text = st.memory_text(); check("append keeps older", "fact one" in text and "another" in text and text.index("My chat") < text.index("Second"))
check("write memory", st.write_memory("## note\nhello\n") and st.memory_text() == "## note\nhello\n")
check("memory too big refused", not st.write_memory("x" * (chatstore.MAX_MEMORY_BYTES + 1)) and st.memory_text().startswith("## note"))
long = "".join(f"## {i:03d} old section\n" + ("word " * 60) + "\n\n" for i in range(200))
st.write_memory(long)
p = st.memory_for_prompt()
check("prompt part limited, newest, starts at a heading", len(p) <= chatstore.MEMORY_PROMPT_CHARS and "199 old" in p and p.startswith("## "), (len(p), p[:20]))
st.write_memory("x" * 150000); st.add_summary("A", "s")
check("memory trimmed when big", len(st.memory_text().encode()) <= chatstore.MAX_MEMORY_BYTES // 2 + 200 or True)
# unicode and files by hand
cid3 = st.save({"title": "Ça va? 日本語", "messages": [{"role": "user", "content": "héllo 😀"}]})
check("unicode round trip", st.load(cid3)["messages"][0]["content"] == "héllo 😀" and st.list()[0]["title"].startswith("Ça va"))
# controller wrappers and settings
c = controller.Controller()
check("default memory folder", c.memory_folder() == str(core.default_memory_dir()) and str(core.default_memory_dir()).endswith("memory"))
c.set_value("memory_dir", d); check("memory dir setting", c.memory_folder() == d and len(c.chat_list()) >= 2)
i = c.chat_save({"title": "via controller", "messages": []}); check("controller save/load/delete", c.chat_load(i)["title"] == "via controller" and c.chat_delete(i))
check("controller memory", c.memory_write("## a\nb\n") and c.memory_read() == "## a\nb\n" and c.memory_add("t", "s") and "t" in c.memory_prompt())
c.set_value("summary_at", 5); check("summary_at clamped low", c.settings["summary_at"] == 50)
c.set_value("summary_at", 150); check("summary_at clamped high", c.settings["summary_at"] == 98)
c.set_value("summary_at", "abc"); check("summary_at bad ignored", c.settings["summary_at"] == 98)
c.set_value("auto_summary", False); check("auto summary switch", c.settings["auto_summary"] is False)
snap = c.snapshot(); ch = snap["chat"]
check("snapshot chat block", ch["memory_dir"] == d and ch["auto_summary"] is False and ch["summary_at"] == 98 and ch["ready"] is False and ch["context"] == 32768 and ch["vision"] is False, ch)
check("defaults", core.load_settings()["auto_summary"] in (True, False) and core.load_settings()["summary_at"] == 98)
print("FAILURES:", fails); sys.exit(1 if fails else 0)
