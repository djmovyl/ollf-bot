# -*- coding: utf-8 -*-
"""diag_pages.py — диагностический сбор всех страниц ollf.ru,
нужных боту (матч, протокол, события, таблица, заявки обеих команд).
Не зависит от bot.py. Результат — папка diag/ с дампами и summary.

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
    p = os.path.join(OUT, name)
    with io.open(p, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
    summary.append((name, len(data) if data else 0))


def firecrawl(url, tag):
    """Один запрос — оба формата: markdown и rawHtml."""
    key = (os.environ.get("FIRECRAWL_API_KEY")
           or os.environ.get("FIRECRAWL_KEY")
           or os.environ.get("FIRECRAWL_TOKEN") or "")
    if not key:
        print("firecrawl: ключ не найден в FIRECRAWL_API_KEY/"
              "FIRECRAWL_KEY — страница " + tag + " пропущена")
        return
    body = json.dumps({"url": url,
                       "formats": ["markdown", "rawHtml"]}).encode()
    req = urllib.request.Request(
        "https://api.firecrawl.dev/v1/scrape", data=body,
        headers={"Authorization": "Bearer " + key,
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            data = json.loads(r.read())
    except Exception as e:
        print("firecrawl: " + tag + " ОШИБКА: " + repr(e)[:120])
        return
    doc = (data or {}).get("data") or {}
    md = doc.get("markdown") or ""
    raw = doc.get("rawHtml") or ""
    print("firecrawl: " + url + " | md " + str(len(md))
          + " | rawHtml " + str(len(raw)))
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
    if st == 200 and data:
        save(tag + "_" + kind + ".html", data)


def direct(url, tag):
    st, data = http_get(url)
    print("direct: " + url + " -> " + str(st) + " " + str(len(data)))
    if st == 200 and data:
        save(tag + "_direct.html", data)


def dump_text(name, max_lines):
    """Печатает текст дампа в лог — чтобы структура была видна сразу."""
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
# 1. Страница матча
direct(MATCH_URL, "match")
mirror(MATCH_URL, "match", "allorigins")
mirror(MATCH_URL, "match", "codetabs")
jina(MATCH_URL, "match")
firecrawl(MATCH_URL, "match")

# 2. Протокол и события — только Firecrawl, бесплатные зеркала
#    якорь ?active= не передают
firecrawl(MATCH_URL + "?active=protocol", "protocol")
firecrawl(MATCH_URL + "?active=events", "events")

# 3. Таблица турнира
firecrawl(TABLES_URL, "tables")

# 4. Заявки обеих команд
firecrawl(APP_OUR, "app_our")
jina(APP_OUR, "app_our")
direct(APP_OUR, "app_our")
firecrawl(APP_RIVAL, "app_rival")

# ================= печатаем критичное в лог =================
dump_text("app_our_fc.md", 200)
dump_text("protocol_fc.md", 150)
dump_text("events_fc.md", 100)

print("=" * 60)
print("Собрано файлов:", len(summary))
for name, size in summary:
    print("  " + name + "  " + str(size) + " симв.")
print("Полный дамп — в артефакте воркфлоу.")
