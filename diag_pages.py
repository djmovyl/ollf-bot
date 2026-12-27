# -*- coding: utf-8 -*-
"""diag_pages.py v2 — сначала щуп Firecrawl (перебор вариантов
эндпоинта и заголовков), затем сбор страниц работающим вариантом.

Запуск:  python diag_pages.py"""

import io
import json
import os
import sys
import urllib.request
import urllib.error
import urllib.parse

MATCH_URL = os.environ.get(
    "DIAG_MATCH_URL", "https://ollf.ru/match/5905532")
TABLES_URL = "https://ollf.ru/tournament/1067343/tables"
APP_OUR = ("https://ollf.ru/tournament/1067343/teams/"
           "application?team_id=1381365")
APP_RIVAL = ("https://ollf.ru/tournament/1067343/teams/"
             "application?team_id=1055645")

OUT = "diag"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
summary = []
FC_WORKING = None  # индекс рабочего варианта


def get_key():
    for name in ("FIRECRAWL_API_KEY", "FIRECRAWL_KEY",
                 "FIRECRAWL_TOKEN"):
        v = os.environ.get(name)
        if v:
            return v
    return ""


def http_get(url, headers=None, timeout=45):
    h = {"User-Agent": UA}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read() if e.fp else b""
    except Exception as e:
        return -1, str(e).encode()


def save(name, data):
    if not os.path.exists(OUT):
        os.makedirs(OUT)
    with io.open(os.path.join(OUT, name), "wb") as f:
        f.write(data if isinstance(data, bytes)
                else data.encode("utf-8"))
    summary.append((name, len(data) if data else 0))


# ================= щуп Firecrawl =================
FC_VARIANTS = [
    ("v1 + x-api-key + formats",
     "https://api.firecrawl.dev/v1/scrape",
     lambda k: {"x-api-key": k, "Content-Type": "application/json"},
     lambda: {"url": MATCH_URL,
              "formats": ["markdown", "rawHtml"]}),
    ("v1 + Authorization Bearer + formats",
     "https://api.firecrawl.dev/v1/scrape",
     lambda k: {"Authorization": "Bearer " + k,
                "Content-Type": "application/json"},
     lambda: {"url": MATCH_URL,
              "formats": ["markdown", "rawHtml"]}),
    ("v2 + x-api-key + formats",
     "https://api.firecrawl.dev/v2/scrape",
     lambda k: {"x-api-key": k, "Content-Type": "application/json"},
     lambda: {"url": MATCH_URL,
              "formats": ["markdown", "rawHtml"]}),
    ("v1 + x-api-key, без formats",
     "https://api.firecrawl.dev/v1/scrape",
     lambda k: {"x-api-key": k, "Content-Type": "application/json"},
     lambda: {"url": MATCH_URL}),
    ("v0 (legacy) + Authorization Bearer",
     "https://api.firecrawl.dev/v0/scrape",
     lambda k: {"Authorization": "Bearer " + k,
                "Content-Type": "application/json"},
     lambda: {"url": MATCH_URL}),
]


def fc_post(variant, url):
    """Возвращает (ok, doc). variant — индекс в FC_VARIANTS."""
    name, endpoint, mk_headers, mk_body = FC_VARIANTS[variant]
    body = json.dumps(mk_body()).encode()
    req = urllib.request.Request(
        endpoint, data=body, headers=mk_headers(get_key()))
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = (e.read() or b"")[:200].decode("utf-8", "replace")
        print("firecrawl щуп [" + name + "]: HTTP " + str(e.code)
              + " | " + detail)
        return False, None
    except Exception as e:
        print("firecrawl щуп [" + name + "]: ОШИБКА "
              + repr(e)[:120])
        return False, None
    doc = (data or {}).get("data") or {}
    md = doc.get("markdown") or ""
    raw = doc.get("rawHtml") or ""
    if md or raw:
        print("firecrawl щуп [" + name + "]: РАБОТАЕТ | md "
              + str(len(md)) + " | rawHtml " + str(len(raw)))
        return True, {"markdown": md, "rawHtml": raw}
    print("firecrawl щуп [" + name + "]: 200, но поля пусты | "
          + json.dumps(data)[:200])
    return False, None


def firecrawl(url, tag):
    global FC_WORKING
    key = get_key()
    if not key:
        print("firecrawl: ключ не найден — " + tag + " пропущена")
        return
    if FC_WORKING is not None:
        ok, doc = fc_post(FC_WORKING, url)
    else:
        ok, doc = False, None
        for vi in range(len(FC_VARIANTS)):
            ok, doc = fc_post(vi, url)
            if ok:
                FC_WORKING = vi
                break
    if not ok:
        return
    md = doc.get("markdown") or ""
    raw = doc.get("rawHtml") or ""
    if md:
        save(tag + "_fc.md", md)
    if raw:
        save(tag + "_fc.html", raw)


def jina(url, tag):
    st, data = http_get("https://r.jina.ai/" + url)
    print("jina: " + url + " -> " + str(st) + " " + str(len(data)))
    if st == 200 and data:
        save(tag + "_jina.md", data)


def mirror(url, tag, kind):
    if kind == "allorigins":
        u = ("https://api.allorigins.win/raw?url="
             + urllib.parse.quote(url, safe=""))
    else:
        u = ("https://api.codetabs.com/v1/proxy?quest="
             + urllib.parse.quote(url, safe=""))
    st, data = http_get(u)
    print(kind + ": " + url + " -> " + str(st) + " " + str(len(data)))
    if st == 200 and len(data) > 500:
        save(tag + "_" + kind + ".html", data)


def direct(url, tag):
    st, data = http_get(url)
    print("direct: " + url + " -> " + str(st) + " " + str(len(data)))
    if st == 200 and len(data) > 500:
        save(tag + "_direct.html", data)


def dump_text(name, max_lines):
    p = os.path.join(OUT, name)
    if not os.path.exists(p):
        return
    print("---- ДАМП: " + name + " ----")
    with io.open(p, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            if i >= max_lines:
                print("... (обрезано, полный файл в артефакте)")
                break
            print("|", line.rstrip()[:200])
    print("---- КОНЕЦ ДАМПА ----")


# ================= сбор =================
direct(MATCH_URL, "match")
mirror(MATCH_URL, "match", "allorigins")
mirror(MATCH_URL, "match", "codetabs")
jina(MATCH_URL, "match")
firecrawl(MATCH_URL, "match")

firecrawl(MATCH_URL + "?active=protocol", "protocol")
firecrawl(MATCH_URL + "?active=events", "events")
firecrawl(TABLES_URL, "tables")
firecrawl(APP_OUR, "app_our")
jina(APP_OUR, "app_our")
firecrawl(APP_RIVAL, "app_rival")

dump_text("app_our_fc.md", 200)
dump_text("protocol_fc.md", 150)
dump_text("events_fc.md", 100)

print("=" * 60)
print("Собрано файлов:", len(summary))
for name, size in summary:
    print("  " + name + "  " + str(size) + " симв.")
