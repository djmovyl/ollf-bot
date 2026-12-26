# -*- coding: utf-8 -*-
"""Пятничный пост «Соперник недели» — отдельный runner.
bot.py не изменяется: загрузчики, парсеры и send() переиспользуются
через import bot. Режим задаётся окружением:
  prod      — пост уходит в CHANNEL_2 + CHANNEL_3 (маршруты bot.py);
  test_log  — только лог (ручная отладка парсеров).
Состояние: opponent_state.json (флаг отправки, только prod),
player_numbers.json (база игровых номеров), h2h_years.json (годы
матчей истории) и tables_cache.json (турнирная таблица, TTL 24 ч).

v1.32: match_page_info ищет дату в первых 6000 символах страницы и
печатает фрагмент начала маркдауна, если дат нет вовсе; окно поиска
даты в team_results расширено (80 строк вверх, 20 вниз — пять
последних матчей и полная форма); в пост выводится отображаемое имя
соперника без хвоста ' Казань'; при отсутствии даты, но наличии
времени/площадки строка выводится с эмодзи часов.
v1.31: match_page_info собирает ВСЕ даты в шапке страницы матча и
выбирает ближайшую будущую; ключ месяца читается через .get
с запасным словарём. _clean_name схлопывает повторяющиеся
последовательности в именах из разорванных ссылок.
v1.30: соперник определяется по team_id из строки календаря. Дата и
время матча берутся со страницы матча, в пост добавлена строка с
датой/временем/площадкой. team_results: пары команд ищутся в окне
вокруг ссылки матча, дедуп по id матча.
v1.29: окно времени/площадки 20 вверх/5 вниз, дата ищется и вниз до
15 строк, «- Не задано» отбрасывается.
v1.28: standings разбираются блоками формата Firecrawl. В «Личных
встречах» пустые строки не старят дату (порог 12).
v1.27: экранирование Firecrawl снимается циклом до стабильности,
вложенные ссылки-картинки разворачиваются, имена команд чистятся,
сбои сохранения кэшей печатают текст исключения."""

import os
import re
import json
import time
import traceback
from datetime import datetime

MODE = os.environ.get("OPP_MODE", "prod").strip().strip('"')
os.environ["BOT_MODE"] = MODE
import bot

VERSION = "opponent-1.32 (26.12.2026)"
OWN_STATE = "opponent_state.json"
NUMBERS_FILE = "player_numbers.json"
YEARS_FILE = "h2h_years.json"
TABLES_FILE = "tables_cache.json"
TABLES_TTL = 24 * 3600
TOURN_ID = bot.CALENDAR_URL.split("/tournament/")[1].split("/")[0]
FORM_BADGE = {"В": "✅", "Н": "➖", "П": "❌"}
OUR_ALIASES = ("itprovider", "айти")
LINK_RE = re.compile(r"!?\[([^\]]+)\]\([^)]*\)")
OUR_TEAM_ID = getattr(bot, "OUR_TEAM_ID", 1381365)

MONTH_GEN = {1: "января", 2: "февраля", 3: "марта", 4: "апреля",
             5: "мая", 6: "июня", 7: "июля", 8: "августа",
             9: "сентября", 10: "октября", 11: "ноября",
             12: "декабря"}

# --- Очистка маркдауна Firecrawl (идемпотентна) --------------------

FC_UNWRAP = re.compile(r"\[?!\[([^\]]*)\]\([^)]*\)\]?\(([^)]+)\)")
ESC_MD = re.compile(r"\\([\-\.\|!\(\)\[\]\#_\*\~\>\+\,\;\:\/\"\' ])")
DUP_SEQ = re.compile(r"\b(.+?)\s+\1\b")


def fc_md_clean(s):
    """Маркдаун Firecrawl -> вид парсеров. Цикл до стабильности:
    1) бэкслэш-эскейпы снимаются повторно — Firecrawl экранирует
       двойными бэкслэшами ('\\\\[' -> '[' за два прохода);
    2) затем разворачиваются вложенные ссылки-картинки, включая
       ломаную форму без открывающей скобки внешней ссылки:
       '[![A](u)](v)' и '![A](u)](v)' -> '[A](v)'.
    Идемпотентно: повторный вызов ничего не меняет."""
    if not s:
        return s
    for _ in range(6):
        new = re.sub(r"\\\s*\n", "\n", s)
        new = ESC_MD.sub(r"\1", new)
        new = FC_UNWRAP.sub(
            lambda m: "[" + m.group(1).strip() + "](" + m.group(2) + ")",
            new)
        if new == s:
            break
        s = new
    return s


