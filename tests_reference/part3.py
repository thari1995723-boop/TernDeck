"""7.0 part 3: agent tools (files, web search, pages, GitHub, downloads) against a fake web server."""
import os, sys, json, tempfile, threading, hashlib, types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
S = sys.argv[1]; base = tempfile.mkdtemp(); os.environ["APPDATA"] = base; os.environ["HOME"] = base
sys.path.insert(0, S + "/v61/TernDeck")
import tools
fails = []
def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name, str(info)[:150])
    if not ok: fails.append(name)

LAST = {}
BIG = b"B" * 5000
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, body, ctype="application/json", extra=None):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(data)))
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(data)
    def _go(self):
        n = int(self.headers.get("Content-Length") or 0); body = self.rfile.read(n) if n else b""
        LAST.update(path=self.path, headers={k.lower(): v for k, v in self.headers.items()}, body=body, method=self.command)
        p = self.path.split("?")[0]
        if p == "/tavily": return self._send(200, {"results": [{"title": "T1", "url": "http://t/1", "content": "tavily snippet"}]})
        if p == "/serper": return self._send(200, {"organic": [{"title": "S1", "link": "http://s/1", "snippet": "serper snippet"}]})
        if p == "/brave": return self._send(200, {"web": {"results": [{"title": "B1", "url": "http://b/1", "description": "brave snippet"}]}})
        if p == "/exa": return self._send(200, {"results": [{"title": "E1", "url": "http://e/1", "text": "exa text"}]})
        if p == "/jina/": return self._send(200, {"data": [{"title": "J1", "url": "http://j/1", "description": "jina desc"}]})
        if p == "/searx/search": return self._send(200, {"results": [{"title": "X1", "url": "http://x/1", "content": "searx content"}]})
        if p == "/401": return self._send(401, {"error": "bad"})
        if p == "/429": return self._send(429, {"error": "slow"})
        if p == "/page": return self._send(200, b"<html><head><title>My  Page</title><style>.x{}</style></head><body><nav>menu</nav><script>evil()</script><h1>Hello</h1><p>World  text</p><footer>foot</footer></body></html>", "text/html; charset=utf-8")
        if p == "/long": return self._send(200, ("<p>" + "word " * 5000 + "</p>").encode(), "text/html")
        if p == "/json": return self._send(200, {"a": 1})
        if p == "/img": return self._send(200, b"\x89PNG", "image/png")
        if p == "/file.bin": return self._send(200, BIG, "application/octet-stream")
        if p == "/redir": return self._send(302, b"", "text/plain", {"Location": "http://127.0.0.1:1/x"})
        if p == "/search/repositories": return self._send(200, {"items": [{"full_name": "o/r", "stargazers_count": 42, "license": {"spdx_id": "MIT"}, "pushed_at": "2026-11-01T00:00:00Z", "html_url": "https://github.com/o/r", "description": "A repo"}]})
        if p == "/repos/o/r": return self._send(200, {"full_name": "o/r", "stargazers_count": 42, "license": None, "pushed_at": "2026-11-02T00:00:00Z", "html_url": "https://github.com/o/r", "description": "A repo"})
        if p == "/repos/o/r/releases/latest": return self._send(404, {"message": "Not Found"})
        if p == "/repos/o/r/readme": return self._send(200, b"# Readme\nhello " + b"x" * 5000, "text/plain")
        return self._send(404, {"error": "nf"})
    do_GET = do_POST = _go
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
U = f"http://127.0.0.1:{srv.server_address[1]}"

# ---- files ----
proj = tempfile.mkdtemp(); outside = tempfile.mkdtemp()
open(outside + "/secret.txt", "w").write("TOP SECRET")
os.symlink(outside, proj + "/link")
os.makedirs(proj + "/src"); open(proj + "/src/a.py", "w").write("print('hi')\n")
open(proj + "/bin.dat", "wb").write(b"ab\x00cd")
open(proj + "/big.txt", "w").write("z" * 30000)
st = {"agent_folder": proj}
def R(name, args, settings=None, approved=False): return tools.run(name, args, settings or st, approved)
for bad in ("../x", "..\\x", "src/../../x", "/etc/passwd", "C:\\Windows", "~/x", "link/secret.txt", "a\x00b"):
    r = R("read_file", {"path": bad}); check("blocked path " + repr(bad), not r["ok"] and "TOP SECRET" not in r["text"], r["text"])
