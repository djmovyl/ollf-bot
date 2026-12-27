# -*- coding: utf-8 -*-
"""diag_live.py v6 — сверка классов ленты вкладки 'Онлайн'.
Качает ?active=broadcast через Firecrawl v2 (waitFor 10000 — обход
SafeLine), сохраняет broadcast_fc.html и ПЕЧАТАЕТ В ЛОГ фрагменты
реального HTML ленты: первые события со всеми классами. По этим
фрагментам сверяем парсер live_events из bot.py.
Второстепенно: список уникальных CSS-классов страницы со словом
'event'/'broadcast'/'comment' — если лента размечена иначе, увидим.

Запуск:  MATCH_URL=https://ollf.ru/match/5901957 python diag_live.py"""

import io
import json
import os
import re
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
RETRIES = 2
RETRY_WAIT = 40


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
    print("сохранён:", name, str(len(data)) + " симв.")


def fc_scrape_raw(url):
    body = json.dumps({"url": url,
                       "formats": ["rawHtml"],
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
        return ""
    except Exception as e:
        print("firecrawl: ОШИБКА " + repr(e)[:120])
        return ""
    doc = (data or {}).get("data") or {}
    return doc.get("rawHtml") or ""


def is_waf(text):
    return "SafeLine" in text or "Security Detection" in text


raw = ""
for attempt in range(1, RETRIES + 1):
    raw = fc_scrape_raw(MATCH_URL + "?active=broadcast")
    if raw and not is_waf(raw):
        break
    print("заглушка WAF (попытка " + str(attempt) + " из "
          + str(RETRIES) + ")")
    raw = ""
    if attempt < RETRIES:
        time.sleep(RETRY_WAIT)

if not raw:
    print("[FAIL] чистый rawHtml получить не удалось")
    sys.exit(1)

print("rawHtml вкладки Онлайн: " + str(len(raw)) + " симв.")
save("broadcast_fc.html", raw)

# --- 1. Проверка классов, под которые написан live_events ---
CHECKS = ["match-broadcast__event", "event-ico", "comment-primary",
          "comment-muted", "comment-logo", "event-min"]
print("")
print("---- ПРОВЕРКА КЛАССОВ live_events ----")
for c in CHECKS:
    n = raw.count(c)
    print("| " + c + ": " + ("НАЙДЕН x" + str(n) if n else "НЕТ"))
print("---- КОНЕЦ ПРОВЕРКИ ----")

# --- 2. Все уникальные классы со словами event/broadcast/comment ---
attrs = re.findall(r'class="([^"]+)"', raw) + \
    re.findall(r"class='([^']+)'", raw)
uniq = {}
for a in attrs:
    for w in a.split():
        low = w.lower()
        if any(k in low for k in ("event", "broadcast", "comment",
                                  "goal", "card", "subst")):
            uniq[w] = uniq.get(w, 0) + 1
print("")
print("---- УНИКАЛЬНЫЕ КЛАССЫ СО СЛОВАМИ event/broadcast/ ----"
      "comment/goal/card/subst ----")
for w in sorted(uniq):
    print("| " + w + "  x" + str(uniq[w]))
print("---- КОНЕЦ СПИСКА ----")

# --- 3. Первые блоки событий: полный HTML в лог ---
print("")
print("---- ПЕРВЫЕ БЛОКИ СОБЫТИЙ (HTML как есть) ----")
pos = [m.start() for m in re.finditer(r"match-broadcast__event", raw)]
if pos:
    print("вхождений match-broadcast__event:", len(pos))
    for i, p in enumerate(pos[:3]):
        print("-- блок события №" + str(i + 1) + " --")
        print(raw[p: p + 1500])
else:
    # лента размечена иначе — ищем зону вокруг первого имени игрока
    m = re.search(r"Хайруллин|Зиганшин|события", raw, re.I)
    if m:
        print("match-broadcast__event не найден — зона вокруг первого "
              "события (1200 симв. до и 2500 после):")
        print(raw[max(0, m.start() - 1200): m.start() + 2500])
    else:
        print("match-broadcast__event и события не найдены — "
              "последние 3000 символов rawHtml:")
        print(raw[-3000:])
print("---- КОНЕЦ ФРАГМЕНТОВ ----")
