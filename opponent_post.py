# -*- coding: utf-8 -*-
"""Пятничный пост «Соперник недели» — отдельный runner.
bot.py не изменяется: загрузчики, парсеры и send() переиспользуются
через import bot. Режим задаётся окружением:
  prod      — пост уходит в CHANNEL_2 + CHANNEL_3 (маршруты bot.py);
  test_log  — только лог (ручная отладка парсеров).
Состояние: opponent_state.json (флаг отправки, только prod),
player_numbers.json (база игровых номеров — заполняется из протоколов
и сохраняется для будущих прогонов, экономит запросы к Jina) и
h2h_years.json (годы матчей из блока «Личные встречи» — не меняются
никогда, кэшируются навсегда)."""

import os
import re
import json
import traceback
from datetime import datetime

# Режим нужно выставить ДО import bot: от него зависят STATE_FILE
# и маршруты send() внутри bot.py
MODE = os.environ.get("OPP_MODE", "prod").strip().strip('"')
os.environ["BOT_MODE"] = MODE
import bot

VERSION = "opponent-1.19 (19.12.2026)"
OWN_STATE = "opponent_state.json"
NUMBERS_FILE = "player_numbers.json"
YEARS_FILE = "h2h_years.json"
TOURN_ID = bot.CALENDAR_URL.split("/tournament/")[1].split("/")[0]
FORM_BADGE = {"В": "✅", "Н": "➖", "П": "❌"}
# Как нашу команду пишут в старых матчах: полное имя и бывшее «АйТи».
# В нижнем регистре — сверяемся вхождением в строку истории
OUR_ALIASES = ("itprovider", "айти")
# Собственная регулярка маркдаун-ссылок для истории: не зависим от
# PAT_LINK из bot.py. При замене добавляем хвостовой пробел: соседние
# ссылки в маркдауне идут вплотную ('[Волна](u)[10 - 0](u)[АйТи](u)')
# и без пробела слипаются в 'Волна10 - 0АйТи'
LINK_RE = re.compile(r"!?\[([^\]]+)\]\([^)]*\)")


def load_own():
    try:
        with open(OWN_STATE) as f:
            return json.load(f)
    except Exception:
        return {}


def save_own(s):
    with open(OWN_STATE, "w") as f:
        json.dump(s, f)


def load_numbers():
    """Ручная база номеров: {'Имя Фамилия': номер}. Наполняется
    из протоколов матчей и может правиться руками."""
    try:
        with open(NUMBERS_FILE) as f:
            return json.load(f)
    except Exception:
        return {}


def save_numbers(d):
    try:
        with open(NUMBERS_FILE, "w") as f:
            json.dump(d, f, ensure_ascii=False)
    except Exception:
        print("Не удалось сохранить базу номеров:", NUMBERS_FILE)


def load_years():
    """Кэш годов матчей истории: {'<id матча>': <год>}."""
    try:
        with open(YEARS_FILE) as f:
            return {str(k): int(v) for k, v in json.load(f).items()}
    except Exception:
        return {}


def save_years(d):
    try:
        with open(YEARS_FILE, "w") as f:
            json.dump(d, f)
    except Exception:
        print("Не удалось сохранить годы матчей:", YEARS_FILE)


def num_str(x):
    """Число с русской десятичной запятой: 3.2 -> '3,2'."""
    return format(x, ".1f").replace(".", ",")


def h2h_year_of(md):
    """Год матча со страницы матча: текстовая дата ('27 июля 2025',
    '27 июл. 2025') или числовая ('27.07.2025', '2025-07-27').
    None — год не найден (тогда сработает запасная эвристика)."""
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


