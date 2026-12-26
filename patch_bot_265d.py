# -*- coding: utf-8 -*-
"""patch_bot_265d.py — завершение правки заявки в postgen.py.
bot.py уже в v2.66 (патч 265c) — здесь не трогаем.
postgen.py на диске — v1.6 после 265b (запись 265c откатилась),
поэтому заменяем блок выбора слов в его точном текущем виде:
фильтр 'w != "Фото"' уходит, вместо него — вычистка картинок
и ссылок до выбора слов + дамп сырых строк заявки в лог.

Запуск рядом с postgen.py:  python patch_bot_265d.py"""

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


# ================= проверка bot.py (только смотрим) =================
bot = load("bot.py")
if 'VERSION = "bot-2.66 (27.12.2026)"' in bot:
    print("[ OK ] bot.py: v2.66 на месте — не трогаем")
else:
    print("[FAIL] bot.py: ожидаемая версия 2.66 не найдена —"
          " проверьте, тот ли файл в репо")
    FAIL += 1

# ================= postgen.py =================
pg = load("postgen.py")
r = []

# Точный текущий вид блока (как записал патч 265b)
OLD_W2 = '''        words = [w for w in raw[:dm.start()].split()
                 if NAMEW.fullmatch(w)
                 and w != "Фото"]
        if len(words) < 2:
            continue'''
NEW_W2 = '''        pre = raw[:dm.start()]
        pre = re.sub(r'!\\[[^\\]]*\\]\\([^)]*\\)', ' ', pre)
        pre = re.sub(r'\\[([^\\]]*)\\]\\([^)]*\\)', r'\\1', pre)
        words = [w for w in pre.split() if NAMEW.fullmatch(w)]
        print('| ЗАЯВКА:', raw.strip()[:160])
        if len(words) < 2:
            continue'''
if OLD_W2 in pg:
    pg = pg.replace(OLD_W2, NEW_W2)
    r.append("[ OK ] заявка: картинки вычищаются до выбора слов,"
             " фильтр 'Фото' убран, сырые строки в лог")
elif NEW_W2 in pg:
    r.append("[SKIP] заявка — уже применена")
else:
    FAIL += 1
    r.append("[FAIL] блок words в ожидаемом виде не найден")

if "v1.8 (27.12.2026)" in pg:
    r.append("[SKIP] версия постгена — уже 1.8")
elif "v1.6 (27.12.2026)" in pg:
    pg = pg.replace("v1.6 (27.12.2026)", "v1.8 (27.12.2026)", 1)
    r.append("[ OK ] версия постгена -> v1.8")
else:
    r.append("[SKIP] строка версии постгена не распознана —"
             " версия могла смениться, не критично")

print("---- postgen.py ----")
for x in r:
    print(x)
if not save("postgen.py", pg, "postgen.py.bak-1.6"):
    FAIL += 1

print("=" * 60)
print("Итог: FAIL =", FAIL)
sys.exit(0 if FAIL == 0 else 1)
