# -*- coding: utf-8 -*-
"""patch_bot_265.py — пакет правок v2.65 для bot.py одним запуском.

Что делает:
 1. Русская «и» -> and в напоминании за час (синтаксическая ошибка).
 2. VERSION -> bot-2.65 (27.12.2026).
 3. PAT_P: опциональная картинка внутри ссылки (OPT_IMG) — записи
    игроков Firecrawl вида '[![Фото](img) Имя Фамилия]'.
 4. BROKEN_LINK: терпит мусор ('| ', пробелы) перед '[](url)'.
 5. _events_zone + новый md_events: зона событий обрезается
    ('События матча' -> 'О турнире'), минута > 60 и счёт > 15
    отбрасываются, имена — прежде всего из ссылок на игроков.
 6. md_events_fc: минута > 60 отбрасывается, имена из ссылок,
    счёт > 15 отбрасывается, зона через _events_zone.
 7. post_events: счёт событий УЖЕ нормализован [наши, соперник] —
    двойная нормализация OUR_IS_HOME убрана (она переворачивала
    счёт в постах голов, когда мы гости).
 8. standings_block: двойной буллет «🔵 • » -> «🔵 ».
 9. Хвост main(): завершение живого цикла (sig-хэш, траты, застой,
    обход кэша) + блок __main__ — восстанавливается целиком.

Запуск: положить рядом с bot.py и выполнить
    python patch_bot_265.py
Скрипт делает резервную копию bot.py.bak-2.64 и проверяет синтаксис.
Идемпотентен: повторный запуск сообщит, что правки уже применены."""

import io
import os
import shutil
import sys
import ast

FN = "bot.py"
BAK = "bot.py.bak-2.64"

if not os.path.exists(FN):
    print("bot.py не найден рядом со скриптом — запустите из папки репо")
    sys.exit(1)

src = io.open(FN, encoding="utf-8").read()
report = []
n_fail = 0


def patch(name, old, new, expect=None):
    """Замена old -> new с проверкой количества вхождений."""
    global src, n_fail
    if new in src and old not in src:
        report.append("[SKIP] " + name + " — уже применена")
        return
    cnt = src.count(old)
    if cnt == 0:
        n_fail += 1
        report.append("[FAIL] " + name + " — не найдено: "
                      + old.splitlines()[0][:70])
        return
    if expect is not None and cnt != expect:
        n_fail += 1
        report.append("[FAIL] " + name + " — найдено " + str(cnt)
                      + " раз, ожидалось " + str(expect))
        return
    src = src.replace(old, new)
    report.append("[ OK ] " + name + " (" + str(cnt) + " вхожд.)")


# ---------- 1. «и» -> and ----------
patch("1. и -> and в напоминании",
      'elif LOCATION == "уточняется" и 0 < dt_min <= 62.5:',
      'elif LOCATION == "уточняется" and 0 < dt_min <= 62.5:')

# ---------- 2. версия ----------
patch("2. VERSION 2.64 -> 2.65",
      'VERSION = "bot-2.64 (27.12.2026)"',
      'VERSION = "bot-2.65 (27.12.2026)"')

# ---------- 3. PAT_P с OPT_IMG ----------
patch("3. PAT_P + OPT_IMG",
      '''PAT_P = re.compile(
    r"[-*]\\s+(\\d{1,2})\\s+" + LB + r"\\s*"
    + "(" + NAME + r")\\s+(" + NAME + r")"
    + r"([^" + RB + "]*)" + RB + LP
    + r"\\s*https://ollf\\.ru/player/", re.I)''',
      '''# Опциональная ссылка-картинка внутри текста ссылки (v2.65): запись
# игрока Firecrawl после склейки содержит '[![Фото](img) Имя Фамилия]'
OPT_IMG = ("!" + LB + "[^" + RB + "]*" + RB + LP + "[^" + RP + "]*" + RP)
PAT_P = re.compile(
    r"[-*]\\s+(\\d{1,2})\\s+" + LB + "(?:" + OPT_IMG + r")?\\s*"
    + "(" + NAME + r")\\s+(" + NAME + r")"
    + r"([^" + RB + "]*)" + RB + LP
    + r"\\s*https://ollf\\.ru/player/", re.I)''')