def team_results(cal_md, name, today, limit=5):
    """Прошедшие матчи команды из календаря. Счёт берём ТОЛЬКО из
    самой строки матча — ячейка-ссылка '[A - B](match_url)'; рядом
    в календаре живут таблицы МЗ-МП, и поиск по контексту выдавал
    чужие цифры. Соперник — по team-ссылкам той же строки: первая
    в строке — хозяин. Сохраняем и ссылку на матч — она нужна для
    протоколов."""
    out = []
    tk = (today.year, today.month, today.day)
    lines = cal_md.splitlines()
    for i, raw in enumerate(lines):
        s = raw.strip()
        if name not in s or "ollf.ru/match/" not in s:
            continue
        if "- : -" in s:
            continue
        sm = re.search(r"\[(\d{1,2})\s*[-–—]\s*(\d{1,2})\]\(", s)
        if not sm or int(sm.group(1)) > 30 or int(sm.group(2)) > 30:
            continue
        um = re.search(r"\(https://ollf\.ru/match/(\d+)\)", s)
        teams = bot.PAT_TEAM.findall(s)
        if name not in teams or len(teams) < 2:
            continue
        home = teams[0] == name
        other = teams[1] if home else teams[0]
        a, b = int(sm.group(1)), int(sm.group(2))
        mine, his = (a, b) if home else (b, a)
        # Дата: ближайший заголовок секции выше строки матча
        date = None
        for j in range(i, max(-1, i - 30), -1):
            date = bot.line_date(lines[j].strip(), today)
            if date:
                break
        if not date or date >= tk:
            continue
        out.append({"date": date, "mine": mine, "his": his,
                    "res": "В" if mine > his else
                           ("П" if mine < his else "Н"),
                    "other": other,
                    "url": ("https://ollf.ru/match/" + um.group(1))
                    if um else None})
    return out[-limit:]


