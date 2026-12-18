#!/usr/bin/env python3
"""Tiny 1997-style Google server. Standard library only.
Run:  python3 server.py [port]      then open http://localhost:8000
Edit index.json to change what can be found."""
import json, os, sys, time, html, mimetypes, math
import urllib.request, urllib.error
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import urllib.parse
from urllib.parse import urlparse, parse_qs, quote
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler

ROOT = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(ROOT, "static")

# --- Google Custom Search JSON API (legacy/optional) ------------------------
API_KEY = os.environ.get("GOOGLE_API_KEY", "").strip()
CX = os.environ.get("GOOGLE_CX", "").strip()
USE_GOOGLE = bool(API_KEY and CX)

# --- Serper API (primary external search backend) ------------------------
SERPER_API_KEY = os.environ.get("SERPER_API_KEY", "f6fdaa1ab1384cda61323b23380576119fbb5ff9").strip()
USE_SERPER = bool(SERPER_API_KEY)
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
port = int(os.environ.get("PORT", 10000))
server = ThreadingHTTPServer(("0.0.0.0", port), YourHandler)  # swap in your handler class
server.serve_forever()
_cache = {}

class SearchError(Exception):
    pass

def _dedupe_hosts(items):
    seen, out = set(), []
    for d in items:
        host = d["url"].split("//")[-1].split("/")[0]
        if host not in seen:
            seen.add(host)
            out.append(d)
    return out

