# -*- coding: utf-8 -*-
"""patch_bot_269.py — v2.69: дедуп событий лайва и протокола.
Реплей 5901958 показал: каждый гол живёт в списке дважды — копия из
live (team_id, верная атрибуция) и зеркальная копия из proto_evs
(атрибуция по 'scoring', инверсная при OUR_IS_HOME=False). Дедуп-ключ
содержит счёт — расходится, обе копии выживают и дают пары постов с
мусорными промежуточными счётами. Правки:
  1) build_events: фильтр proto_evs расширен с карточек на все
     события — гол/автогол из протокола, совпадающий с лайв-событием
     по минуте и первому игроку, отбрасывается;
  2) live_events: страховочная дедупликация ленты по ключу
     (минута, тип, первый игрок) — на случай повторных копий ленты
     в HTML;
  3) в цикле сборки событий печатается team_id — проверка атрибуции
     по финальному счёту;
  4) версия -> bot-2.69.
Запуск рядом с bot.py:  python patch_bot_269.py"""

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

# --- 1. фильтр proto_evs: не только карточки, но и голы ---
OLD_1 = '''    proto_evs = merge_events(md, proto, ev_md)
    if live_evs:
        proto_evs = [e for e in proto_evs
                     if e["et"] != "card"
                     or not any(l["minute"] == e["minute"]
                                and l["players"] and e["players"]
                                and l["players"][0] == e["players"][0]
                                for l in live_evs)]
    raw_evs = live_evs + proto_evs'''
NEW_1 = '''    proto_evs = merge_events(md, proto, ev_md)
    if live_evs:
        def _dup_live(e):
            for l in live_evs:
                if l["minute"] != e["minute"] or not l["players"] \
                        or not e["players"]:
                    continue
                if l["players"][0] != e["players"][0]:
                    continue
                if e["et"] == "card" or l["et"] == e["et"]:
                    return True
            return False
        proto_evs = [e for e in proto_evs if not _dup_live(e)]
    raw_evs = live_evs + proto_evs'''
if NEW_1 in src:
    r.append("[SKIP] фильтр proto_evs — уже расширен")
elif OLD_1 in src:
    src = src.replace(OLD_1, NEW_1, 1)
    r.append("[ OK ] proto_evs: дубли лайва отбрасываются для "
             "всех типов событий")
else:
    FAIL += 1
    r.append("[FAIL] блок фильтра proto_evs не найден")

# --- 2. дедуп внутри live_events ---
OLD_2 = '''        out.append({"et": et, "minute": minute, "players": players,
                    "team_id": int(tm.group(1)) if tm else None,
                    "score": None})
    out.reverse()
    return out'''
NEW_2 = '''        out.append({"et": et, "minute": minute, "players": players,
                    "team_id": int(tm.group(1)) if tm else None,
                    "score": None})
    out.reverse()
    # v2.69: страховочная дедупликация (минута, тип, первый игрок)
    _seen = set()
    _ded = []
    for e in out:
        k = (e["minute"], e["et"],
             e["players"][0] if e["players"] else "")
        if k in _seen:
            continue
        _seen.add(k)
        _ded.append(e)
    return _ded'''
if NEW_2 in src:
    r.append("[SKIP] дедуп live_events — уже есть")
elif OLD_2 in src:
    src = src.replace(OLD_2, NEW_2, 1)
    r.append("[ OK ] live_events: дедуп ленты по ключу")
else:
    FAIL += 1
    r.append("[FAIL] возврат live_events не найден")

# --- 3. team_id в строке СОБЫТИЕ (реплей) ---
OLD_3 = '''        print("СОБЫТИЕ:", e["et"], str(e["minute"]) + "'",
              info, e["score"], "| наши:", e["ours"])'''
NEW_3 = '''        print("СОБЫТИЕ:", e["et"], str(e["minute"]) + "'",
              info, e["score"], "| наши:", e["ours"],
              "| tid:", e.get("team_id", "-"))'''
if NEW_3 in src:
    r.append("[SKIP] team_id в СОБЫТИЕ — уже есть")
elif OLD_3 in src:
    src = src.replace(OLD_3, NEW_3, 1)
    r.append("[ OK ] СОБЫТИЕ: печатается team_id события")
else:
    FAIL += 1
    r.append("[FAIL] строка СОБЫТИЕ в реплее не найдена")

# --- 4. версия бота ---
if "bot-2.69 (27.12.2026)" in src:
    r.append("[SKIP] версия — уже 2.69")
elif "bot-2.68 (27.12.2026)" in src:
    src = src.replace("bot-2.68 (27.12.2026)", "bot-2.69 (27.12.2026)", 1)
    r.append("[ OK ] версия бота -> bot-2.69")
else:
    r.append("[SKIP] строка версии не распознана")

print("---- bot.py ----")
for x in r:
    print(x)
if not save("bot.py", src, "bot.py.bak-2.68"):
    FAIL += 1

print("=" * 60)
print("Итог: FAIL =", FAIL)
sys.exit(0 if FAIL == 0 else 1)