def h2h_info(match_url, our_team):
    """Личные встречи со вкладки '?active=history'. Блок на сайте
    агрегирует ВСЮ историю пары команд (прошлые сезоны и другие
    турниры — например, Кубок Старз), но не саму игру, для которой
    строится превью. Формат маркдауна подтверждён прогоном: дата и
    матч идут РАЗНЫМИ строками ('* 27 июл., вс, 14:00' затем
    '[Волна]...[10 - 0]...[АйТи]...'), поэтому дата запоминается и
    приклеивается к ближайшей строке матча (не далее 6 строк —
    защита от протухшей даты). ГОД в строках истории отсутствует и
    по месяцу не вычисляется (27 июля — 2025-й, 22 сентября —
    2024-й), поэтому год берём со страницы самого матча: в строке
    истории есть ссылка ollf.ru/match/<id>, страница скачивается
    один раз на матч; найденные годы сохраняются в h2h_years.json
    и в следующих прогонах запроса не требуют. Если год не найден —
    запасная эвристика по месяцу. Формат строки: '27 июл. 2025,
    Волна 10 - 0 АйТи'. День недели (пн..вс, с точкой и без) и
    время в пост не идут. После чистки ссылок вставляем хвостовой
    пробел (LINK_RE) — иначе соседние ссылки слипаются
    ('Волна10 - 0АйТи'). В строках истории команды могут писаться
    короткими именами ('АйТи') — сверяемся по OUR_ALIASES и по
    словам имени соперника. Хвосты строки ('Кубок Старз,
    Чемпионат') обрезаем по маркерам названия турнира. Заглушка
    анти-бота (короткий ответ) добирается не более чем двумя
    повторными запросами. Возвращает: None — блока истории нет
    вовсе (дебют); {'rows': []} — блок есть, но не докачался/не
    распознался (блок опускается, не 'Дебют')."""
    url = match_url + "?active=history"

    def stub(x):
        return not x or len(x) < 1000

    def links(text):
        # Хвостовой пробел после каждой ссылки — склейка невозможна
        return LINK_RE.sub(lambda m: m.group(1) + " ", text)

    md = bot.jina(url)
    if stub(md):
        # Заглушка анти-бота: добираем, требуя маркер блока истории
        for _ in range(2):
            md = bot.jina(url, must_contain="личные встречи")
            if not stub(md):
                break
    if stub(md):
        print("Личные встречи: страница не докачалась — блок опускаем")
        return {"rows": []}
    if "личные встречи" not in md.lower():
        return None  # полноценная страница без истории — дебют
    t1h, t2h = bot.parse_teams(md)
    ours_left = any(a in t1h.lower() for a in OUR_ALIASES)
    other = t2h if ours_left else t1h
    other_tokens = [w for w in re.split(r"[\s.,—-]+", other.lower())
                    if len(w) >= 4]
    if not other_tokens:
        other_tokens = [other.lower()]
    idx = md.lower().find("личные встречи")
    zone = md[idx: idx + 12000]
    today = datetime.now(bot.MSK).date()
    mon_num = {"янв": 1, "фев": 2, "мар": 3, "апр": 4,
               "май": 5, "мая": 5, "июн": 6, "июл": 7, "авг": 8,
               "сент": 9, "окт": 10, "нояб": 11, "дек": 12}
    # Ядро даты: число + сокращённый месяц ('27 июл'). День недели,
    # время и год в строках истории не показываются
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

    found = []  # {'mid': id матча или None, 'date': '27 июл.' или '',
                #  'body': 'Волна 10 - 0 АйТи'}
    seen_mids = set()
    pending = ""
    pending_age = 0
    for line in zone.splitlines():
        raw = line.strip()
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
            # Строка-заголовок с датой: запоминаем до строки матча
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
                # Дата уже в строке — вырезаем её
                part = s[:dc.start()] + s[dc.end():]
            # День недели и время в пост не идут
            part = weekday_re.sub("", part)
            part = time_re.sub("", part)
            m = tail_re.search(part)
            if m:
                part = part[:m.start()]
            body = re.sub(r"\s+", " ", part).strip().strip(",; ")
            found.append({"mid": mid,
                          "date": core_str_of(dc) if dc else pending,
                          "body": body[:120]})
            pending, pending_age = "", 0
            continue
        # Дата протухает, если матч не нашёлся за 6 строк
        pending_age += 1
        if pending and pending_age > 6:
            pending = ""
    years = load_years()
    new_years = {}
    rows = []
    for r in found:
        year = years.get(r["mid"]) if r["mid"] else None
        if year is None and r["mid"]:
            # Год — со страницы самого матча, один запрос на матч
            page = bot.jina("https://ollf.ru/match/" + r["mid"])
            if not stub(page):
                year = h2h_year_of(page)
            if year is not None:
                new_years[r["mid"]] = year
            else:
                print("Личные встречи: год матча", r["mid"],
                      "со страницы не найден — эвристика по месяцу")
        if year is None and r["date"]:
            # Запасной путь: месяц уже прошёл в этом году — этот год,
            # иначе предыдущий (может ошибаться на давних сезонах)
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
                print("  |", p[:120])
                shown += 1
            if shown >= 30:
                break
    return {"rows": rows}


def team_stats(team_id):
    """Статистика команды со страницы /stats — две строки за ОДИН
    запрос: текущий сезон ('Сезон <год>') и всё время в лиге
    ('ЗА ВСЕ ВРЕМЯ'). Колонки: И В ВО ВПн Н ППн ПО П МЗ МП ЖК КК
    (хвостовую колонку минут игнорируем). Контроль сходимости:
    победы + ничьи + поражения = матчи."""
    if not team_id:
        return {}
    md = bot.jina("https://ollf.ru/team/" + str(team_id) + "/stats")
    if not md:
        return {}
    res = {}
    year = str(datetime.now(bot.MSK).year)
    for line in md.splitlines():
        low = line.lower()
        label = None
        if "сезон" in low and year in line:
            label = year
        elif "за все время" in low:
            label = "все время"
        if not label:
            continue
        tail = line.split(label, 1)[1]
        # Ссылки выпадашки ('[Сезон 2026](...?season_id=...)') чисел
        # после метки не дают — отсекаются проверкой длины
        nums = [int(x) for x in re.findall(r"\d{1,4}", tail)]
        if len(nums) < 12:
            continue
        g, w1, w2, w3, dr, l1, l2, l3, gf, ga, yc, rc = nums[:12]
        wins, losses = w1 + w2 + w3, l1 + l2 + l3
        if wins + dr + losses != g:
            print("Статистика: контроль не сошёлся (для отладки), "
                  "строка:", line[:200])
            continue
        d = {"games": g, "wins": wins, "draws": dr, "losses": losses,
             "gf": gf, "ga": ga, "yc": yc, "rc": rc}
        if label == year:
            res["season"] = d
        else:
            res["all"] = d
        if "season" in res and "all" in res:
            break
    if not res:
        idx = md.find("Сезон")
        print("Статистика: строки не распознаны (для отладки), окно:",
              md[max(0, idx - 100): idx + 500].replace("\n", " ¶ "))
    return res


