# -*- coding: utf-8 -*-
"""patch_bot_267c.py (исправл.) — v2.67: живые события из вкладки
'Онлайн'. Шаг 9 ищет вызов build_events в живом цикле в двух вариантах
переноса строки (однострочный и двухстрочный).
Запуск рядом с bot.py:  python patch_bot_267c.py"""

import io
import os
import shutil
import sys
import ast

FAIL = 0


def load(fn):
    if not os.path.exists(fn):
        print("[FAIL] файл не найден:", fn)
        sys.exit(1)
    return io.open(fn, encoding="utf-8").read()


def save(fn, src, bak):
    try:
        ast.parse(src)
    except SyntaxError as e:
        print("[FAIL] СИНТАКСИС в " + fn + ", строка " + str(e.lineno)
              + ": " + str(e.msg))
        return False
    if not os.path.exists(bak):
        shutil.copy2(fn, bak)
    with io.open(fn, "w", encoding="utf-8") as f:
        f.write(src)
    print("[ OK ] " + fn + " записан (" + str(len(src)) + " симв.),"
          " копия: " + bak)
    return True


src = load("bot.py")
r = []

# --- 1. качаем broadcast в load_page_bundle (реплей) и в main ---
OLD_1 = '''    proto = jina(match_url + "?active=protocol")
    ev_md = jina(match_url + "?active=events")
    # t1 — всегда наша команда (v2.64)
    lineup = our_lineup(md, proto, t1)'''
NEW_1 = '''    proto = jina(match_url + "?active=protocol")
    ev_md = jina(match_url + "?active=events")
    bc_html = jina_full_html(match_url + "?active=broadcast")
    # t1 — всегда наша команда (v2.64)
    lineup = our_lineup(md, proto, t1)'''
n = src.count(OLD_1)
if n == 0:
    if NEW_1 in src:
        r.append("[SKIP] качание broadcast — уже есть")
    else:
        FAIL += 1
        r.append("[FAIL] блок proto/ev_md/lineup не найден")
elif NEW_1 in src:
    r.append("[SKIP] качание broadcast — уже есть")
else:
    src = src.replace(OLD_1, NEW_1)
    r.append("[ OK ] качание broadcast добавлено: мест(а) = " + str(n))

# --- 2. возврат load_page_bundle ---
OLD_2 = '''            "ev_md": ev_md, "lineup": lineup}'''
NEW_2 = '''            "ev_md": ev_md, "lineup": lineup,
            "bc_html": bc_html}'''
if NEW_2 in src:
    r.append("[SKIP] bc_html в возврате — уже есть")
elif OLD_2 in src:
    src = src.replace(OLD_2, NEW_2, 1)
    r.append("[ OK ] возврат load_page_bundle: добавлен bc_html")
else:
    FAIL += 1
    r.append("[FAIL] возврат load_page_bundle не найден")

# --- 3. сигнатура build_events ---
OLD_3 = ("def build_events(md, html, proto, ev_md, lineup, "
         "t1=None, t2=None):")
NEW_3 = ("def build_events(md, html, proto, ev_md, lineup, "
         "t1=None, t2=None, bc_html=\"\"):")
if NEW_3 in src:
    r.append("[SKIP] сигнатура build_events — уже с bc_html")
elif OLD_3 in src:
    src = src.replace(OLD_3, NEW_3, 1)
    r.append("[ OK ] сигнатура build_events: добавлен bc_html")
else:
    FAIL += 1
    r.append("[FAIL] сигнатура build_events не найдена")

# --- 4. live_events берёт ленту из broadcast ---
OLD_4 = '''    live_evs = live_events(html)
    if live_evs:
        print("Лайв-события из HTML:", len(live_evs))'''
NEW_4 = '''    live_src = bc_html if (bc_html
                           and "match-broadcast__event" in bc_html) \\
        else html
    live_evs = live_events(live_src)
    if live_evs:
        print("Лайв-события из HTML:", len(live_evs),
              "| источник:", "broadcast" if live_src is bc_html
              else "базовая страница")'''
if NEW_4 in src:
    r.append("[SKIP] live_events — уже с bc_html")
elif OLD_4 in src:
    src = src.replace(OLD_4, NEW_4, 1)
    r.append("[ OK ] live_events: лента из вкладки broadcast")
else:
    FAIL += 1
    r.append("[FAIL] вызов live_events не найден")

# --- 5. autogoal до goal в live_events ---
OLD_5 = '''        ico = im.group(1).lower()
        if "goal" in ico:
            et = "goal"'''
NEW_5 = '''        ico = im.group(1).lower()
        if "autogoal" in ico:
            et = "autogoal"
        elif "goal" in ico:
            et = "goal"'''
if NEW_5 in src:
    r.append("[SKIP] autogoal — уже до goal")