def serper_search(term, scope, num, cluster):
    q = term + (" site:stanford.edu" if scope == "stanford" else "")
    num = max(1, min(num, 100))
    key = ("serper", q, num)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 600:
        items = list(hit[1][1])
        if cluster == "2":
            items = _dedupe_hosts(items)
        return len(items), items

    payload = json.dumps({"q": q, "num": num}).encode("utf-8")
    req = urllib.request.Request(
        "https://google.serper.dev/search",
        data=payload,
        method="POST",
        headers={
            "X-API-KEY": SERPER_API_KEY,
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.load(r)
    except urllib.error.HTTPError as ex:
        body = ex.read().decode("utf-8", errors="replace")
        raise SearchError(f"Serper API error {ex.code}: {body}")
    except Exception as ex:
        raise SearchError(f"Could not reach Serper: {ex}")

    items = []
    for it in data.get("organic", [])[:num]:
        items.append({
            "title": it.get("title", ""),
            "url": it.get("link", ""),
            "snippet": (it.get("snippet", "") or "").replace("\n", " "),
            "size_k": None,
            "rank": None,
        })

    _cache[key] = (time.time(), (len(items), list(items)))
    if cluster == "2":
        items = _dedupe_hosts(items)
    return len(items), items

def google_search(term, scope, num, cluster):
    q = term + (" site:stanford.edu" if scope == "stanford" else "")
    num = min(num, 100)
    key = ("google", q, num)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    items, total = [], 0
    for page_no in range(math.ceil(num / 10)):
        start = page_no * 10 + 1
        url = ("https://www.googleapis.com/customsearch/v1?" +
               urllib.parse.urlencode({"key": API_KEY, "cx": CX, "q": q,
                                       "num": min(10, num - page_no * 10), "start": start}))
        try:
            with urllib.request.urlopen(url, timeout=10) as r:
                data = json.load(r)
        except urllib.error.HTTPError as ex:
            try: msg = json.load(ex)["error"]["message"]
            except Exception: msg = ex.reason
            raise SearchError(f"Google API error {ex.code}: {msg}")
        except Exception as ex:
            raise SearchError(f"Could not reach Google: {ex}")
        total = int(data.get("searchInformation", {}).get("totalResults", 0) or 0)
        batch = data.get("items", [])
        for it in batch:
            items.append({"title": it.get("title", ""), "url": it.get("link", ""),
                          "snippet": (it.get("snippet", "") or "").replace("\n", " "),
                          "size_k": None, "rank": None})
        if len(batch) < 10:
            break
    if cluster == "2":
        items = _dedupe_hosts(items)
    result = (max(total, len(items)), items)
    _cache[key] = (time.time(), result)
    return result

def load_index():
    with open(os.path.join(ROOT, "index.json"), encoding="utf-8") as f:
        return json.load(f)

def read(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()

def page(title, body):
    return ('<!DOCTYPE html PUBLIC "-//IETF//DTD HTML//EN"><html><head>'
            '<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{html.escape(title)}</title><link rel="stylesheet" href="/static/style.css">'
            f'</head><body>{body}</body></html>')

def search(term, scope, num, cluster):
    words = term.lower().split()
    hits = []
    for d in load_index():
        if scope == "stanford" and "stanford.edu" not in d["url"]:
            continue
        hay = f'{d["title"]} {d["url"]} {d["snippet"]}'.lower()
        if not words or any(w not in hay for w in words):
            continue
        score = sum(3 if w in d["title"].lower() else 1 for w in words) * 10 + d["rank"]
        hits.append((score, d))
    hits.sort(key=lambda x: -x[0])
    hits = [d for _, d in hits]
    if cluster == "2":
        hits = _dedupe_hosts(hits)
    return hits, hits[:num]

def resolve_results(term, scope, num, cluster):
    source, error, total = "local", None, None
    if USE_SERPER and term:
        try:
            total, shown = serper_search(term, scope, num, cluster)
            return shown, shown, total, "serper", None
        except SearchError as ex:
            error = str(ex)
    if USE_GOOGLE and term:
        try:
            total, shown = google_search(term, scope, num, cluster)
            return shown, shown, total, "google", None
        except SearchError as ex:
            error = str(ex)
    allhits, shown = search(term, scope, num, cluster)
    return allhits, shown, len(allhits), source, error

def results_page(q):
    term = q.get("searchterm", [""])[0].strip()
    scope = "stanford" if q.get("scope", ["web"])[0] == "stanford" else "web"
    try: num = max(1, min(5000, int(q.get("num", ["10"])[0])))
    except ValueError: num = 10
    cluster = q.get("cluster", ["1"])[0]
    t0 = time.time()
    allhits, shown, total, source, error = resolve_results(term, scope, num, cluster)
    secs = time.time() - t0 + 0.01
    e = html.escape
    sel = lambda cur, v: " selected" if str(cur) == v else ""
    form = f'''<table style="border:none;width:100%"><tbody><tr>
<td style="text-align:left;width:160px"><a href="/"><img src="/static/google.svg" width="150" alt="Google!"></a></td>
<td style="text-align:left"><form method="GET" action="/search">
<input type="hidden" name="scope" value="{scope}">
<input type="text" name="searchterm" value="{e(term, quote=True)}" size="41"> <input type="submit" value=" Search"><br>
<select name="num">{"".join(f'<option{sel(num, v)}>{v}</option>' for v in ["10","30","100","1000","5000"])}</select> results&nbsp;
<select name="cluster"><option value="0"{sel(cluster,"0")}>clustering off</option><option value="1"{sel(cluster,"1")}>clustering on</option><option value="2"{sel(cluster,"2")}>one per server</option></select>
</form></td></tr></tbody></table>'''
    where = "Stanford" if scope == "stanford" else "the Web"
    bar = f'<div class="bar">Searched <b>{where}</b> for <b>{e(term) or "(nothing)"}</b>. '
    if allhits: bar += f'Results 1-{len(shown)} of {"about " if source in ("google", "serper") else ""}{total:,}. '
    bar += f'({secs:.2f} seconds)</div>'
    if not allhits:
        alt = (f' or <a href="/search?scope=web&searchterm={quote(term)}&num={num}&cluster={e(cluster)}">search the web</a> instead'
               if scope == "stanford" else "")
        listing = f"<p>No documents match your query. Try fewer or different words{alt}.</p>"
    else:
        listing = "".join(
            f'<div class="hit"><span class="t">{i}. <a href="{e(d["url"], quote=True)}">{e(d["title"])}</a></span><br>'
            f'<div class="s">{e(d["snippet"])}</div>'
            f'<span class="u">{e(d["url"])}' + (f' ({d["size_k"]}k) &nbsp; PageRank: {d["rank"]}/10' if d["rank"] is not None else '') + '</span></div>'
            for i, d in enumerate(shown, 1))
    if source == "serper":
        note = '<div class="note">Results from the Serper search API.</div>'
    elif source == "google":
        note = '<div class="note">Results from the Google Custom Search JSON API.</div>'
    else:
        note = ('<div class="note">Results come from index.json on this server, a small sample index of '
                'mid-1990s sites, not a real crawl.' +
                (' (Set SERPER_API_KEY for live web results.)' if not (USE_SERPER or USE_GOOGLE) else '') + '</div>')
    errbar = (f'<div class="bar" style="background:#ffd0d0"><b>{e(error)}</b><br>'
              'Showing the local sample index instead.</div>') if error else ""
    return page(f"Google Search: {term}", form + errbar + bar + listing + '<p><a href="/">&laquo; Back to Google home</a></p>' + note)

class H(BaseHTTPRequestHandler):
    def send(self, code, ctype, body):
        if isinstance(body, str): body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            self.send(200, "text/html; charset=utf-8", page("Google Search Engine", read("home.html")))
        elif u.path == "/search":
            self.send(200, "text/html; charset=utf-8", results_page(q))
        elif u.path == "/api/search":
            term = q.get("searchterm", [""])[0].strip()
            scope = "stanford" if q.get("scope", ["web"])[0] == "stanford" else "web"
            try: num = max(1, min(100, int(q.get("num", ["10"])[0])))
            except ValueError: num = 10
            cluster = q.get("cluster", ["1"])[0]
            _, shown, _, _, _ = resolve_results(term, scope, num, cluster)
            self.send(200, "application/json", json.dumps(shown, indent=2))
        elif u.path.startswith("/static/"):
            name = os.path.basename(u.path)
            fp = os.path.join(STATIC, name)
            if os.path.isfile(fp):
                ctype = mimetypes.guess_type(fp)[0] or "application/octet-stream"
                with open(fp, "rb") as f: self.send(200, ctype, f.read())
            else:
                self.send(404, "text/plain", "Not found")
        else:
            self.send(404, "text/html; charset=utf-8", page("404", "<h1>404 Not Found</h1><p><a href='/'>Google home</a></p>"))

    def log_message(self, fmt, *a):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % a))

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    backend = "Serper API" if USE_SERPER else ("Google Custom Search API" if USE_GOOGLE else "local index.json")
    print(f"Google (1997) running at http://localhost:{port}  (Ctrl+C to stop)")
    print("Search backend:", backend)
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
