# -*- coding: utf-8 -*-
"""patch_bot_270.py (исправл.) — v2.70: лента broadcast — единственный
источник событий. Реплей 5901958: из протокола пролез фантомный гол
'17' Хаитов (пас: Янгибойев)', которого в матче нет — из-за него финал
вышел 4:2 вместо 4:1. При живой ленте proto_evs отбрасывается целиком;
без ленты работает прежняя логика.
Шаг 1 заменяет блок по якорям (устойчиво к переносу строк из 2.69).
Если FAIL > 0 — файл НЕ записывается.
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
    if FAIL:
        print("[SKIP] " + fn + " НЕ записан: есть FAIL, файл не тронут")
        return False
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

# --- 1. при живой ленте proto_evs отбрасывается целиком (по якорям) ---
A1 = "    proto_evs = merge_events(md, proto, ev_md)"
A2 = "    raw_evs = live_evs + proto_evs"
NEW_BLOCK = '''    proto_evs = merge_events(md, proto, ev_md)
    if live_evs:
        # v2.70: лента broadcast — единственный источник событий.
        # Протокол и вкладка событий отдали фантомный гол (в матче
        # 5901958: '17' Хаитов', которого нет), а их реальные события
        # дублируют ленту. При живой ленте proto_evs отбрасываем.
        print("proto_evs:", len(proto_evs),
              "событий отброшено — приоритет у ленты broadcast (v2.70)")
        proto_evs = []
    raw_evs = live_evs + proto_evs'''

if NEW_BLOCK in src:
    r.append("[SKIP] приоритет ленты — уже стоит")
else:
    a = src.find(A1)
    b = src.find(A2, a + len(A1))
    if a < 0 or b < 0:
        FAIL += 1
        r.append("[FAIL] якоря блока proto_evs/raw_evs не найдены")
    else:
        end = b + len(A2)
        old_frag = src[a:end]
        if "_dup_live" in old_frag or 'e["et"] != "card"' in old_frag:
            src = src[:a] + NEW_BLOCK + src[end:]
            r.append("[ OK ] live непуста -> proto_evs отбрасывается "
                     "целиком (замена " + str(len(old_frag)) + " симв.)")
        else:
            FAIL += 1
            r.append("[FAIL] блок между якорями не похож на фильтр "
                     "2.69 — правка отменена")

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
save("bot.py", src, "bot.py.bak-2.69")

print("=" * 60)
print("Итог: FAIL =", FAIL)
sys.exit(0 if FAIL == 0 else 1)