elif OLD_5 in src:
    src = src.replace(OLD_5, NEW_5, 1)
    r.append("[ OK ] live_events: autogoal проверяется до goal")
else:
    FAIL += 1
    r.append("[FAIL] блок иконок live_events не найден")

# --- 6. вызов build_events в реплее ---
OLD_6 = '''    events = build_events(b["md"], b["html"], b["proto"], b["ev_md"],
                          b["lineup"], t1, t2)'''
NEW_6 = '''    events = build_events(b["md"], b["html"], b["proto"], b["ev_md"],
                          b["lineup"], t1, t2, b.get("bc_html", ""))'''
if NEW_6 in src:
    r.append("[SKIP] вызов build_events в реплее — уже с bc_html")
elif OLD_6 in src:
    src = src.replace(OLD_6, NEW_6, 1)
    r.append("[ OK ] реплей: bc_html передаётся в build_events")
else:
    FAIL += 1
    r.append("[FAIL] вызов build_events в реплее не найден")

# --- 7. живой цикл: объявление bc_html ---
OLD_7 = '''    prev_sig = None
    stale_rounds = 0
    force_bypass = False
    while True:'''
NEW_7 = '''    prev_sig = None
    stale_rounds = 0
    force_bypass = False
    bc_html = ""
    while True:'''
if NEW_7 in src:
    r.append("[SKIP] init bc_html в цикле — уже есть")
elif OLD_7 in src:
    src = src.replace(OLD_7, NEW_7, 1)
    r.append("[ OK ] живой цикл: объявлен bc_html")
else:
    FAIL += 1
    r.append("[FAIL] блок init живого цикла не найден")

# --- 8. живой цикл: качание broadcast по расписанию перечитки ---
OLD_8 = '''        nhtml = ""
        if bypass_now or iter_n % HTML_REREAD_MIN == 0:
            nhtml = jina_full_html(match_url, no_cache=bypass_now)
            if nhtml:
                html = nhtml'''
NEW_8 = '''        nhtml = ""
        if bypass_now or iter_n % HTML_REREAD_MIN == 0:
            nhtml = jina_full_html(match_url, no_cache=bypass_now)
            if nhtml:
                html = nhtml
        nbc = ""
        if bypass_now or iter_n % HTML_REREAD_MIN == 0:
            nbc = jina_full_html(match_url + "?active=broadcast",
                                 no_cache=bypass_now)
            if nbc and "match-broadcast__event" in nbc:
                bc_html = nbc'''
if NEW_8 in src:
    r.append("[SKIP] качание broadcast в цикле — уже есть")
elif OLD_8 in src:
    src = src.replace(OLD_8, NEW_8, 1)
    r.append("[ OK ] живой цикл: broadcast качается по расписанию HTML")
else:
    FAIL += 1
    r.append("[FAIL] блок nhtml в цикле не найден")

# --- 9. вызов build_events в цикле (оба варианта переноса) ---
NEW_9a = '''        events = build_events(md, html, proto, ev_md, lineup,
                              t1, t2, bc_html)'''
NEW_9b = '''        events = build_events(md, html, proto, ev_md, lineup,
                              t1, t2, bc_html)'''
OLD_9a = '''        events = build_events(md, html, proto, ev_md, lineup,
                              t1, t2)'''
OLD_9b = '''        events = build_events(md, html, proto, ev_md, lineup, t1, t2)'''
if NEW_9a in src or NEW_9b in src:
    r.append("[SKIP] вызов build_events в цикле — уже с bc_html")
elif OLD_9a in src:
    src = src.replace(OLD_9a, NEW_9a, 1)
    r.append("[ OK ] цикл: bc_html передаётся в build_events "
             "(двухстрочный)")
elif OLD_9b in src:
    src = src.replace(OLD_9b, NEW_9b, 1)
    r.append("[ OK ] цикл: bc_html передаётся в build_events "
             "(однострочный)")
else:
    FAIL += 1
    r.append("[FAIL] вызов build_events в цикле не найден")

# --- 10. версия бота ---
if "bot-2.67 (27.12.2026)" in src:
    r.append("[SKIP] версия — уже 2.67")
elif "bot-2.66 (27.12.2026)" in src:
    src = src.replace("bot-2.66 (27.12.2026)", "bot-2.67 (27.12.2026)", 1)
    r.append("[ OK ] версия бота -> bot-2.67")
else:
    r.append("[SKIP] строка версии не распознана")

print("---- bot.py ----")
for x in r:
    print(x)
if not save("bot.py", src, "bot.py.bak-2.66"):
    FAIL += 1

print("=" * 60)
print("Итог: FAIL =", FAIL)
sys.exit(0 if FAIL == 0 else 1)
