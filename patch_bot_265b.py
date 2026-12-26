# -*- coding: utf-8 -*-
"""patch_bot_265b.py — добивка v2.65: состав Firecrawl (записи
игроков '- 16' / '[![Фото](img)' / 'Имя' / 'ВР](url)' собираются в
одну строку) + вычистка альт-текста картинок 'Фото игрока' из
разбора заявки + дамп сырых строк заявки для отладки.

Запуск рядом с bot.py и postgen.py:
    python patch_bot_265b.py
Резервные копии: bot.py.bak-265a, postgen.py.bak-1.5"""

import io
import os
import shutil
import sys
import ast

OK = 0
FAIL = 0


def load(fn):
    if not os.path.exists(fn):
        print("[FAIL] файл не найден:", fn)
        sys.exit(1)
    return io.open(fn, encoding="utf-8").read()


def save(fn, src, bak):
    syntax_ok = True
    try:
        ast.parse(src)
    except SyntaxError as e:
        syntax_ok = False
        print("[FAIL] СИНТАКСИС в " + fn + ", строка " + str(e.lineno)
              + ": " + str(e.msg))
    if syntax_ok:
        if os.path.exists(bak) is False:
            shutil.copy2(fn, bak)
        with io.open(fn, "w", encoding="utf-8") as f:
            f.write(src)
        print("[ OK ] " + fn + " записан (" + str(len(src)) + " симв.),"
              " копия: " + bak)
    return syntax_ok


# ================= bot.py =================
src = load("bot.py")
r_bot = []

# 1. Новый джойнер записей игроков — добавляем перед _clean_name
JOINER = '''def _merge_entry_lines(md):
    """Склейка записи игрока Firecrawl в одну строку (v2.65b):
    строка номера ('- 16') + незакрытая ссылка ('[![Фото](img)') +
    строки имени и пометки ('Орлов Сергей', 'ВР') — до закрытия
    ссылки по счёту скобок. Результат: '- 16 [![Фото](img) Орлов
    Сергей ВР](url)' — под PAT_P с OPT_IMG."""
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
                if merged.count("[") <= merged.count("]"):
                    break
                j += 1
            out.append(merged)
            i = j + 1
            continue
        out.append(s)
        i += 1
    return "\\n".join(out)


def _clean_name(nm):'''
i = src.find("def _clean_name(nm):")
if i < 0:
    FAIL += 1
    r_bot.append("[FAIL] 1. маркер _clean_name не найден")
elif "_merge_entry_lines" in src:
    r_bot.append("[SKIP] 1. _merge_entry_lines уже есть")
else:
    src = src[:i] + JOINER + src[i + len("def _clean_name(nm):"):]
    r_bot.append("[ OK ] 1. _merge_entry_lines добавлен")

# 2. our_lineup: прогон через _merge_entry_lines
old_ol = '''        text2 = fc_fix_md(text)
        secs = parse_lineups(text2)
        if not secs:
            secs = parse_lineups(_merge_broken_links(text2))'''
new_ol = '''        text2 = fc_fix_md(text)
        secs = parse_lineups(text2)
        if not secs:
            secs = parse_lineups(_merge_entry_lines(text2))
        if not secs:
            secs = parse_lineups(
                _merge_entry_lines(_merge_broken_links(text2)))'''
if old_ol in src:
    src = src.replace(old_ol, new_ol)
    r_bot.append("[ OK ] 2. our_lineup использует _merge_entry_lines")
elif "_merge_entry_lines(text2)" in src:
    r_bot.append("[SKIP] 2. our_lineup уже пропатчен")
else:
    FAIL += 1
    r_bot.append("[FAIL] 2. фрагмент our_lineup не найден")

# 3. Дамп сырых строк заявки (для отладки 'Фото X')
old_sync = '''    fresh = parse_squad_stats(text or "")
    if fresh:'''
new_sync = '''    if not _DEBUG_DUMPED["lineups"]:
        _DEBUG_DUMPED["lineups"] = True
        print("---- СЫРЫЕ СТРОКИ ЗАЯВКИ (первые 40) ----")
        shown = 0
        for line in (text or "").splitlines():
            s = line.strip()
            if s:
                print("|", s[:160])
                shown += 1
            if shown >= 40:
                break
    fresh = parse_squad_stats(text or "")
    if fresh:'''
if old_sync in src:
    src = src.replace(old_sync, new_sync, 1)
    r_bot.append("[ OK ] 3. дамп сырых строк заявки добавлен")
elif "СЫРЫЕ СТРОКИ ЗАЯВКИ" in src:
    r_bot.append("[SKIP] 3. дамп уже есть")
else:
    FAIL += 1
    r_bot.append("[FAIL] 3. фрагмент sync не найден")

print("---- bot.py ----")
for r in r_bot:
    print(r)
if not save("bot.py", src, "bot.py.bak-265a"):
    FAIL += 1

# ================= postgen.py =================
pg_src = load("postgen.py")
r_pg = []

# 4. _clean_marks: вычистка альт-текста картинки
old_cm = '''    raw = re.sub(r"\\(\\s*К\\s*\\)", " ", raw)
    raw = re.sub(r"\\bВР\\b", " ", raw)
    raw = raw.replace("Капитан", " ")'''
new_cm = '''    raw = re.sub(r"\\(\\s*К\\s*\\)", " ", raw)
    raw = re.sub(r"\\bВР\\b", " ", raw)
    raw = re.sub(r"\\bФото\\b\\s*игрок\\S*", " ", raw)
    raw = re.sub(r"^\\s*Фото\\b", " ", raw)
    raw = raw.replace("Капитан", " ")'''
if old_cm in pg_src:
    pg_src = pg_src.replace(old_cm, new_cm)
    r_pg.append("[ OK ] 4. _clean_marks: 'Фото игрока' вычищается")
elif "Фото\\\\b" in pg_src or "\\\\bФото" in pg_src:
    r_pg.append("[SKIP] 4. уже применена")
else:
    FAIL += 1
    r_pg.append("[FAIL] 4. _clean_marks не найден")

# 5. parse_squad_stats: токен 'Фото' не считается именем
old_words = '''        words = [w for w in raw[:dm.start()].split() if NAMEW.fullmatch(w)]
        if len(words) < 2:
            continue'''
new_words = '''        words = [w for w in raw[:dm.start()].split()
                 if NAMEW.fullmatch(w)
                 and w != "Фото"]
        if len(words) < 2:
            continue'''
if old_words in pg_src:
    pg_src = pg_src.replace(old_words, new_words)
    r_pg.append("[ OK ] 5. 'Фото' исключён из имён")
elif 'and w != "Фото"' in pg_src:
    r_pg.append("[SKIP] 5. уже применена")
else:
    FAIL += 1
    r_pg.append("[FAIL] 5. фрагмент words не найден")

# 6. Версия постгена
pg_src = pg_src.replace('"""postgen.py', '"""postgen.py', 1)
old_ver = "v1.4 (27.12.2026)"
if "v1.6" not in pg_src:
    pg_src = pg_src.replace("v1.5 (27.12.2026)", "v1.6 (27.12.2026)", 1)
    r_pg.append("[ OK ] 6. версия постгена -> v1.6")

print("---- postgen.py ----")
for r in r_pg:
    print(r)
if not save("postgen.py", pg_src, "postgen.py.bak-1.5"):
    FAIL += 1

print("=" * 60)
print("Итог: FAIL =", FAIL, "— работаем дальше" if FAIL == 0
      else "— разбирайтесь по [FAIL]")
sys.exit(0 if FAIL == 0 else 1)