# ---------- 4. BROKEN_LINK с мусором ----------
patch("4. BROKEN_LINK (мусор перед [])",
      '''BROKEN_LINK = re.compile(
    r"\\[([^\\[\\]!][^\\[\\]]*)\\n\\s*\\[\\]\\(([^)]+)\\)")''',
      '''BROKEN_LINK = re.compile(
    r"\\[([^\\[\\]!][^\\[\\]]*)\\n\\s*[^\\[\\(\\n]*\\[\\]\\(([^)]+)\\)")''')

# ---------- 5. _events_zone + md_events ----------
MD_EVENTS_NEW = '''def _events_zone(md):
    """Зона событий в маркдауне: от 'События матча' до 'О турнире'
    (v2.65) — боковые блоки со счётом '40 20' и чужими командами
    не попадают в парсер."""
    zone = md or ""
    idx = zone.find("События матча")
    if idx > 0:
        zone = zone[idx:]
    end = zone.find("О турнире")
    if end > 0:
        zone = zone[:end]
    return zone


def md_events(md):
    """События в строчном формате (Jina, worker-HTML): минута, игроки
    и счёт в одной строке. v2.65: зона ограничена, минута > 60 и счёт
    > 15 отбрасываются (защита от боковых блоков страницы), имена
    берутся прежде всего из ссылок на игроков."""
    zone = _events_zone(md)
    out, score = [], [0, 0]
    for raw in zone.splitlines():
        s = raw.strip()
        # События идут списком и таблицей — снимаем ячейки
        if "|" in s:
            s = s.replace("|", " ").strip()
        m = TIME_PAT.search(s)
        if not m:
            continue
        sec = int(m.group(2)) if m.group(2) else 0
        minute = int(m.group(1)) + (1 if sec > 0 else 0)
        if minute > 60:
            continue
        tstr = m.group(0)
        clean = IMG_MD.sub(" ", s)
        players = [mm.group(1).strip() for mm in re.finditer(
            LB + r"(" + NAME + r"\\s+" + NAME + r")" + RB + LP
            + r"\\s*https://ollf\\.ru/player/", clean)]
        if not players:
            players = [c.strip() for c in find_brackets(clean)
                       if NAME_RE.fullmatch(c.strip())]
        if not players:
            players = [p.group(0)
                       for p in NAME_RE.finditer(clean[m.end():])]
        low = s.lower()
        scoring = None
        ms = SCORE_END.search(s)
        if not ms:
            for ms in SCORE_ANY.finditer(clean):
                pass
        if ms:
            nh, na = int(ms.group(1)), int(ms.group(2))
            if nh > 15 or na > 15:
                ms = None
        if ms:
            nh, na = int(ms.group(1)), int(ms.group(2))
            if nh > score[0]:
                scoring = "home"
            elif na > score[1]:
                scoring = "away"
            score = [nh, na]
        if WORD_AUTOGOAL in low:
            et = "autogoal"
        elif any(w in low for w in CARD_RED):
            et = "red"
        elif any(w in low for w in CARD_YELLOW):
            et = "yellow"
        elif scoring:
            et = "goal"
        elif len(players) == 2:
            et = "subst"
        elif len(players) == 1:
            et = "card"
        else:
            et = "unknown"
            print("НЕОПОЗНАННОЕ СОБЫТИЕ (для отладки):", s[:500])
        out.append({"et": et, "minute": minute, "tstr": tstr,
                    "players": players, "score": score[:],
                    "scoring": scoring})
    return out


'''
i = src.find("def md_events(md):")
j = src.find("# Строка минуты Firecrawl-вкладки событий:", i + 1) \
    if i >= 0 else -1
if i < 0 or j < 0:
    n_fail += 1
    report.append("[FAIL] 5. md_events — маркеры не найдены")
elif "_events_zone" in src[i:j]:
    report.append("[SKIP] 5. md_events — уже применена")
else:
    src = src[:i] + MD_EVENTS_NEW + src[j:]
    report.append("[ OK ] 5. md_events заменён целиком (+ _events_zone)")

# ---------- 6. md_events_fc ----------
patch("6a. md_events_fc: минута > 60",
      '''        m = FC_MIN.match(s)
        if m:
            sec = int(m.group(2)) if m.group(2) else 0
            minute = int(m.group(1)) + (1 if sec > 0 else 0)
            if cur_min is not None and minute != cur_min and players \\''',
      '''        m = FC_MIN.match(s)
        if m:
            sec = int(m.group(2)) if m.group(2) else 0
            minute = int(m.group(1)) + (1 if sec > 0 else 0)
            if minute > 60:
                cur_min = None
                continue
            if cur_min is not None and minute != cur_min and players \\''')