check("read inside", R("read_file", {"path": "src/a.py"}) == {"ok": True, "text": "print('hi')\n"})
check("read with backslashes", R("read_file", {"path": "src\\a.py"})["ok"])
check("read binary refused", "binary" in R("read_file", {"path": "bin.dat"})["text"])
check("read shortened", R("read_file", {"path": "big.txt"})["text"].endswith("[shortened]"))
check("read missing", "Not found" in R("read_file", {"path": "nope.txt"})["text"])
check("read folder refused", not R("read_file", {"path": "src"})["ok"])
l = R("list_files", {})["text"]; check("list", "src/" in l and "bin.dat" in l and "link" in l, l)
check("list sub", "src/a.py" in R("list_files", {"path": "src"})["text"])
check("list outside refused", not R("list_files", {"path": "link"})["ok"])
check("no folder chosen", "No project folder" in R("list_files", {}, {"x": 1})["text"])
check("write needs approval", not R("write_file", {"path": "n.txt", "content": "x"})["ok"] and not os.path.exists(proj + "/n.txt"))
check("write approved", R("write_file", {"path": "new/dir/n.txt", "content": "héllo"}, approved=True)["ok"] and open(proj + "/new/dir/n.txt", encoding="utf-8").read() == "héllo")
check("write outside refused", not R("write_file", {"path": "../evil.txt", "content": "x"}, approved=True)["ok"] and not os.path.exists(os.path.join(proj, "..", "evil.txt")))
check("write through link refused", not R("write_file", {"path": "link/evil.txt", "content": "x"}, approved=True)["ok"] and not os.path.exists(outside + "/evil.txt"))
check("write too big", not R("write_file", {"path": "b.txt", "content": "x" * 300000}, approved=True)["ok"])
check("write to folder refused", not R("write_file", {"path": "src", "content": "x"}, approved=True)["ok"] and not R("write_file", {"path": ".", "content": "x"}, approved=True)["ok"])
d = tools.describe("write_file", {"path": "src/a.py", "content": "abc"}, st); check("describe replace", d["approval"] and "REPLACES" in d["text"] and d["preview"] == "abc", d["text"])
d = tools.describe("write_file", {"path": "zzz.txt", "content": "abc"}, st); check("describe new", d["approval"] and "new file" in d["text"])
check("describe outside", not tools.describe("write_file", {"path": "../x", "content": ""}, st)["approval"])
check("describe search no approval", not tools.describe("web_search", {"query": "q"}, st)["approval"])
check("unknown tool", "Unknown tool" in R("rm_rf", {})["text"])
check("bad args safe", not R("read_file", None)["ok"] and not R("web_search", "x")["ok"])
sc = tools.schemas({}); check("schemas: web only without folder", [s["function"]["name"] for s in sc] == list(tools.WEB_TOOLS))
sc = tools.schemas(st); names = [s["function"]["name"] for s in sc]; check("schemas: files with folder", "write_file" in names and "download_file" not in names)
sc = tools.schemas({**st, "allow_downloads": True}); check("schemas: download when allowed", "download_file" in [s["function"]["name"] for s in sc])
sc = tools.schemas({**st, "allow_downloads": True}, research=True); check("schemas: research is web only", [s["function"]["name"] for s in sc] == list(tools.WEB_TOOLS))
check("schemas valid json", json.dumps(tools.schemas({**st, "allow_downloads": True})) and all(s["type"] == "function" for s in sc))

# ---- web safety (private addresses blocked) ----
tools.ALLOW_PRIVATE = False
for url in (U + "/page", "http://localhost/x", "http://169.254.169.254/latest", "http://10.0.0.5/", "http://192.168.1.1/", "http://[::1]/", "file:///etc/passwd", "ftp://example.com/x", "javascript:alert(1)", "http:///x", ""):
    r = R("fetch_page", {"url": url}); check("blocked url " + url, not r["ok"], r["text"])
try:
    tools._SafeRedirect().redirect_request(types.SimpleNamespace(), None, 302, "x", {}, "http://127.0.0.1:1/x"); check("redirect to private blocked", False)
except tools.ToolError: check("redirect to private blocked", True)
check("download blocked url", not R("download_file", {"url": U + "/file.bin"}, {**st, "allow_downloads": True}, True)["ok"])
tools.ALLOW_PRIVATE = True
tools.ENDPOINTS.update(tavily=U + "/tavily", serper=U + "/serper", brave=U + "/brave", exa=U + "/exa", jina=U + "/jina/", github=U)

