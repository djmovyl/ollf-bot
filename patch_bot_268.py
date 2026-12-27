# -*- coding: utf-8 -*-
"""patch_bot_268.py — v2.68: состав и тишина в логе.
1) our_lineup: фильтр секций расширен — вместо точного сравнения
   имён двусторонний substring-match ('Nobelcode' в 'Nobelcode
   Набережные Челны' и наоборот). Точное сравнение падало: в шапке
   матча полное имя с городом, в протоколе — сокращённое.
2) Отладочные принты 'НЕОПОЗНАННОЕ СОБЫТИЕ (для отладки)'
   выключаются (замена на pass) — md-парсер вкладки 'События'
   больше не шумит, ленту берёт broadcast.
3) версия -> bot-2.68.
Синтаксис проверяется до записи; при ошибке файл не трогается.
Запуск рядом с bot.py:  python patch_bot_268.py"""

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


def mute_debug_prints(src, marker):
    """Заменяет все print(...), содержащие marker, на pass.
    Баланс скобок считается с оговоркой: пары скобок внутри строк
    должны быть сбалансированы — итог проверяет ast.parse."""
    n = 0
    while True:
        idx = src.find(marker)
        if idx < 0:
            break
        start = src.rfind("print(", 0, idx)
        if start < 0 or idx - start > 300:
            break
        i = start + len("print(")
        depth = 1
        while i < len(src) and depth:
            c = src[i]
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
            i += 1
        src = src[:start] + "pass  # отладочный принт выключен (v2.68)" \
            + src[i:]
        n += 1
    return src, n


src = load("bot.py")
r = []

# --- 1. фильтр секций в our_lineup ---
OLD_1 = '''        cand = [pl for t, pl in secs
                if OUR_KEY.upper() in t.upper()
                or (our_name and t.strip() == our_name.strip())]'''
NEW_1 = '''        _ou = (our_name or "").upper().strip()
        cand = [pl for t, pl in secs
                if OUR_KEY.upper() in t.upper()
                or (_ou and (t.upper().strip() in _ou
                             or _ou in t.upper().strip()))]'''
if NEW_1 in src:
    r.append("[SKIP] фильтр our_lineup — уже расширен")
elif OLD_1 in src:
    src = src.replace(OLD_1, NEW_1, 1)
    r.append("[ OK ] our_lineup: substring-match вместо точного "
             "сравнения")
else:
    FAIL += 1
    r.append("[FAIL] фильтр our_lineup не найден")

# --- 2. глушим отладочные принты md-парсера событий ---
if "НЕОПОЗНАННОЕ СОБЫТИЕ" in src and \
        "выключен (v2.68)" not in src:
    src, n = mute_debug_prints(src, "НЕОПОЗНАННОЕ СОБЫТИЕ")
    if n:
        r.append("[ OK ] отладочные принты 'НЕОПОЗНАННОЕ СОБЫТИЕ' "
                 "выключены: " + str(n) + " шт.")
    else:
        r.append("[SKIP] print с маркером не найден — принт мог "
                 "уже быть изменён")
else:
    r.append("[SKIP] отладочные принты — уже выключены")

# --- 3. версия бота ---
if "bot-2.68 (27.12.2026)" in src:
    r.append("[SKIP] версия — уже 2.68")
elif "bot-2.67 (27.12.2026)" in src:
    src = src.replace("bot-2.67 (27.12.2026)", "bot-2.68 (27.12.2026)", 1)
    r.append("[ OK ] версия бота -> bot-2.68")
else:
    r.append("[SKIP] строка версии не распознана")

print("---- bot.py ----")
for x in r:
    print(x)
if not save("bot.py", src, "bot.py.bak-2.67"):
    FAIL += 1

print("=" * 60)
print("Итог: FAIL =", FAIL)
sys.exit(0 if FAIL == 0 else 1)
