# -*- coding: utf-8 -*-
"""diag_live.py v5 — дамп вкладок лайв-матча через Firecrawl v2.
Вкладки матча: превью = ?active=history, протокол = ?active=protocol,
онлайн = ?active=broadcast.
Ключевые отличия от предыдущих версий:
  - Firecrawl v2 (v1 закрыт: 410 ENDPOINT_REMOVED);
  - waitFor 10000 — SafeLine WAF ОЛЛФ требует JS-челлендж, за 3 сек
    браузер Firecrawl его не проходит (v4 упирался в заглушку);
  - заголовок Authorization: Bearer — как в bot.py;
  - без cache-buster, с паузами между запросами и ретраями на заглушку.
MATCH_URL очищается от параметров.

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
    print("[FAIL] MATCH_URL не задан")
    sys.exit(1)
MATCH_URL = MATCH_URL.split("?")[0]

OUT = "diag_live"
summary = []
PAUSE = 25          # пауза между запросами, сек
RETRIES = 2         # повторов при заглушке
RETRY_WAIT = 40     # ожидание перед повтором, сек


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


def fc_scrape(url):
    body = json.dumps({"url": url,
                       "formats": ["markdown", "rawHtml"],
                       "waitFor": 10000,
                       "timeout": 90000}).encode()
    req = urllib.request.Request(
        "https://api.firecrawl.dev/v2/scrape",
        data=body,
        headers={"Authorization": "Bearer " + get_key(),
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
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


def is_waf(text):
    return "SafeLine" in text or "Security Detection" in text


def scrape_clean(url, tag):
    """Качает страницу, отбрасывая заглушки WAF."""
    for attempt in range(1, RETRIES + 1):
        doc = fc_scrape(url)
        if not doc:
            return None
        md, raw = doc["markdown"], doc["rawHtml"]
        total = len(md) + len(raw)
        if total and not is_waf(md) and not is_waf(raw):
            return doc
        print(tag + ": заглушка WAF (попытка " + str(attempt)
              + " из " + str(RETRIES) + "), жду "
              + str(RETRY_WAIT) + " с и повторяю")
        if attempt < RETRIES:
            time.sleep(RETRY_WAIT)
    return None


MARKERS = [
    "Стартовые составы",
    "ОНЛАЙН МАТЧА",
    "Только события",
    "Замена",
    "Гол",
    "Предупреждение",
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
    ("history", MATCH_URL + "?active=history"),
    ("protocol", MATCH_URL + "?active=protocol"),
    ("broadcast", MATCH_URL + "?active=broadcast"),
]

for tag, url in pages:
    print("=" * 60)
    print("Страница [" + tag + "]: " + url)
    doc = scrape_clean(url, tag)
    if not doc:
        print(tag + ": не удалось получить чистую страницу")
        time.sleep(PAUSE)
        continue
    md, raw = doc["markdown"], doc["rawHtml"]
    print("md: " + str(len(md)) + " симв. | rawHtml: " + str(len(raw))
          + " симв.")
    if md:
        save(tag + "_fc.md", md)
    if raw:
        save(tag + "_fc.html", raw)
    time.sleep(PAUSE)

print("=" * 60)
for tag, _ in pages:
    dump_lines(tag + "_fc.md", 120)

print("=" * 60)
print("Собрано файлов:", len(summary))
for name, size in summary:
    print("  " + name + "  " + str(size) + " симв.")