def standings_extra(tmd, team_name):
    """Расширенная строка команды из турнирной таблицы: И В Н П МЗ МП.
    Нужна для досье сезона: таблица считает ТОЛЬКО матчи текущего
    чемпионата (у Детройта 9, тогда как /stats — все 10, включая
    матчи вне турнира). Шапка ищется по ячейкам-заголовкам И/В/Н/П,
    строка команды — по вхождению имени в ячейку. Контроль сходимости:
    В + Н + П = И. None — не распозналось (досье сезона падает на
    запасной путь из /stats с сообщением в лог)."""
    if not tmd:
        return None
    cells_per_row = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", tmd, re.S | re.I):
        cells_per_row.append(
            [re.sub(r"\s+", " ", bot.strip_tags(c)).strip()
             for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr,
                                 re.S | re.I)])
    header_idx = None
    for idx, cells in enumerate(cells_per_row):
        low = [c.lower() for c in cells]
        if "и" in low and "в" in low and "п" in low:
            # Исключаем шапку статистики игрока (И Г П без 'Н')
            if "н" in low:
                header_idx = idx
                break
    if header_idx is None:
        print("Досье сезона: шапка турнирной таблицы не найдена")
        return None
    h = [c.lower() for c in cells_per_row[header_idx]]

    def col_of(tokens):
        for i, c in enumerate(h):
            if c in tokens:
                return i
        return None

    ci = {"g": col_of(("и",)), "w": col_of(("в",)),
          "d": col_of(("н",)), "l": col_of(("п",)),
          "gf": col_of(("мз", "гз")), "ga": col_of(("мп", "гп"))}
    if None in ci.values():
        print("Досье сезона: колонки не распознаны, шапка:",
              cells_per_row[header_idx][:12])
        return None
    for cells in cells_per_row[header_idx + 1:]:
        if team_name not in cells:
            continue

        def val(k):
            i = ci[k]
            if i >= len(cells):
                return None
            c = cells[i]
            return int(c) if re.fullmatch(r"\d{1,3}", c) else None

        g, w, d, l = val("g"), val("w"), val("d"), val("l")
        gf, ga = val("gf"), val("ga")
        if None in (g, w, d, l, gf, ga):
            print("Досье сезона: строка команды без чисел:", cells[:12])
            continue
        if w + d + l != g:
            print("Досье сезона: контроль не сошёлся:", cells[:12])
            continue
        return {"games": g, "wins": w, "draws": d, "losses": l,
                "gf": gf, "ga": ga}
    print("Досье сезона: строка команды", team_name,
          "в таблице не найдена")
    return None


