# -*- coding: utf-8 -*-
"""diag_pages.py v3 — дамп страниц заявки обеих команд через
рабочий вариант Firecrawl. Исправлен баг v2 (в тело запроса был
вшит MATCH_URL, из-за чего все дампы оказались страницей матча).
Рабочий вариант щупа запоминается в diag/.fc_variant — повторные
прогоны не тратят кредиты на перебор.

Запуск:  python diag_pages.py"""

import io
import json
import os
import sys
import urllib.request
import urllib.error

APP_OUR = ("https://ollf.ru/tournament/1067343/teams/"
           "application?team_id=1381365")
APP_RIVAL = ("https://ollf.ru/tournament/1067343/teams/"
             "application?team_id=1055645")

OUT = "diag"
summary = []


def get_key():
    for name in ("FIRECRAWL_API_KEY", "FIRECRAWL_KEY",
                 "FIRECRAWL_TOKEN"):
        v = os.environ.get(name)
        if v:
            return v
    return ""


def save(name, data):
    if not os.path.exists(OUT):
        os.makedirs(OUT)
    with io.open(os.path.join(OUT, name), "wb") as f:
        f.write(data if isinstance(data, bytes)
                else data.encode("utf-8"))
    summary.append((name, len(data) if data else 0))


FC_VARIANTS = [
    ("v1 + x-api-key + formats",
     "https://api.firecrawl.dev/v1/scrape",
     lambda k: {"x-api-key": k, "Content-Type": "application/json"},
     lambda url: {"url": url, "formats": ["markdown", "rawHtml"]}),
    ("v1 + Authorization Bearer + formats",
     "https://api.firecrawl.dev/v1/scrape",
     lambda k: {"Authorization": "Bearer " + k,
                "Content-Type": "application/json"},
     lambda url: {"url": url, "formats": ["markdown", "rawHtml"]}),
    ("v2 + x-api-key + formats",
     "https://api.firecrawl.dev/v2/scrape",
     lambda k: {"x-api-key": k, "Content-Type": "application/json"},
     lambda url: {"url": url, "formats": ["markdown", "rawHtml"]}),
    ("v1 + x-api-key, без formats",
     "https://api.firecrawl.dev/v1/scrape",
     lambda k: {"x-api-key": k, "Content-Type": "application/json"},
     lambda url: {"url": url}),
    ("v0 (legacy) + Authorization Bearer",
     "https://api.firecrawl.dev/v0/scrape",
     lambda k: {"Authorization": "Bearer " + k,
                "Content-Type": "application/json"},
     lambda url: {"url": url}),
]

VAR_FILE = os.path.join(OUT, ".fc_variant")


def fc_post(variant, url):
    name, endpoint, mk_headers, mk_body = FC_VARIANTS[variant]
    body = json.dumps(mk_body(url)).encode()
    req = urllib.request.Request(
        endpoint, data=body, headers=mk_headers(get_key()))
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = (e.read() or b"")[:200].decode("utf-8", "replace")
        print("firecrawl щуп [" + name + "]: HTTP " + str(e.code)
              + " | " + detail)
        return None
    except Exception as e:
        print("firecrawl щуп [" + name + "]: ОШИБКА " + repr(e)[:120])
        return None
    doc = (data or {}).get("data") or {}
    md = doc.get("markdown") or ""
    raw = doc.get("rawHtml") or ""
    if md or raw:
        print("firecrawl щуп [" + name + "]: РАБОТАЕТ | md "
              + str(len(md)) + " | rawHtml " + str(len(raw)))
        return {"markdown": md, "rawHtml": raw}
    print("firecrawl щуп [" + name + "]: 200, но поля пусты | "
          + json.dumps(data)[:200])
    return None


def firecrawl(url, tag):
    doc = None
    if os.path.exists(VAR_FILE):
        vi = int(io.open(VAR_FILE).read().strip())
        doc = fc_post(vi, url)
        if doc is None:
            print("запомненный вариант перестал работать —"
                  " перебираем заново")
            os.remove(VAR_FILE)
    if doc is None:
        for vi in range(len(FC_VARIANTS)):
            doc = fc_post(vi, url)
            if doc is not None:
                save(".fc_variant", str(vi))
                break
    if doc is None:
        print("firecrawl: ни один вариант не сработал — " + tag
              + " не скачана")
        return
    md = doc.get("markdown") or ""
    raw = doc.get("rawHtml") or ""
    if md:
        save(tag + "_fc.md", md)
    if raw:
        save(tag + "_fc.html", raw)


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


firecrawl(APP_OUR, "app_our")
firecrawl(APP_RIVAL, "app_rival")

dump_text("app_our_fc.md", 300)

print("=" * 60)
print("Собрано файлов:", len(summary))
for name, size in summary:
    print("  " + name + "  " + str(size) + " симв.")
