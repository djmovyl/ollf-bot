# -*- coding: utf-8 -*-
"""patch_bot_265c.py — v2.66: честный счёт незакрытых ссылок в
_merge_entry_lines (состав Firecrawl), приоритет склеенного текста
в our_lineup, вычистка картинок из заявки до разбора + дамп сырых
строк заявки в лог.

Запуск рядом с bot.py и postgen.py:
    python patch_bot_265c.py"""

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


def wrap_calls(src, fname, report):
    """Оборачивает все вызовы parse_squad_stats(...) очисткой
    картинок перед разбором. Сканирует скобки честно, до парной."""
    if fname == "bot.py":
        wrapper = 'parse_squad_stats(IMG_MD.sub(" ", %s))'
    else:
        wrapper = ("parse_squad_stats(re.sub(r'!\\[[^\\]]*\\]\\([^)]*\\)',"
                   " ' ', %s))")
    pos, n = 0, 0
    while True:
        idx = src.find("parse_squad_stats(", pos)
        if idx < 0:
            break
        j = idx + len("parse_squad_stats(")
        depth, k = 0, j
        closed = False
        while k < len(src):
            c = src[k]
            if c == "(":
                depth += 1
            elif c == ")":
                if depth == 0:
                    closed = True
                    break
                depth -= 1
            k += 1
        if not closed:
            report.append("[FAIL] скобки в вызове parse_squad_stats")
            pos = idx + 18
            continue
        arg = src[j:k]
        if arg.strip() == "" or arg.strip().startswith("re.sub(") \
                or arg.strip().startswith("IMG_MD"):
            pos = k + 1
            continue
        new_call = wrapper % arg
        src = src[:idx] + new_call + src[k + 1:]
        n += 1
        pos = idx + len(new_call)
    if n:
        report.append("[ OK ] вычистка картинок: " + str(n)
                      + " вызов(ов) в " + fname)
    else:
        report.append("[SKIP] вызовы parse_squad_stats в " + fname
                      + " уже обёрнуты")
    return src


# ================= bot.py =================
src = load("bot.py")
r_bot = []

# --- версия 2.65 -> 2.66 ---
if 'VERSION = "bot-2.66 (27.12.2026)"' in src:
    r_bot.append("[SKIP] версия — уже 2.66")
elif 'VERSION = "bot-2.65 (27.12.2026)"' in src:
    src = src.replace('VERSION = "bot-2.65 (27.12.2026)"',
                      'VERSION = "bot-2.66 (27.12.2026)"', 1)
    r_bot.append("[ OK ] версия -> 2.66")
else:
    r_bot.append("[FAIL] строка VERSION не найдена")

# --- _merge_entry_lines целиком ---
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
    r_bot.append("[FAIL] маркеры _merge_entry_lines не найдены")
elif "']('" in src[i:j]:
    r_bot.append("[SKIP] _merge_entry_lines — уже новая версия")
else:
    src = src[:i] + MERGE + src[j:]
    r_bot.append("[ OK ] _merge_entry_lines переписан (счёт '[' минус '](')")

# --- our_lineup: склеенный текст первым ---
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
    r_bot.append("[ OK ] our_lineup: склеенный текст разбирается первым")
elif NEW_OL in src:
    r_bot.append("[SKIP] our_lineup — уже применена")
else:
    FAIL += 1
    r_bot.append("[FAIL] our_lineup — фрагмент не найден")

src = wrap_calls(src, "bot.py", r_bot)

print("---- bot.py ----")
for r in r_bot:
    print(r)
if not save("bot.py", src, "bot.py.bak-265c"):
    FAIL += 1

# ================= postgen.py =================
pg_src = load("postgen.py")
r_pg = []

# --- вычистка картинок и ссылок из строки перед выбором слов + дамп ---
OLD_W = '''        words = [w for w in raw[:dm.start()].split() if NAMEW.fullmatch(w)]
        if len(words) < 2:
            continue'''
NEW_W = '''        pre = raw[:dm.start()]
        pre = re.sub(r'!\\[[^\\]]*\\]\\([^)]*\\)', ' ', pre)
        pre = re.sub(r'\\[([^\\]]*)\\]\\([^)]*\\)', r'\\1', pre)
        words = [w for w in pre.split() if NAMEW.fullmatch(w)]
        print('| ЗАЯВКА:', raw.strip()[:160])
        if len(words) < 2:
            continue'''
if OLD_W in pg_src:
    pg_src = pg_src.replace(OLD_W, NEW_W)
    r_pg.append("[ OK ] заявка: картинки вычищаются до выбора слов,"
                " сырые строки печатаются в лог")
elif NEW_W in pg_src:
    r_pg.append("[SKIP] заявка — уже применена")
else:
    FAIL += 1
    r_pg.append("[FAIL] фрагмент words не найден")

pg_src = wrap_calls(pg_src, "postgen.py", r_pg)

if "v1.6 (27.12.2026)" in pg_src:
    pg_src = pg_src.replace("v1.6 (27.12.2026)", "v1.7 (27.12.2026)", 1)
    r_pg.append("[ OK ] версия постгена -> v1.7")
elif "v1.7" in pg_src:
    r_pg.append("[SKIP] версия постгена — уже 1.7")
else:
    r_pg.append("[SKIP] строка версии постгена не найдена")

print("---- postgen.py ----")
for r in r_pg:
    print(r)
if not save("postgen.py", pg_src, "postgen.py.bak-1.6"):
    FAIL += 1

print("=" * 60)
print("Итог: FAIL =", FAIL)
sys.exit(0 if FAIL == 0 else 1)