patch("6b. md_events_fc: имена из ссылок",
      '''        names = [c.strip() for c in find_brackets(s)
                 if NAME_RE.fullmatch(c.strip())]
        if names:''',
      '''        names = [mm.group(1).strip() for mm in re.finditer(
            LB + r"(" + NAME + r"\\s+" + NAME + r")" + RB + LP
            + r"\\s*https://ollf\\.ru/player/", s)]
        if not names:
            names = [c.strip() for c in find_brackets(s)
                     if NAME_RE.fullmatch(c.strip())]
        if names:''')

patch("6c. md_events_fc: счёт > 15",
      '''        sm = re.search(r"\\b(\\d{1,2})\\s*:\\s*(\\d{1,2})\\b", s)
        if sm and not names:
            sc = [int(sm.group(1)), int(sm.group(2))]''',
      '''        sm = re.search(r"\\b(\\d{1,2})\\s*:\\s*(\\d{1,2})\\b", s)
        sc = None
        if sm and not names:
            sc = [int(sm.group(1)), int(sm.group(2))]
            if sc[0] > 15 or sc[1] > 15:
                sc = None
        if sc:''')

patch("6d. md_events_fc: зона",
      '''    zone = md
    idx = md.find("События матча")
    if idx > 0:
        zone = md[idx:]
    zone = _merge_broken_links(fc_fix_md(zone))''',
      '''    zone = _events_zone(md)
    zone = _merge_broken_links(fc_fix_md(zone))''')

# ---------- 7. post_events без двойной нормализации ----------
patch("7a. post_events: гол (2 вхождения)",
      '''our, opp = ((cur[0], cur[1]) if OUR_IS_HOME
                                else (cur[1], cur[0]))''',
      "our, opp = cur[0], cur[1]", expect=2)

patch("7b. post_events: трекинг we_led",
      "o, p = (cur[0], cur[1]) if OUR_IS_HOME else (cur[1], cur[0])",
      "o, p = cur[0], cur[1]")

# ---------- 8. буллет ----------
patch("8. standings_block: без двойного буллета",
      'return "• " + s', "return s")

# ---------- 9. хвост main() ----------
TAIL = '''            sig = hashlib.md5(
                nproto.encode("utf-8", "ignore")).hexdigest()
            if sig == prev_sig:
                stale_rounds += 1
            else:
                stale_rounds = 0
            prev_sig = sig
        if _KEY_SPENDS["n"]:
            print("Трат ключа Jina за прогон:", _KEY_SPENDS["n"])
        if _FC_SPENDS["n"]:
            print("Трат Firecrawl за прогон:", _FC_SPENDS["n"])
        if stale_rounds >= 3:
            stale_rounds = 0
            force_bypass = True
            print("Страницы не меняются 3 итерации — следующая перечитка"
                  " с обходом кэша")


if __name__ == "__main__":
    try:
        if MODE == "test_live":
            replay_full()
        else:
            main()
    except Exception:
        print(traceback.format_exc())
        try:
            st = load_state()
            last_err = st.get("last_err_ts", 0)
            if time.time() - last_err > 3600:
                send("🚨 Ошибка бота:\\n<pre>"
                     + esc(traceback.format_exc()[-2500:]) + "</pre>")
                st["last_err_ts"] = time.time()
                save_state(st)
        except Exception:
            print("Не удалось отправить отчёт об ошибке")
        raise
'''
idx = src.rfind("\n            sig =")
if idx < 0:
    n_fail += 1
    report.append("[FAIL] 9. хвост main — строка 'sig =' не найдена")
else:
    src = src[:idx] + "\n" + TAIL
    report.append("[ OK ] 9. хвост main() восстановлен")

# ---------- проверка и запись ----------
syntax_ok = True
try:
    ast.parse(src)
except SyntaxError as e:
    syntax_ok = False
    n_fail += 1
    report.append("[FAIL] СИНТАКСИС: строка " + str(e.lineno) + ": "
                  + str(e.msg))

print("=" * 60)
for r in report:
    print(r)
print("=" * 60)
if syntax_ok:
    shutil.copy2(FN, BAK)
    with io.open(FN, "w", encoding="utf-8") as f:
        f.write(src)
    print("SYNTAX OK — файл записан,", len(src), "символов")
    print("Резервная копия:", BAK)
else:
    print("Синтаксис сломан — файл НЕ записан, правок не применено")
    sys.exit(1)