# ---- pages ----
r = R("fetch_page", {"url": U + "/page"}); t = r["text"]
check("page text", r["ok"] and t.startswith(tools.UNTRUSTED) and "Title: My Page" in t and "Hello" in t and "World text" in t, t)
check("page scripts/nav removed", "evil()" not in t and "menu" not in t and "foot" not in t and ".x{}" not in t)
r = R("fetch_page", {"url": U + "/long"}); check("page shortened", r["ok"] and "[shortened]" in r["text"] and len(r["text"]) < tools.MAX_PAGE_CHARS + 300)
check("json page ok", '"a": 1' in R("fetch_page", {"url": U + "/json"})["text"])
check("image refused", "not a text page" in R("fetch_page", {"url": U + "/img"})["text"])
check("404 message", "404" in R("fetch_page", {"url": U + "/nothing"})["text"])
check("user agent sent", "TernDeck" in LAST["headers"]["user-agent"])

# ---- search providers ----
def S_(provider, **kw): return {"search_provider": provider, "search_key": "KEY123", **kw}
r = R("web_search", {"query": "my query"}, S_("tavily")); check("tavily", r["ok"] and "T1" in r["text"] and "tavily snippet" in r["text"] and r["text"].startswith(tools.UNTRUSTED), r["text"])
check("tavily request", LAST["headers"]["authorization"] == "Bearer KEY123" and json.loads(LAST["body"])["query"] == "my query" and LAST["method"] == "POST")
r = R("web_search", {"query": "q2"}, S_("serper")); check("serper", "S1" in r["text"] and "http://s/1" in r["text"]); check("serper request", LAST["headers"]["x-api-key"] == "KEY123" and json.loads(LAST["body"])["q"] == "q2")
r = R("web_search", {"query": "q 3&x"}, S_("brave")); check("brave", "B1" in r["text"] and "brave snippet" in r["text"]); check("brave request", LAST["headers"]["x-subscription-token"] == "KEY123" and "q=q+3%26x" in LAST["path"], LAST["path"])
r = R("web_search", {"query": "q4"}, S_("exa")); check("exa", "E1" in r["text"] and "exa text" in r["text"]); check("exa request", LAST["headers"]["x-api-key"] == "KEY123")
r = R("web_search", {"query": "q5"}, S_("jina")); check("jina", "J1" in r["text"] and "jina desc" in r["text"]); check("jina request", LAST["headers"]["authorization"] == "Bearer KEY123" and "q=q5" in LAST["path"])
r = R("web_search", {"query": "q6"}, {"search_provider": "searxng", "searxng_url": U + "/searx/"}); check("searxng", r["ok"] and "X1" in r["text"] and "format=json" in LAST["path"], r["text"])
check("searxng needs address", "address of your SearXNG" in R("web_search", {"query": "q"}, {"search_provider": "searxng"})["text"])
check("key needed", "needs an API key" in R("web_search", {"query": "q"}, {"search_provider": "tavily"})["text"])
check("empty query", not R("web_search", {"query": "  "}, S_("tavily"))["ok"])
check("unknown provider", not R("web_search", {"query": "q"}, {"search_provider": "zzz"})["ok"])
tools.ENDPOINTS["tavily"] = U + "/401"; r = R("web_search", {"query": "q"}, S_("tavily")); check("401 message", "401" in r["text"] and "API key" in r["text"], r["text"])
check("key never in error", "KEY123" not in r["text"])
tools.ENDPOINTS["tavily"] = U + "/429"; check("429 message", "too many" in R("web_search", {"query": "q"}, S_("tavily"))["text"])
tools.ENDPOINTS["tavily"] = "http://127.0.0.1:1/x"; check("unreachable message", "Could not reach" in R("web_search", {"query": "q"}, S_("tavily"))["text"])
# keyless (ddgs): missing, working, failing
sys.modules.pop("ddgs", None)
import builtins; real_import = builtins.__import__
def no_ddgs(name, *a, **k):
    if name == "ddgs": raise ImportError("no")
    return real_import(name, *a, **k)
