# -*- coding: utf-8 -*-
"""patch_bot_265e.py — сводный патч v2.66.
Прошлые прогоны падали ДО шага коммита, поэтому правки в репо не
попали: в репозитории bot.py остался в состоянии после 265b, а
postgen.py — v1.6. Скрипт применяет всё заново:

bot.py:
  1. VERSION -> bot-2.66
  2. _merge_entry_lines: счёт незакрытых ссылок как '[' минус ']('
  3. our_lineup: склеенный текст разбирается первым
postgen.py:
  4. заявка: вычистка картинок до выбора слов, фильтр 'Фото' убран,
     дамп сырых строк заявки
  5. версия постгена -> v1.8

Запуск рядом с bot.py и postgen.py:  python patch_bot_265e.py"""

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


# ================= bot.py =================
src = load("bot.py")
r = []

if 'VERSION = "bot-2.66 (27.12.2026)"' in src:
    r.append("[SKIP] версия — уже 2.66")
elif 'VERSION = "bot-2.65 (27.12.2026)"' in src:
    src = src.replace('VERSION = "bot-2.65 (27.12.2026)"',
                      'VERSION = "bot-2.66 (27.12.2026)"', 1)
    r.append("[ OK ] версия -> 2.66")
else:
    FAIL += 1
    r.append("[FAIL] строка VERSION не найдена")

MERGE = '''def _merge_entry_lines(md):
    """Склейка записи игрока Firecrawl в одну строку (v2.66):
    '- 16' + '[![Фото](img)' + 'Имя' + 'ВР](url)' -> одна строка.
    Незакрытая ссылка — это '[' без парной '](', счёт ведём как
    количество '[' минус количество вхождений ']('."""
    if not md:
        return md
    out = []
    lines = md.splitlines()
    i = 0
    n = len(lines)
    while i < n:
        s = lines[i]
        if re.fullmatch(r"[-*]?\\s*\\d{1,2}\\s*", s.strip()):
            merged = s.strip()
            j = i + 1
            while j < n:
                merged += " " + lines[j].strip()
                if merged.count("[") - merged.count("](") <= 0:
                    break
                j += 1
            out.append(merged)
            i = j + 1
            continue
        out.append(s)
        i += 1
    return "\\n".join(out)


'''
i = src.find("def _merge_entry_lines(md):")
j = src.find("def _clean_name(nm):", i + 1) if i >= 0 else -1
if i < 0 or j < 0:
    FAIL += 1
    r.append("[FAIL] маркеры _merge_entry_lines не найдены")
elif 'merged.count("[") - merged.count("](")' in src[i:j]:
    r.append("[SKIP] _merge_entry_lines — уже новая версия")
else:
    src = src[:i] + MERGE + src[j:]
    r.append("[ OK ] _merge_entry_lines переписан (счёт '[' минус '](')")

OLD_OL = '''        text2 = fc_fix_md(text)
        secs = parse_lineups(text2)
        if not secs:
            secs = parse_lineups(_merge_entry_lines(text2))
        if not secs:
            secs = parse_lineups(
                _merge_entry_lines(_merge_broken_links(text2)))'''
NEW_OL = '''        text2 = fc_fix_md(text)
        secs = parse_lineups(
            _merge_entry_lines(_merge_broken_links(text2)))
        if not secs:
            secs = parse_lineups(text2)'''
if OLD_OL in src:
    src = src.replace(OLD_OL, NEW_OL)
    r.append("[ OK ] our_lineup: склеенный текст разбирается первым")
elif NEW_OL in src:
    r.append("[SKIP] our_lineup — уже применена")
else:
    FAIL += 1
    r.append("[FAIL] our_lineup — фрагмент не найден")

print("---- bot.py ----")
for x in r:
    print(x)
if not save("bot.py", src, "bot.py.bak-265e"):
    FAIL += 1

# ================= postgen.py =================
pg = load("postgen.py")
r2 = []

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
if NEW_W2 in pg:
    r2.append("[SKIP] заявка — уже применена")
elif OLD_W2 in pg:
    pg = pg.replace(OLD_W2, NEW_W2)
    r2.append("[ OK ] заявка: картинки вычищаются до выбора слов,"
              " фильтр 'Фото' убран, сырые строки в лог")
else:
    FAIL += 1
    r2.append("[FAIL] блок words в ожидаемом виде не найден")

if "v1.8 (27.12.2026)" in pg:
    r2.append("[SKIP] версия постгена — уже 1.8")
elif "v1.6 (27.12.2026)" in pg:
    pg = pg.replace("v1.6 (27.12.2026)", "v1.8 (27.12.2026)", 1)
    r2.append("[ OK ] версия постгена -> v1.8")
else:
    r2.append("[SKIP] строка версии постгена не распознана —"
              " не критично")

print("---- postgen.py ----")
for x in r2:
    print(x)
if not save("postgen.py", pg, "postgen.py.bak-1.6"):
    FAIL += 1

print("=" * 60)
print("Итог: FAIL =", FAIL)
sys.exit(0 if FAIL == 0 else 1)
