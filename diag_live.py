# -*- coding: utf-8 -*-
"""diag_live.py v2 — дамп вкладок лайв-матча по реальным адресам:
превью  = ?active=history
протокол = ?active=protocol
онлайн   = ?active=broadcast
Через Firecrawl v1 + x-api-key. К каждому URL добавляется
cache-buster, чтобы дамп не отдавался из кэша.
URL матча берётся из переменной окружения MATCH_URL.

Запуск:  MATCH_URL=https://ollf.ru/match/5901958 python diag_live.py"""

import io
import json
import os
import sys
import time
import urllib.request
import urllib.error

MATCH_URL = os.environ.get("MATCH_URL", "").strip().rstrip("/")
if not MATCH_URL:
    print("[FAIL] MATCH_URL не задан — укажите URL страницы матча")
    sys.exit(1)

OUT = "diag_live"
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


def bust(url):
    sep = "&" if "?" in url else "?"
    if "cb=" in url:
        return url
    return url + sep + "cb=" + str(int(time.time()))


def fc_scrape(url):
    body = json.dumps({"url": url,
                       "formats": ["markdown", "rawHtml"]}).encode()
    req = urllib.request.Request(
        "https://api.firecrawl.dev/v1/scrape",
        data=body,
        headers={"x-api-key": get_key(),
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = (e.read() or b"")[:200].decode("utf-8", "replace")
        print("firecrawl: HTTP " + str(e.code) + " | " + detail)
        return None
    except Exception as e:
        print("firecrawl: ОШИБКА " + repr(e)[:120])
        return None
    doc = (data or {}).get("data") or {}
    return {"markdown": doc.get("markdown") or "",
            "rawHtml": doc.get("rawHtml") or ""}


MARKERS = [
    "Стартовые составы",
    "ОНЛАЙН МАТЧА",
    "Онлайн матча",
    "Только события",
    "Замена",
    "Гол",
    "Предупреждение",
    "Жёлтая",
    "Желтая",
    "Тайм-аут",
    "Удаление",
    "Больше всех забил",
]


def dump_lines(name, max_lines):
    p = os.path.join(OUT, name)
    if not os.path.exists(p):
        return
    print("---- ДАМП: " + name + " ----")
    with io.open(p, encoding="utf-8", errors="replace") as f:
        text = f.read()
    found = [m for m in MARKERS if m in text]
    print("| маркеры: " + (", ".join(found) if found else "НЕТ"))
    lines = text.splitlines()
    print("| строк всего: " + str(len(lines)))
    for line in lines[:max_lines]:
        print("|", line.rstrip()[:200])
    print("---- КОНЕЦ ДАМПА ----")


pages = [
    ("preview", MATCH_URL),
    ("history", MATCH_URL + "?active=history"),
    ("protocol", MATCH_URL + "?active=protocol"),
    ("broadcast", MATCH_URL + "?active=broadcast"),
]

for tag, url in pages:
    url = bust(url)
    print("=" * 60)
    print("Страница [" + tag + "]: " + url)
    doc = fc_scrape(url)
    if not doc:
        continue
    md, raw = doc["markdown"], doc["rawHtml"]
    print("md: " + str(len(md)) + " симв. | rawHtml: " + str(len(raw))
          + " симв.")
    if md:
        save(tag + "_fc.md", md)
    if raw:
        save(tag + "_fc.html", raw)

print("=" * 60)
for tag, _ in pages:
    dump_lines(tag + "_fc.md", 120)

print("=" * 60)
print("Собрано файлов:", len(summary))
for name, size in summary:
    print("  " + name + "  " + str(size) + " симв.")
