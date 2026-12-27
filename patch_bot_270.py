# -*- coding: utf-8 -*-
"""patch_bot_270.py — v2.70: лента broadcast — единственный источник.
Реплей 5901958: дедуп 2.69 убрал зеркальные копии, но из протокола
пролез фантомный гол '17' Хаитов (пас: Янгибойев)' — в реальном матче
такого события нет, из-за него финал вышел 4:2 вместо 4:1. Фантом
уникален относительно ленты (нет пары минута+игрок), поэтому фильтр
по совпадению его не ловит. Решение: при непустой ленте proto_evs
отбрасывается целиком — лента содержит все события матча с верной
атрибуцией. Если ленты нет — прежняя логика сохраняется.
Запуск рядом с bot.py:  python patch_bot_270.py"""

import ast
import io
import os
import shutil
import sys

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

# --- 1. при живой ленте proto_evs отбрасывается целиком ---
OLD_1 = '''    proto_evs = merge_events(md, proto, ev_md)
    if live_evs:
        def _dup_live(e):
            for l in live_evs:
                if l["minute"] != e["minute"] or not l["players"] \\
                        or not e["players"]:
                    continue
                if l["players"][0] != e["players"][0]:
                    continue
                if e["et"] == "card" or l["et"] == e["et"]:
                    return True
            return False
        proto_evs = [e for e in proto_evs if not _dup_live(e)]
    raw_evs = live_evs + proto_evs'''
NEW_1 = '''    proto_evs = merge_events(md, proto, ev_md)
    if live_evs:
        # v2.70: лента broadcast — единственный источник событий.
        # Протокол и вкладка событий отдали фантомный гол (в матче
        # 5901958: '17' Хаитов', которого нет), а их реальные события
        # дублируют ленту. При живой ленте proto_evs отбрасываем.
        print("proto_evs:", len(proto_evs),
              "событий отброшено — приоритет у ленты broadcast (v2.70)")
        proto_evs = []
    raw_evs = live_evs + proto_evs'''
if NEW_1 in src:
    r.append("[SKIP] приоритет ленты — уже стоит")
elif OLD_1 in src:
    src = src.replace(OLD_1, NEW_1, 1)
    r.append("[ OK ] live непуста -> proto_evs отбрасывается целиком")
else:
    FAIL += 1
    r.append("[FAIL] блок фильтра proto_evs не найден")

# --- 2. версия бота ---
if "bot-2.70 (27.12.2026)" in src:
    r.append("[SKIP] версия — уже 2.70")
elif "bot-2.69 (27.12.2026)" in src:
    src = src.replace("bot-2.69 (27.12.2026)", "bot-2.70 (27.12.2026)", 1)
    r.append("[ OK ] версия бота -> bot-2.70")
else:
    r.append("[SKIP] строка версии не распознана")

print("---- bot.py ----")
for x in r:
    print(x)
if not save("bot.py", src, "bot.py.bak-2.69"):
    FAIL += 1

print("=" * 60)
print("Итог: FAIL =", FAIL)
sys.exit(0 if FAIL == 0 else 1)
