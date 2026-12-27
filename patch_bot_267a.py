# -*- coding: utf-8 -*-
"""patch_bot_267a.py — единый патч заявки по реальной разметке
(дамп diag/app_our_fc.md). Причина потери фамилий: IMG_MD_CLEAN
захватывает '[![Фото игрока](url)\\<br>\\<br>Фамилия' целиком —
фамилия стоит до первого пробела после картинки и гибнет вместе
с конструкцией. Правки:

postgen.py:
  1. IMG_MD_CLEAN -> шаблон, который убирает ТОЛЬКО саму картинку
     '!\\[...\\](...)' — имя остаётся в строке в любом случае
     (заодно исчезает FutureWarning про nested set);
  2. в блоке выбора слов: вычистка \\<br> и остаточных ссылок,
     печать в лог уже очищенной строки (виден результат, а не сырье);
  3. версия постгена -> v2.0.

bot.py не трогается: состав в v2.66 распознаётся.

Запуск рядом с postgen.py:  python patch_bot_267a.py"""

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


def find_call_end(src, i):
    """i — индекс '('; возвращает индекс парной ')' или -1.
    Строковые литералы и комментарии пропускаются."""
    depth = 0
    n = len(src)
    while i < n:
        c = src[i]
        if c == "#":
            j = src.find("\n", i)
            if j < 0:
                return -1
            i = j + 1
            continue
        if c in "'\"":
            if src[i:i + 3] in ("'''", '"""'):
                q3 = src[i:i + 3]
                end = src.find(q3, i + 3)
                if end < 0:
                    return -1
                i = end + 3
                continue
            q = c
            j = i + 1
            while j < n:
                if src[j] == "\\":
                    j += 2
                    continue
                if src[j] == q:
                    break
                j += 1
            if j >= n:
                return -1
            i = j + 1
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


# ================= postgen.py =================
pg = load("postgen.py")
r = []

# --- 1. IMG_MD_CLEAN: только картинка, имя не трогаем ---
MARK = "IMG_MD_CLEAN = re.compile("
i = pg.find(MARK)
if i < 0:
    FAIL += 1
    r.append("[FAIL] IMG_MD_CLEAN не найден")
elif "IMG_MD_CLEAN = re.compile(r'!\\[[^\\]]*\\]\\([^)]*\\)')" in pg:
    r.append("[SKIP] IMG_MD_CLEAN — уже безопасная версия")
else:
    j = i + len(MARK) - 1  # на '('
    end = find_call_end(pg, j)
    if end < 0:
        FAIL += 1
        r.append("[FAIL] не нашёл конец определения IMG_MD_CLEAN")
    else:
        new_def = "IMG_MD_CLEAN = re.compile(r'!\\[[^\\]]*\\]\\([^)]*\\)')"
        pg = pg[:i] + new_def + pg[end + 1:]
        r.append("[ OK ] IMG_MD_CLEAN: убирает только картинку,"
                 " имя игрока сохраняется")

# --- 2. блок выбора слов: чистим \\<br> и печатем очищенное ---
OLD_W = '''        pre = raw[:dm.start()]
        pre = re.sub(r'!\\[[^\\]]*\\]\\([^)]*\\)', ' ', pre)
        pre = re.sub(r'\\[([^\\]]*)\\]\\([^)]*\\)', r'\\1', pre)
        words = [w for w in pre.split() if NAMEW.fullmatch(w)]
        print('| ЗАЯВКА:', raw.strip()[:160])
        if len(words) < 2:
            continue'''
NEW_W = '''        pre = raw[:dm.start()]
        pre = re.sub(r'!\\[[^\\]]*\\]\\([^)]*\\)', ' ', pre)
        pre = re.sub(r'\\[([^\\]]*)\\]\\([^)]*\\)', r'\\1', pre)
        pre = re.sub(r'\\\\?<[a-zA-Z]+>', ' ', pre)
        pre = pre.replace('\\\\', '')
        words = [w for w in pre.split() if NAMEW.fullmatch(w)]
        print('| ЗАЯВКА:', pre.strip()[:160])
        if len(words) < 2:
            continue'''
if NEW_W in pg:
    r.append("[SKIP] блок выбора слов — уже применён")
elif OLD_W in pg:
    pg = pg.replace(OLD_W, NEW_W)
    r.append("[ OK ] блок выбора слов: вычистка \\<br> и экранирования,"
             " в лог печатается очищенная строка")
else:
    FAIL += 1
    r.append("[FAIL] блок выбора слов в ожидаемом виде не найден")

# --- 3. версия постгена ---
if "v2.0 (27.12.2026)" in pg:
    r.append("[SKIP] версия постгена — уже 2.0")
elif "v1.9 (27.12.2026)" in pg:
    pg = pg.replace("v1.9 (27.12.2026)", "v2.0 (27.12.2026)", 1)
    r.append("[ OK ] версия постгена -> v2.0")
elif "v1.8 (27.12.2026)" in pg:
    pg = pg.replace("v1.8 (27.12.2026)", "v2.0 (27.12.2026)", 1)
    r.append("[ OK ] версия постгена -> v2.0")
else:
    r.append("[SKIP] строка версии постгена не распознана")

print("---- postgen.py ----")
for x in r:
    print(x)
if not save("postgen.py", pg, "postgen.py.bak-1.9"):
    FAIL += 1

print("=" * 60)
print("Итог: FAIL =", FAIL)
sys.exit(0 if FAIL == 0 else 1)