def protocol_numbers(match_url, names, team_id=None):
    """Номера игроков из протокола матча '?active=protocol'. Протокол —
    не таблица, а список <li class="protocol__item">: номер в спане
    'protocol__number-text', имя — в следующей ссылке
    'protocol__link'. Берём ПОЛНЫЙ HTML, разбираем только блок своей
    команды (фильтр по team_id), имена сверяем с нужным списком.
    Черновой парсер: формат подтверждаем ручным прогоном test_log."""
    if not match_url or not names:
        return {}
    html = bot.jina_full_html(match_url + "?active=protocol")
    if not html:
        return {}
    res = {}
    # Блоки 'protocol__unit' — по одному на команду в матче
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
    """Ростовка со страницы заявки (полный HTML — маркдаун теряет
    числовые колонки). Формат строки подтверждён прогоном:
    # | Амплуа | Имя Фамилия | дата рождения | И Г П ЖК КК
    (прочерк = нет данных). Дата рождения после имени отсекает
    строки сайдбара — у них её нет. Колонка '#' в заявке ОЛЛФ пустая,
    номера добираются из протоколов и ручной базы."""
    if not team_id:
        return []
    app_url = ("https://ollf.ru/tournament/" + TOURN_ID
               + "/teams/application?team_id=" + str(team_id))
    html = bot.jina_full_html(app_url)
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
    """Блок «Ключевые игроки соперника»: топ-3 по гол+пас, каждый
    игрок отдельной строкой: '1. Имя Фамилия (№N) — X очков
    (голов — G, передач — A)'. Номера: 1) ручная база
    player_numbers.json, 2) протоколы последних матчей соперника —
    свежие первыми, максимум 3 загрузки; найденное сохраняется
    в базу для будущих прогонов. Игрок без номера идёт без
    приставки, блок всё равно публикуется."""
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
    """Блок «Статус соперника»: место и очки одной строкой, форма
    значками, средний счёт — забитые и пропущенные отдельными
    строками в столбик. Умышленно не похож на турнирный блок
    воскресного анонса."""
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


def season_dossier_block(d):
    """Досье за текущий сезон: ТОЛЬКО матчи чемпионата (данные
    турнирной таблицы; /stats считает больше — например, у Детройта
    10 против 9 в группе). Карточки здесь намеренно не показываем:
    в турнирной таблице их нет, а смешивать два источника в одном
    блоке не хочется."""
    wr = round(100 * d["wins"] / max(1, d["games"]))
    return ("🛡 <b>ДОСЬЕ СОПЕРНИКА (текущий сезон)</b>\n\n"
            + str(d["games"]) + " "
            + bot.plural(d["games"], "матч", "матча", "матчей")
            + ": побед " + str(d["wins"]) + " (" + str(wr) + "%), ничьих "
            + str(d["draws"]) + ", поражений " + str(d["losses"])
            + "\nСредний счёт за игру: "
            + num_str(d["gf"] / max(1, d["games"])) + ":"
            + num_str(d["ga"] / max(1, d["games"])))


def alltime_dossier_block(d):
    """Досье «всё время в лиге»: только масштаб истории — матчи,
    победы, ничьи, поражения. Средний счёт и карточки здесь излишни."""
    wr = round(100 * d["wins"] / max(1, d["games"]))
    return ("🏛 <b>ДОСЬЕ СОПЕРНИКА — ВСЁ ВРЕМЯ В ЛИГЕ</b>\n\n"
            + str(d["games"]) + " "
            + bot.plural(d["games"], "матч", "матча", "матчей")
            + ": побед " + str(d["wins"]) + " (" + str(wr) + "%), ничьих "
            + str(d["draws"]) + ", поражений " + str(d["losses"]))