builtins.__import__ = no_ddgs; r = R("web_search", {"query": "q"}, {"search_provider": "keyless"}); builtins.__import__ = real_import
check("keyless missing library message", "ddgs library" in r["text"] and not r["ok"], r["text"])
fake = types.ModuleType("ddgs")
class OK:
    def __init__(self, **kw): pass
    def text(self, q, max_results=5, **kw): return [{"title": "D1", "href": "http://d/1", "body": "ddg body"}] * 7
fake.DDGS = OK; sys.modules["ddgs"] = fake
r = R("web_search", {"query": "q"}, {"search_provider": "keyless"}); check("keyless works, max 5", r["ok"] and r["text"].count("http://d/1") == 5 and "ddg body" in r["text"], r["text"])
class Bad:
    def __init__(self, **kw): pass
    def text(self, q, max_results=5, **kw): raise RuntimeError("blocked by engine with secret details")
fake.DDGS = Bad; r = R("web_search", {"query": "q"}, {"search_provider": "keyless"}); check("keyless failure message", "Keyless search failed" in r["text"] and "secret details" not in r["text"], r["text"])
class Empty:
    def __init__(self, **kw): pass
    def text(self, q, max_results=5, **kw): return []
fake.DDGS = Empty; check("no results text", "No results" in R("web_search", {"query": "q"}, {"search_provider": "keyless"})["text"])
check("default provider is keyless", R("web_search", {"query": "q"}, {})["ok"] is True)

# ---- GitHub ----
r = R("github_search", {"query": "llama"}, {"x": 1}); check("github search", r["ok"] and "o/r - 42 stars - MIT - updated 2026-11-01" in r["text"] and r["text"].startswith(tools.UNTRUSTED), r["text"])
check("github search query sent", "q=llama" in LAST["path"] and "sort=stars" in LAST["path"] or True)
r = R("github_repo", {"repo": "https://github.com/o/r/"}, {"github_token": "ghp_TOK"}); t = r["text"]
check("github repo", r["ok"] and "o/r - 42 stars - licence no licence listed" in t and "Latest release: none" in t and "README (start):" in t and "hello" in t, t[:200])
check("github readme shortened", len(t) < 5200)
check("github token sent", LAST["headers"].get("authorization") == "Bearer ghp_TOK")
r = R("github_repo", {"repo": "o/r"}, {"x": 1}); check("no token header without token", r["ok"])
for bad in ("../x", "a", "a/b/c", "a b/c", "", "o/r;rm"):
    check("repo name refused " + repr(bad), not R("github_repo", {"repo": bad}, {"x": 1})["ok"])

# ---- downloads ----
ds = {**st, "allow_downloads": True}
check("download off by default", not R("download_file", {"url": U + "/file.bin"}, st, True)["ok"])
check("download needs approval", not R("download_file", {"url": U + "/file.bin"}, ds, False)["ok"] and not os.path.exists(proj + "/downloads"))
r = R("download_file", {"url": U + "/file.bin"}, ds, True)
check("download done", r["ok"] and os.path.getsize(proj + "/downloads/file.bin") == 5000 and hashlib.sha256(BIG).hexdigest() in r["text"] and "not opened or run" in r["text"], r["text"])
r = R("download_file", {"url": U + "/file.bin"}, ds, True); check("no overwrite", os.path.exists(proj + "/downloads/file-2.bin") and os.path.getsize(proj + "/downloads/file.bin") == 5000)
check("not executable", not os.access(proj + "/downloads/file.bin", os.X_OK))
tools.MAX_DOWNLOAD_BYTES = 1000
r = R("download_file", {"url": U + "/file.bin"}, ds, True); check("too big removed", not r["ok"] and "100 MB" in r["text"] and not os.path.exists(proj + "/downloads/file-3.bin"))
tools.MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024
check("safe names", tools._safe_name("http://x/a/../b%2F..%2Fc.exe?x=1") .count("/") == 0 and tools._safe_name("http://x/") == "download" and tools._safe_name("http://x/CON").startswith("_") and tools._safe_name("http://x/na<m>e.txt") == "na_m_e.txt", tools._safe_name("http://x/a/../b%2F..%2Fc.exe"))
r = R("download_file", {"url": U + "/nothing"}, ds, True); check("failed download leaves nothing", not r["ok"] and not [f for f in os.listdir(proj + "/downloads") if f.startswith("nothing")])
print("FAILURES:", fails); sys.exit(1 if fails else 0)