def _clean_name(nm):
    """Имя команды: бэкслэши/скобки в пробелы, схлопывание пробелов
    и повторяющихся последовательностей ('Банк ДОМ.РФ Банк ДОМ.РФ
    Казань' -> 'Банк ДОМ.РФ Казань')."""
    s = nm.replace("\\", " ")
    s = re.sub(r"[!\[\]\(\)]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    for _ in range(3):
        new = DUP_SEQ.sub(r"\1", s)
        if new == s:
            break
        s = new
    return s


# --- Локальные парсеры команд (по team_id) -------------------------

LOCAL_TEAM_LINK = re.compile(
    r"\[([^\]!]+?)\]\(https://ollf\.ru/tournament/\d+/"
    r"teams/application\?team_id=(\d+)")


def _name_ok(nm):
    low = nm.lower()
    return (nm and not nm.startswith("!") and "image" not in low
            and not low.endswith((".png", ".jpg")) and len(nm) > 1)


def _pairs_in(text):
    """Пары (имя, team_id) из текста, в порядке следования."""
    pairs = []
    for pm in LOCAL_TEAM_LINK.finditer(text):
        nm = _clean_name(pm.group(1))
        if _name_ok(nm) and (nm, pm.group(2)) not in pairs:
            pairs.append((nm, pm.group(2), pm.start(), pm.end()))
    return pairs


def _teams_around_anchor(win, anchor, our_tid):
    """Пары команд вокруг якоря (позиции ссылки матча): последняя
    пара ДО якоря — хозяин, первая ПОСЛЕ — гость."""
    before = [p for p in _pairs_in(win) if p[3] <= anchor]
    after = [p for p in _pairs_in(win) if p[2] >= anchor]
    home = before[-1] if before else None
    away = after[0] if after else None
    our = home if home and home[1] == str(our_tid) else \
        (away if away and away[1] == str(our_tid) else None)
    opp = None
    if our is home:
        opp = away
    elif our is away:
        opp = home
    return home, away, our, opp


def parse_teams_local(md):
    """Наша команда — по OUR_TEAM_ID, соперник — из той же строки
    с ссылкой match/ либо первая другая. (None, None) — не сработал."""
    if not md:
        return None, None
    pairs = [(nm, tid) for nm, tid, _, _ in _pairs_in(md)]
    ours = [p for p in pairs if p[1] == str(OUR_TEAM_ID)]
    if not ours:
        return None, None
    our_name, our_id = ours[0]
    for line in md.splitlines():
        if our_name in line and "ollf.ru/match/" in line:
            for nm, tid in pairs:
                if tid != our_id and nm in line:
                    return our_name, nm
    for nm, tid in pairs:
        if tid != our_id:
            return our_name, nm
    return our_name, None


def parse_team_ids_local(md):
    ids = {}
    for nm, tid, _, _ in _pairs_in(md):
        if _name_ok(nm) and nm not in ids:
            ids[nm] = int(tid)
    return ids


def fetch_md(url, must_contain=None):
    raw = bot.jina(url, must_contain=must_contain)
    return fc_md_clean(raw) or None


def fetch_html(url):
    return bot.jina_full_html(url) or None


def tables_text_cached():
    """Турнирная таблица с кэшем на 24 часа — самая тяжёлая страница.
    Кэш хранит уже очищенный текст; после смены формата скачивания
    старый кэш протухает — удаляется вручную."""
    try:
        with open(TABLES_FILE) as f:
            c = json.load(f)
        age = time.time() - c.get("ts", 0)
        if age < TABLES_TTL and c.get("md"):
            print("Таблица: из кэша (возраст", int(age // 3600), "ч)")
            return c["md"]
    except Exception:
        pass
    turl = "https://ollf.ru/tournament/" + TOURN_ID + "/tables"
    md = fetch_md(turl)
    if md:
        try:
            with open(TABLES_FILE, "w") as f:
                json.dump({"ts": time.time(), "md": md}, f,
                          ensure_ascii=False)
            print("Таблица: кэш обновлён,", len(md), "символов")
        except Exception as e:
            print("Не удалось сохранить кэш таблицы:", e)
    return md


# --- Локальный разбор standings -------------------------------------
# Формат Firecrawl подтверждён дампом tables_cache.json:
# - 11
# [Лого команды
# FC ITPROVIDER
# Казань](...team_id=1381365)
# 9
# 2
# 4
# 3
# 22 - 44
# 10
#   - [В](...)

STAND_BLOCK = re.compile(
    r"-\s*(\d{1,2})\s*\n\s*\[Лого команды\s*\n([^\]]+)\]"
    r"\([^)]*team_id=(\d+)\)\s*\n"
    r"(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+"
    r"(\d{1,3})\s*-\s*(\d{1,3})\s+(\d{1,3})")

BEFORE_NUM8 = re.compile(
    r"(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})"
    r"\s+(\d{1,3})\s*[-–—]\s*(\d{1,3})\s+(\d{1,3})\s*$")
BEFORE_NUM7 = re.compile(
    r"(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})"
    r"\s+(\d{1,3})\s*[-–—]\s*(\d{1,3})\s+(\d{1,3})\s*$")
TEAM_NUM7 = re.compile(
    r"(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})"
    r"\s+(\d{1,3})\s*[-–—]\s*(\d{1,3})\s+(\d{1,3})")


def _strip_form_tokens(text):
    """Колонка формы Firecrawl: одиночные В/Н/П и дефисы между
    ними — выбрасываются из окна разбора."""
    out = []
    for t in text.split(" "):
        if t in ("", "-", "—", "–", "В", "Н", "П"):
            continue
        out.append(t)
    return " ".join(out)


def _team_row_local(clean, name):
    """Фолбэк-разбор строки таблицы по сплющенному тексту."""
    tries = [name]
    short = name.replace(" Казань", "").strip()
    if short and short != name:
        tries.append(short)
    last_seen = None
    for cand in tries:
        for m in re.finditer(re.escape(cand), clean):
            last_seen = m.start()
            before = clean[max(0, m.start() - 200): m.start()]
            pm = re.search(r"(\d{1,2})\s*$", before)
            place = int(pm.group(1)) if pm else None
            bm = BEFORE_NUM8.search(before)
            if bm:
                return {"place": int(bm.group(1)),
                        "games": int(bm.group(2)),
                        "gf": int(bm.group(6)),
                        "ga": int(bm.group(7)),
                        "pts": int(bm.group(8))}
            bm = BEFORE_NUM7.search(before)
            if bm and place is not None:
                return {"place": place,
                        "games": int(bm.group(1)),
                        "gf": int(bm.group(5)),
                        "ga": int(bm.group(6)),
                        "pts": int(bm.group(7))}
            after = _strip_form_tokens(clean[m.end(): m.end() + 120])
            fm = TEAM_NUM7.search(after)
            if fm:
                return {"place": place,
                        "games": int(fm.group(1)),
                        "gf": int(fm.group(5)),
                        "ga": int(fm.group(6)),
                        "pts": int(fm.group(7))}
    if last_seen is not None:
        print("СТРОКА НЕ РАСПОЗНАНА (для отладки), окно вокруг имени:",
              clean[max(0, last_seen - 60): last_seen + 250])
    return None


def _flatten_table(s):
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = s.replace("|", " ").replace("*", " ")
    return re.sub(r"\s+", " ", s)


def parse_standings_local(tmd, t1, t2):
    if not tmd:
        return {}
    if "не сформированы" in tmd:
        print("Таблица: этапы турнира не сформированы — блок опускаем")
        return {}
    res = {}
    matched = set()
    for m in STAND_BLOCK.finditer(tmd):
        row = {"place": int(m.group(1)),
               "games": int(m.group(4)),
               "gf": int(m.group(8)),
               "ga": int(m.group(9)),
               "pts": int(m.group(10))}
        nm = _clean_name(m.group(2))
        for team in (t1, t2):
            if team in matched:
                continue
            tu, nu = team.upper(), nm.upper()
            if tu in nu or nu in tu:
                res[team] = row
                matched.add(team)
                print("Таблица (блок):", team, "->", row)
                break
    if len(res) >= 2:
        return res
    clean = _flatten_table(tmd)
    for team in (t1, t2):
        if team in res:
            continue
        r = _team_row_local(clean, team)
        if r:
            res[team] = r
            print("Таблица (фолбэк):", team, "->", r)
        else:
            print("Таблица: строка не найдена для", team)
    return res


def load_own():
    try:
        with open(OWN_STATE) as f:
            return json.load(f)
    except Exception:
        return {}


def save_own(s):
    try:
        with open(OWN_STATE, "w") as f:
            json.dump(s, f)
    except Exception as e:
        print("Не удалось сохранить состояние:", e)


def load_numbers():
    try:
        with open(NUMBERS_FILE) as f:
            return json.load(f)
    except Exception:
        return {}


def save_numbers(d):
    try:
        with open(NUMBERS_FILE, "w") as f:
            json.dump(d, f, ensure_ascii=False)
    except Exception as e:
        print("Не удалось сохранить базу номеров:", e)


def load_years():
    try:
        with open(YEARS_FILE) as f:
            return {str(k): int(v) for k, v in json.load(f).items()}
    except Exception:
        return {}


def save_years(d):
    try:
        with open(YEARS_FILE, "w") as f:
            json.dump(d, f)
    except Exception as e:
        print("Не удалось сохранить годы матчей:", e)


def num_str(x):
    return format(x, ".1f").replace(".", ",")


def h2h_year_of(md):
    if not md:
        return None
    m = re.search(
        r"\d{1,2}\s+(?:янв|фев|мар|апр|ма[йя]|июн|июл|авг|сент"
        r"|окт|нояб|дек)[а-яё]*\.?,?\s+(20\d{2})\b", md, re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"\b\d{1,2}\.\d{1,2}\.(20\d{2})\b", md)
    if m:
        return int(m.group(1))
    m = re.search(r"\b(20\d{2})-\d{1,2}-\d{1,2}\b", md)
    if m:
        return int(m.group(1))
    return None


MONTH_NUM_FALLBACK = {"янв": 1, "фев": 2, "мар": 3, "апр": 4,
                      "май": 5, "мая": 5, "июн": 6, "июл": 7,
                      "авг": 8, "сен": 9, "сент": 9, "окт": 10,
                      "ноя": 11, "нояб": 11, "дек": 12}


def match_page_info(md, today):
    """Дата и время со страницы матча ('27 декабря / 13:50').
    Дат в тексте может быть несколько (виджеты прошлых матчей) —
    выбираем ближайшую будущую, иначе первую. Год на странице не
    указан — ближайший будущий. Если даты нет вовсе — печать
    фрагмента для отладки."""
    if not md:
        return None, None
    head = md[:6000]
    tm = re.search(r"\b(\d{1,2}):(\d{2})\b", head)
    time_t = (int(tm.group(1)), int(tm.group(2))) if tm else None
    dm_re = re.compile(r"\b(\d{1,2})\s+([а-яё]+)\b", re.I)
    dates = []
    for dm in dm_re.finditer(head):
        key = dm.group(2).lower().strip().rstrip(".,;: ")
        mon = MONTH_GEN.get(key)
        if mon is None:
            mon = MONTH_NUM_FALLBACK.get(key[:4])
        if mon is None:
            continue
        try:
            day = int(dm.group(1))
        except ValueError:
            continue
        if day > 31:
            continue
        if mon < today.month or (mon == today.month
                                 and day < today.day):
            year = today.year + 1
        else:
            year = today.year
        dates.append((year, mon, day))
    if not dates:
        print("Дата матча: не найдена на странице (для отладки), "
              "начало маркдауна:")
        print(md[:600].replace("\n", " ¶ "))
        return None, time_t
    future = [d for d in dates
              if d >= (today.year, today.month, today.day)]
    return (min(future) if future else dates[0]), time_t


def find_our_match_local(cal_md, today):
    """Поиск нашего матча в календаре: дата до 40 строк вверх и до
    15 вниз, время и площадка в окне 20 вверх/5 вниз. Соперник —
    по team_id из пар вокруг ссылки матча в окне строки. Возвращает
    (url, date, time, venue, opp_name, opp_tid)."""
    cands = []
    lines = cal_md.splitlines()
    weekdays = getattr(bot, "WEEKDAYS_RU", ())
    months = getattr(bot, "MONTHS_RU", ())
    for i, raw in enumerate(lines):
        s = raw.strip()
        if bot.OUR_KEY not in s or "ollf.ru/match/" not in s:
            continue
        m = re.search(r"match/(\d+)", s)
        if not m:
            continue
        lo, hi = max(0, i - 20), min(len(lines), i + 5)
        win = "\n".join(lines[lo:hi])
        anchor = win.find("https://ollf.ru/match/" + m.group(1) + ")")
        home, away, our_p, opp_p = \
            _teams_around_anchor(win, anchor, OUR_TEAM_ID)
        opp_name = opp_p[0] if opp_p else None
        opp_tid = opp_p[1] if opp_p else None
        # время/площадка: окно 20 строк вверх, 5 вниз
        nb = [(j, lines[j].strip()) for j in range(lo, hi)
              if lines[j].strip()]
        ctx = " | ".join(x for _, x in nb)
        tm = re.search(r"\b(\d{1,2}):(\d{2})\b", ctx)
        date = None
        date_src = None
        for j in range(i, max(-1, i - 40), -1):
            date = bot.line_date(lines[j].strip(), today)
            if date:
                date_src = lines[j].strip()[:100]
                break
        if date is None:
            for j in range(i + 1, min(len(lines), i + 16)):
                date = bot.line_date(lines[j].strip(), today)
                if date:
                    date_src = lines[j].strip()[:100] + " (ниже)"
                    break
        # Площадка: короткая строка без цифр/скобок; отбрасываем
        # строки-тексты разорванных ссылок (след. строка с '](')
        s_words = set(re.findall(r"[а-яёa-z0-9.]{3,}", s.lower()))
        venue = None
        for k, (j, x) in enumerate(nb):
            if j == i or x == s:
                continue
            if "[" in x or "(" in x or re.search(r"\d", x):
                continue
            if len(x.split()) > 3:
                continue
            low = x.lower()
            if low.startswith("-") or "не задано" in low:
                continue
            if low in bot.CITY_WORDS or low in weekdays \
                    or low in months:
                continue
            nxt = nb[k + 1][1] if k + 1 < len(nb) else ""
            if "](" in nxt:
                continue  # текст разорванной ссылки на команду
            toks = re.findall(r"[а-яёa-z0-9.]{3,}", low)
            if any(t in s_words for t in toks):
                continue
            if any(w in ("лого", "команды") for w in low.split()):
                continue
            venue = x
            break
        print("Кандидат календаря:", s[:80], "| дата:", date,
              "| время:", tm.group(0) if tm else None,
              "| площадка:", venue,
              "| соперник:", opp_name, "| opp_tid:", opp_tid,
              "| будущий:", "- : -" in ctx)
        if date_src:
            print("  дата из строки:", date_src)
        cands.append({"url": "https://ollf.ru/match/" + m.group(1),
                      "line": s, "date": date,
                      "time": (int(tm.group(1)), int(tm.group(2)))
                              if tm else None,
                      "venue": venue,
                      "opp_name": opp_name, "opp_tid": opp_tid,
                      "upcoming": "- : -" in ctx})
    if not cands:
        url, d, t, v = bot.find_our_match(cal_md, today)
        return url, d, t, v, None, None
    tk = (today.year, today.month, today.day)
    today_pool = [c for c in cands if c["date"] == tk]
    if today_pool:
        pick = ([c for c in today_pool if c["upcoming"]]
                or today_pool)[0]
    else:
        future = sorted([c for c in cands
                         if c["date"] and c["date"] > tk],
                        key=lambda c: c["date"])
        if not future:
            upcoming_nodate = [c for c in cands if c["upcoming"]]
            if not upcoming_nodate:
                print("В календаре нет нашего матча ни на сегодня, "
                      "ни в будущем (кандидатов:", len(cands), ")")
                return "", None, None, None, None, None
            pick = upcoming_nodate[0]
        else:
            pick = future[0]
    print("Строка календаря:", pick["line"][:300])
    print("Дата из календаря:", pick["date"], "| время:",
          pick["time"], "| площадка:", pick["venue"],
          "| соперник:", pick["opp_name"], "| opp_tid:",
          pick["opp_tid"])
    return (pick["url"], pick["date"], pick["time"], pick["venue"],
            pick["opp_name"], pick["opp_tid"])


def team_results(cal_md, name, today, limit=5):
    """Прошедшие матчи команды из календаря Firecrawl: пары команд
    ищутся в окне вокруг ссылки матча — последняя пара ДО счёта
    (хозяин), первая ПОСЛЕ (гость). Дедуп по id матча. Окно поиска
    даты: 80 строк вверх, 20 вниз."""
    out = []
    seen = set()
    tk = (today.year, today.month, today.day)
    lines = cal_md.splitlines()
    tu = name.upper()
    for i, raw in enumerate(lines):
        s = raw.strip()
        if "ollf.ru/match/" not in s:
            continue
        if "- : -" in s:
            continue
        sm = re.search(
            r"\[(\d{1,2})\s*[-–—]\s*(\d{1,2})\]"
            r"\(https://ollf\.ru/match/(\d+)\)", s)
        if not sm or int(sm.group(1)) > 30 or int(sm.group(2)) > 30:
            continue
        mid = sm.group(3)
        if mid in seen:
            continue
        lo, hi = max(0, i - 6), min(len(lines), i + 7)
        win = "\n".join(lines[lo:hi])
        anchor = win.find("https://ollf.ru/match/" + mid + ")")
        if anchor < 0:
            continue
        home, away, our_p, opp_p = _teams_around_anchor(
            win, anchor, OUR_TEAM_ID)
        home_nm = home[0] if home else None
        away_nm = away[0] if away else None
        for cand in (home_nm, away_nm):
            if not cand:
                continue
            nu = cand.upper()
            if tu in nu or nu in tu:
                other = away_nm if cand == home_nm else home_nm
                is_home = cand == home_nm
                a, b = int(sm.group(1)), int(sm.group(2))
                mine, his = (a, b) if is_home else (b, a)
                date = None
                for j in range(i, max(-1, i - 80), -1):
                    date = bot.line_date(lines[j].strip(), today)
                    if date:
                        break
                if not date:
                    for j in range(i + 1,
                                   min(len(lines), i + 20)):
                        date = bot.line_date(lines[j].strip(),
                                             today)
                        if date:
                            break
                if not date or date >= tk:
                    break
                seen.add(mid)
                out.append({"date": date, "mine": mine,
                            "his": his,
                            "res": "В" if mine > his else
                                   ("П" if mine < his else "Н"),
                            "other": other,
                            "url": "https://ollf.ru/match/" + mid})
                break
    return out[-limit:]


def h2h_info(match_url, our_team):
    """Личные встречи со вкладки '?active=history'. None — блока
    истории нет (дебют); {'rows': []} — блок есть, но не распознался
    (опускается, не выдаём «Дебют» за сайт). Дата приклеивается к
    ближайшей строке матча; пустые строки дату не старят (порог 12
    непустых строк). Год — со страницы матча, кэш в h2h_years.json;
    иначе эвристика по месяцу."""
    url = match_url + "?active=history"

    def stub(x):
        return not x or len(x) < 1000

    def links(text):
        return LINK_RE.sub(lambda m: m.group(1) + " ", text)

    md = fetch_md(url)
    if stub(md):
        for _ in range(2):
            md = fetch_md(url, must_contain="личные встречи")
            if not stub(md):
                break
    if stub(md):
        print("Личные встречи: страница не докачалась — блок опускаем")
        return {"rows": []}
    if "личные встречи" not in md.lower():
        return None
    t1h, t2h = parse_teams_local(md)
    if not t1h or not t2h:
        t1h, t2h = bot.parse_teams(md)
    ours_left = any(a in (t1h or "").lower() for a in OUR_ALIASES)
    other = t2h if ours_left else t1h
    other_tokens = [w for w in
                    re.split(r"[\s.,—-]+", (other or "").lower())
                    if len(w) >= 4]
    if not other_tokens:
        other_tokens = [other.lower()]
    idx = md.lower().find("личные встречи")
    zone = md[idx: idx + 12000]
    today = datetime.now(bot.MSK).date()
    mon_num = {"янв": 1, "фев": 2, "мар": 3, "апр": 4,
               "май": 5, "мая": 5, "июн": 6, "июл": 7, "авг": 8,
               "сент": 9, "окт": 10, "нояб": 11, "дек": 12}
    date_core_re = re.compile(
        r"\b(\d{1,2})\s+(янв|фев|мар|апр|ма[йя]|июн|июл|авг|сент"
        r"|окт|нояб|дек)[а-яё]*", re.I)
    score_re = re.compile(r"\b(\d{1,2})\s*[-–—]\s*(\d{1,2})\b")
    tail_re = re.compile(
        r"\s(?:Мини-футбол|Кубок|Чемпионат|Первенство|Лига|Суперлига"
        r"|Группа|Сезон)\b.*$", re.I)
    weekday_re = re.compile(r",?\s*\b(?:пн|вт|ср|чт|пт|сб|вс)\b\.?",
                            re.I)
    time_re = re.compile(r"\d{1,2}:\d{2}")
    match_url_re = re.compile(r"\(https://ollf\.ru/match/(\d+)\)")

    def core_str_of(dc):
        return str(int(dc.group(1))) + " " + dc.group(2).lower() + "."

    found = []
    seen_mids = set()
    pending = ""
    pending_age = 0
    for line in zone.splitlines():
        raw = line.strip()
        if not raw:
            continue  # пустые строки не старят приклеенную дату
        s = links(raw)
        s = re.sub(r"^\*+\s*", "", s)
        if "|" in s:
            s = s.replace("|", " ").strip()
        low = s.lower()
        sm = score_re.search(s)
        has_teams = (any(a in low for a in OUR_ALIASES)
                     and any(t in low for t in other_tokens))
        dc = date_core_re.search(s)
        if dc and not sm:
            pending = core_str_of(dc)
            pending_age = 0
            continue
        if sm and has_teams:
            um = match_url_re.search(raw)
            mid = um.group(1) if um else None
            if mid and mid in seen_mids:
                continue
            if mid:
                seen_mids.add(mid)
            part = s
            if dc:
                part = s[:dc.start()] + s[dc.end():]
            part = weekday_re.sub("", part)
            part = time_re.sub("", part)
            m = tail_re.search(part)
            if m:
                part = part[:m.start()]
            body = re.sub(r"\\+", " ", part)
            body = re.sub(r"[\[\]]+", " ", body)
            body = re.sub(r"\s+", " ", body).strip().strip(",; ")
            found.append({"mid": mid,
                          "date": core_str_of(dc) if dc else pending,
                          "body": body[:120]})
            pending, pending_age = "", 0
            continue
        pending_age += 1
        if pending and pending_age > 12:
            pending = ""
    years = load_years()
    new_years = {}
    rows = []
    for r in found:
        year = years.get(r["mid"]) if r["mid"] else None
        if year is None and r["mid"]:
            page = fetch_md("https://ollf.ru/match/" + r["mid"])
            if not stub(page):
                year = h2h_year_of(page)
            if year is not None:
                new_years[r["mid"]] = year
            else:
                print("Личные встречи: год матча", r["mid"],
                      "со страницы не найден — эвристика по месяцу")
        if year is None and r["date"]:
            mc = re.match(r"\d{1,2}\s+([а-яё]+)\.", r["date"])
            mnum = mon_num.get(mc.group(1), today.month) if mc \
                else today.month
            year = today.year if mnum <= today.month \
                else today.year - 1
        head = (r["date"] + " " + str(year)) if r["date"] else ""
        row = (head + ", " + r["body"]) if head else r["body"]
        row = re.sub(r"\s+", " ", row).strip().strip(",")
        if row and row not in rows:
            rows.append(row[:160])
    if new_years:
        years.update(new_years)
        save_years(years)
        print("Годы матчей сохранены в кэш:", new_years)
    if not rows:
        print("Личные встречи: блок найден, строки не распознаны "
              "(для отладки). Обработанные строки блока:")
        shown = 0
        for line in zone.splitlines():
            p = links(line.strip())
            p = re.sub(r"^\*+\s*", "", p).strip()
            if p:
                mark = ""
                if date_core_re.search(p) and not score_re.search(p):
                    mark = "[ДАТА] "
                print("  |", mark + p[:120])
                shown += 1
            if shown >= 30:
                break
    return {"rows": rows}


def protocol_numbers(match_url, names, team_id=None):
    if not match_url or not names:
        return {}
    html = fetch_html(match_url + "?active=protocol")
    if not html:
        return {}
    res = {}
    units = re.split(r'class="protocol__unit"', html)
    for unit in units[1:]:
        if team_id and ("team_id=" + str(team_id)) not in unit:
            continue
        for m in re.finditer(
                r'protocol__number-text">\s*(\d{1,2})\s*</span>'
                r'.*?protocol__link[^>]*>(.*?)</a>',
                unit, re.S):
            num = int(m.group(1))
            who = re.sub(r"\s+", " ",
                         bot.strip_tags(m.group(2))).strip()
            for n in names:
                if n not in res and n and (n == who or n in who):
                    res[n] = num
                    print("Номер из протокола:", n, "->", num,
                          "| ссылка на игрока:", who[:60])
    if not res:
        i = html.find("protocol__list")
        print("Протокол", match_url, ": номера не найдены "
              "(для отладки), окно:",
              html[max(0, i - 100): i + 1500].replace("\n", " ¶ "))
    return res


def parse_players(team_id):
    if not team_id:
        return []
    app_url = ("https://ollf.ru/tournament/" + TOURN_ID
               + "/teams/application?team_id=" + str(team_id))
    html = fetch_html(app_url)
    if not html:
        print("Заявка: HTML не скачался")
        return []
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I):
        cells = [re.sub(r"\s+", " ", bot.strip_tags(c)).strip()
                 for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr,
                                     re.S | re.I)]
        if len(cells) < 5:
            continue
        ni = next((i for i, c in enumerate(cells)
                   if bot.NAME_RE.fullmatch(c)), None)
        if ni is None:
            continue
        bi = next((i for i in range(ni + 1, len(cells))
                   if re.match(r"\d{2}\.\d{2}\.\d{4}", cells[i])), None)
        if bi is None:
            continue
        vals = []
        for c in cells[bi + 1:]:
            if re.fullmatch(r"\d{1,3}", c):
                vals.append(int(c))
            elif re.fullmatch(r"[-–—]+", c):
                vals.append(None)
            else:
                break
        if not vals:
            continue
        out.append({"num": None, "name": cells[ni],
                    "games": vals[0] or 0,
                    "g": vals[1] if len(vals) > 1
                    and vals[1] is not None else 0,
                    "a": vals[2] if len(vals) > 2
                    and vals[2] is not None else 0})
        print("Игрок:", cells[ni], "| И:", vals[0], "Г:", vals[1],
              "П:", vals[2])
    if not out:
        print("Заявка: ростовка не распознана (для отладки). Фрагмент:")
        i = html.find("Дата рождения")
        print(html[i: i + 1200])
    return out


def key_players_block(team_id, cal_rows):
    """Топ-3 по гол+пас. Номера: ручная база, затем протоколы
    последних матчей (максимум 3 загрузки), найденное сохраняется."""
    players = [p for p in parse_players(team_id)
               if (p["g"] or p["a"]) and p["games"]]
    if not players:
        print("Ключевые игроки не распознаны — блок опускается")
        return ""
    combo = sorted(players,
                   key=lambda p: (-(p["g"] + p["a"]), -p["g"]))[:3]
    manual = load_numbers()
    for p in combo:
        if p["num"] is None and p["name"] in manual:
            p["num"] = manual[p["name"]]
    need = []
    for p in combo:
        if p["num"] is None and p["name"] not in need:
            need.append(p["name"])
    found = {}
    if need and cal_rows:
        fetched = 0
        for r in reversed(cal_rows):
            if not need or fetched >= 3 or not r.get("url"):
                continue
            fetched += 1
            nums = protocol_numbers(r["url"], need, team_id)
            for n, v in nums.items():
                found[n] = v
                need.remove(n)
            if not need:
                break
    if found:
        manual.update(found)
        save_numbers(manual)
        print("База номеров обновлена:", found)
    for p in combo:
        if p["num"] is None and p["name"] in manual:
            p["num"] = manual[p["name"]]
    lines = []
    for i, p in enumerate(combo, 1):
        total = p["g"] + p["a"]
        lines.append(
            str(i) + ". " + bot.esc(p["name"])
            + ((" (№" + str(p["num"]) + ")")
               if p["num"] is not None else "")
            + " — " + str(total) + " "
            + bot.plural(total, "очко", "очка", "очков")
            + " (голов — " + str(p["g"]) + ", передач — " + str(p["a"])
            + ")")
    return ("🥇 <b>КЛЮЧЕВЫЕ ИГРОКИ СОПЕРНИКА</b>\n\n"
            + "\n".join(lines))


def status_block(opp_row, our_row, form_rows):
    if not opp_row or not our_row:
        return ""
    opp_gf = opp_row["gf"] / max(1, opp_row["games"])
    opp_ga = opp_row["ga"] / max(1, opp_row["games"])
    our_gf = our_row["gf"] / max(1, our_row["games"])
    our_ga = our_row["ga"] / max(1, our_row["games"])
    form = " ".join(FORM_BADGE[r["res"]] for r in form_rows[-5:]) \
        if form_rows else ""
    s = ("📊 <b>СТАТУС СОПЕРНИКА</b>\n\n"
         + bot.esc(opp_row.get("name", "Соперник")) + " — "
         + str(opp_row["place"]) + "-е место, "
         + str(opp_row["pts"]) + " "
         + bot.plural(opp_row["pts"], "очко", "очка", "очков")
         + " в " + str(opp_row["games"]) + " "
         + bot.plural(opp_row["games"], "игре", "играх", "играх"))
    if form:
        s += "\nФорма последних 5 матчей: " + form
    s += ("\nЗабивает ~" + num_str(opp_gf) + " за игру (мы — "
          + num_str(our_gf) + ")"
          + "\nПропускает ~" + num_str(opp_ga) + " (мы — "
          + num_str(our_ga) + ")")
    return s


def build_post(match_url, cal_md="", opp_hint=None,
               mdate=None, mtime=None, venue=None):
    """Соперник: приоритет — team_id из строки календаря (opp_hint),
    затем разбор страницы матча. Дата/время — со страницы матча;
    если даты нет, но есть время/площадка — строка с часами."""
    md = fetch_md(match_url, must_contain="teams/application")
    if not md:
        print("Пост соперника: страница матча не скачалась")
        return None
    t1, t2 = parse_teams_local(md)
    ids = parse_team_ids_local(md)
    name_by_tid = {v: k for k, v in ids.items()}
    if not t1 or not t2:
        t1, t2 = bot.parse_teams(md)
    if not (bot.OUR_KEY in (t1 or "").upper()
            or bot.OUR_KEY in (t2 or "").upper()):
        print("Пост соперника: команды не распознаны:", t1, t2)
        return None
    our_team = t1 if bot.OUR_KEY in t1.upper() else t2
    opp_team = t2 if our_team == t1 else t1
    bot.OUR_IS_HOME = bot.OUR_KEY in t1.upper()
    hint_tid = str(opp_hint[1]) if opp_hint and opp_hint[1] else None
    if hint_tid:
        hinted = name_by_tid.get(hint_tid)
        if hinted:
            opp_team = hinted
            print("Соперник (по team_id из календаря):", opp_team,
                  "| team_id:", hint_tid)
        elif opp_hint[0]:
            opp_team = opp_hint[0]
            print("Соперник (имя из календаря):", opp_team,
                  "| team_id:", hint_tid)
    opp_id = int(hint_tid) if hint_tid else ids.get(opp_team)
    if opp_id is None:
        try:
            opp_id = bot.parse_team_ids(md).get(opp_team)
        except Exception:
            pass
    print("Соперник:", opp_team, "| team_id:", opp_id)
    # Отображаемое имя: без хвоста ' Казань' (эталон вывески)
    disp_team = re.sub(r" Казань$", "", opp_team)
    today = datetime.now(bot.MSK).date()
    cal_rows = team_results(cal_md, opp_team, today) if cal_md else []
    # Дата и время: календарь, затем страница матча (без доп. трат)
    pd, pt = match_page_info(md, today)
    d = mdate or pd
    t = mtime or pt
    blocks = ["🎯 <b>СОПЕРНИК НЕДЕЛИ — «" + bot.esc(disp_team)
              + "»</b>"]
    if d:
        line = "📅 " + str(d[2]) + " " + MONTH_GEN.get(d[1], "")
        if t:
            line += (", " + format(t[0], "02d") + ":"
                     + format(t[1], "02d"))
        if venue:
            line += ", " + venue
        blocks.append(line.strip(", "))
    elif t or venue:
        parts = []
        if t:
            parts.append(format(t[0], "02d") + ":"
                         + format(t[1], "02d"))
        if venue:
            parts.append(venue)
        blocks.append("🕒 " + ", ".join(parts))
    try:
        tmd = tables_text_cached()
        stand = parse_standings_local(tmd, our_team, opp_team) \
            if tmd else {}
        if opp_team in stand and our_team in stand:
            o = dict(stand[opp_team])
            o["name"] = disp_team
            sb = status_block(o, stand[our_team], cal_rows)
            if sb:
                blocks.append(sb)
    except Exception:
        print("Пост соперника: статус не собран (продолжаем):")
        print(traceback.format_exc())
    try:
        if cal_rows:
            blocks.append("📈 <b>ПОСЛЕДНИЕ МАТЧИ СОПЕРНИКА</b>\n\n"
                          + "\n".join(
                              "• " + str(r["date"][2]) + "."
                              + format(r["date"][1], "02d") + " — "
                              + str(r["mine"]) + ":" + str(r["his"])
                              + " (" + r["res"] + ", "
                              + bot.esc(r["other"]) + ")"
                              for r in cal_rows))
    except Exception:
        print("Пост соперника: последние матчи не собраны (продолжаем)")
    try:
        h2h = h2h_info(match_url, our_team)
        if h2h is None:
            blocks.append("🤝 <b>ЛИЧНЫЕ ВСТРЕЧИ</b>\n\n"
                          "Дебют — встречаемся впервые!")
        elif h2h["rows"]:
            blocks.append("🤝 <b>ЛИЧНЫЕ ВСТРЕЧИ</b>\n\n"
                          + "\n".join("• " + bot.esc(row)
                                      for row in h2h["rows"]))
    except Exception:
        print("Пост соперника: история не собрана (продолжаем)")
    try:
        kb = key_players_block(opp_id, cal_rows)
        if kb:
            blocks.append(kb)
    except Exception:
        print("Пост соперника: игроки не собраны (продолжаем):")
        print(traceback.format_exc())
    blocks.append("Вперед, ITPROVIDER! ⚽🔥")
    return "\n\n".join(b.strip() for b in blocks if b.strip())


def main():
    print("ВЕРСИЯ:", VERSION, "| режим:", MODE)
    print("BOT:", getattr(bot, "VERSION", "неизвестна"))
    now = datetime.now(bot.MSK)
    if MODE == "prod" and now.weekday() != 4:
        print("Не пятница — страховка, выходим")
        return
    bot.init_path_pref()
    cal = fetch_md(bot.CALENDAR_URL, must_contain=bot.OUR_KEY)
    if not cal:
        print("Календарь не скачался — выходим")
        return
    match_url, mdate, mtime, venue, opp_name, opp_tid = \
        find_our_match_local(cal, now.date())
    if not match_url:
        print("Наш матч не найден — выходим")
        return
    if mdate is None:
        mid_m = re.search(r"match/(\d+)", match_url)
        if mid_m:
            print("---- СТРОКИ КАЛЕНДАРЯ ВОКРУГ ВЫБРАННОГО МАТЧА "
                  "(для отладки дат) ----")
            lines = cal.splitlines()
            for i, ln in enumerate(lines):
                if mid_m.group(1) in ln:
                    for x in lines[max(0, i - 30): i + 22]:
                        print("|", x.strip()[:160])
                    break
    test_match = os.environ.get("OPP_TEST_MATCH", "").strip()
    if test_match:
        if MODE != "test_log":
            print("OPP_TEST_MATCH игнорируется вне test_log")
        else:
            match_url = test_match
            mdate = mtime = None
            opp_name = opp_tid = None
            venue = None
            print("ТЕСТ: матч подменён вручную:", match_url)
    st = load_own()
    if MODE == "prod" and st.get("opponent_post_match") == match_url:
        print("Пост для этого матча уже отправлен — выходим")
        return
    tk = (now.year, now.month, now.day)
    if mdate and mdate < tk:
        print("Ближайший матч в прошлом (вероятен перенос) — выходим")
        return
    print("Собираем пост соперника:", match_url)
    try:
        post = build_post(match_url, cal,
                          opp_hint=(opp_name, opp_tid)
                          if opp_name or opp_tid else None,
                          mdate=mdate, mtime=mtime, venue=venue)
    except Exception:
        print("Пост соперника не собрался:")
        print(traceback.format_exc())
        return
    if not post:
        return
    print("---- ПОСТ СОПЕРНИКА ----")
    bot.send(post)
    if MODE == "prod":
        st["opponent_post_match"] = match_url
        st["opponent_post_date"] = now.strftime("%Y-%m-%d")
        save_own(st)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print(traceback.format_exc())
        raise