def build_post(match_url, cal_md=""):
    """Пост «Соперник недели». Блоки, которые не распознались,
    просто опускаются — пост всегда уходит. Блоки склеиваются
    с гарантированным отбиванием пустой строкой."""
    md = bot.jina(match_url, must_contain="teams/application")
    if not md:
        print("Пост соперника: страница матча не скачалась")
        return None
    t1, t2 = bot.parse_teams(md)
    our_team = t1 if bot.OUR_KEY in t1.upper() else t2
    opp_team = t2 if our_team == t1 else t1
    bot.OUR_IS_HOME = bot.OUR_KEY in t1.upper()
    ids = bot.parse_team_ids(md)
    opp_id = ids.get(opp_team)
    cal_rows = team_results(cal_md, opp_team,
                            datetime.now(bot.MSK).date()) \
        if cal_md else []
    # Турнирные таблицы нужны и «Статусу», и досье сезона — качаем
    # один раз, а не в каждом блоке
    tmd = None
    try:
        tmd = bot.tables_text()
    except Exception:
        print("Пост соперника: таблицы не скачались (продолжаем):")
        print(traceback.format_exc())
    blocks = ["🎯 <b>СОПЕРНИК НЕДЕЛИ — «" + bot.esc(opp_team)
              + "»</b>"]
    # Статус соперника: standings + форма + средние
    try:
        stand = bot.parse_standings(tmd, t1, t2) if tmd else {}
        if opp_team in stand and our_team in stand:
            o = dict(stand[opp_team])
            o["name"] = opp_team
            sb = status_block(o, stand[our_team], cal_rows)
            if sb:
                blocks.append(sb)
    except Exception:
        print("Пост соперника: статус не собран (продолжаем):")
        print(traceback.format_exc())
    # Последние матчи соперника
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
    # Личные встречи: ВСЕ строки истории без ограничения количества;
    # нет истории — «Дебют», история есть, но не докачалась или не
    # распозналась — блок опускается (не выдаём «Дебют» за сайт)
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
    # Ключевые игроки соперника: номера из базы и протоколов
    try:
        kb = key_players_block(opp_id, cal_rows)
        if kb:
            blocks.append(kb)
    except Exception:
        print("Пост соперника: игроки не собраны (продолжаем):")
        print(traceback.format_exc())
    # Досье соперника: сезон — из турнирной таблицы (только чемпионат),
    # при сбое — запасной путь из /stats (все матчи сезона, с
    # сообщением в лог); всё время — из /stats
    try:
        ds = team_stats(opp_id)
        row = standings_extra(tmd, opp_team) if tmd else None
        if row:
            blocks.append(season_dossier_block(row))
        elif ds.get("season"):
            print("Досье сезона: standings не распознаны — досье по "
                  "/stats (все матчи сезона)")
            blocks.append(season_dossier_block(ds["season"]))
        if ds.get("all"):
            blocks.append(alltime_dossier_block(ds["all"]))
    except Exception:
        print("Пост соперника: досье не собрано (продолжаем):")
        print(traceback.format_exc())
    blocks.append("Вперед, ITPROVIDER! ⚽🔥")
    return "\n\n".join(b.strip() for b in blocks if b.strip())


def main():
    print("ВЕРСИЯ:", VERSION, "| режим:", MODE)
    now = datetime.now(bot.MSK)
    if MODE == "prod" and now.weekday() != 4:
        print("Не пятница — страховка, выходим")
        return
    bot.init_path_pref()
    cal = bot.jina(bot.CALENDAR_URL, must_contain=bot.OUR_KEY)
    if not cal:
        print("Календарь не скачался — выходим")
        return
    match_url, mdate, mtime, venue = bot.find_our_match(cal, now.date())
    if not match_url:
        print("Наш матч не найден — выходим")
        return
    # Проверка на конкретном матче: OPP_TEST_MATCH=<url> python ...
    # (только для test_log — prod всегда идёт по расписанию календаря)
    test_match = os.environ.get("OPP_TEST_MATCH", "").strip()
    if test_match:
        if MODE != "test_log":
            print("OPP_TEST_MATCH игнорируется вне test_log")
        else:
            match_url = test_match
            mdate = mtime = None
            print("ТЕСТ: матч подменён вручную:", match_url)
    st = load_own()
    # Флаг дубля работает только в prod: тестовые прогоны должны
    # свободно повторяться без зачистки состояния
    if MODE == "prod" and st.get("opponent_post_match") == match_url:
        print("Пост для этого матча уже отправлен — выходим")
        return
    tk = (now.year, now.month, now.day)
    if mdate and mdate < tk:
        print("Ближайший матч в прошлом (вероятен перенос) — выходим")
        return
    print("Собираем пост соперника:", match_url)
    try:
        post = build_post(match_url, cal)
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
