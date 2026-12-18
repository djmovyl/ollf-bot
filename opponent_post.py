# -*- coding: utf-8 -*-
"""Пятничный пост «Соперник недели» — отдельный runner.
bot.py не изменяется: загрузчики, парсеры и send() переиспользуются
через import bot. Режим задаётся окружением:
  prod      — пост уходит в CHANNEL_2 + CHANNEL_3 (маршруты bot.py);
  test_log  — только лог (ручная отладка парсеров).
Состояние хранится в собственном файле opponent_state.json —
пост уходит один раз на каждый матч (флаг пишется только в prod)."""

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

VERSION = "opponent-1.3 (18.12.2026)"
OWN_STATE = "opponent_state.json"
TOURN_ID = bot.CALENDAR_URL.split("/tournament/")[1].split("/")[0]
FORM_BADGE = {"В": "✅", "Н": "➖", "П": "❌"}


def load_own():
    try:
        with open(OWN_STATE) as f:
            return json.load(f)
    except Exception:
        return {}


def save_own(s):
    with open(OWN_STATE, "w") as f:
        json.dump(s, f)


def num_str(x):
    """Число с русской десятичной запятой: 3.2 -> '3,2'."""
    return format(x, ".1f").replace(".", ",")


def team_results(cal_md, name, today, limit=5):
    """Прошедшие матчи команды из календаря. Счёт берём ТОЛЬКО из
    самой строки матча — ячейка-ссылка '[A - B](match_url)'; рядом
    в календаре живут таблицы МЗ-МП, и поиск по контексту выдавал
    чужие цифры. Соперник — по team-ссылкам той же строки: первая
    в строке — хозяин."""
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
                    "other": other})
    return out[-limit:]


def h2h_info(match_url, our_team):
    """Личные встречи со вкладки '?active=history'. Возвращает dict или
    None, если блока нет (первая встреча). Черновой парсер: формат
    подтверждаем ручным прогоном test_log."""
    md = bot.jina(match_url + "?active=history")
    if not md or "личные встречи" not in md.lower():
        return None
    res = {"rows": []}
    t1h, t2h = bot.parse_teams(md)
    m = re.search(r"(\d+)\s*[^0-9]{0,60}КОЛИЧЕСТВО ПОБЕД[^0-9]{0,60}(\d+)",
                  md, re.I)
    if m:
        res["left_wins"], res["right_wins"] = \
            int(m.group(1)), int(m.group(2))
    m = re.search(r"(\d+)\s*[^0-9]{0,60}МЯЧЕЙ ЗАБИТО[^0-9]{0,60}(\d+)",
                  md, re.I)
    if m:
        res["left_goals"], res["right_goals"] = \
            int(m.group(1)), int(m.group(2))
    m = re.search(r"(\d+)\s*МАТЧ", md, re.I)
    if m:
        res["total"] = int(m.group(1))
    for line in md.splitlines():
        s = line.strip()
        if "|" in s:
            s = s.replace("|", " ").strip()
        sm = bot.SCORE_ANY.search(s)
        dm = re.search(r"\b\d{1,2}\s+(?:январ|феврал|март|апрел|ма[йя]"
                       r"|июн|июл|август|сентябр|октябр|ноябр|декабр)",
                       s, re.I)
        if sm and dm and s not in res["rows"]:
            res["rows"].append(s[:160])
    if not res["rows"] and "left_wins" not in res:
        idx = md.lower().find("личные встречи")
        print("Личные встречи: блок найден, счётчики не распознаны. "
              "Окно (для отладки):", md[idx: idx + 800])
        return None
    res["our_wins"] = (res.get("left_wins", 0)
                       if t1h == our_team else res.get("right_wins", 0))
    res["opp_wins"] = (res.get("right_wins", 0)
                       if t1h == our_team else res.get("left_wins", 0))
    res["our_goals"] = (res.get("left_goals", 0)
                        if t1h == our_team else res.get("right_goals", 0))
    res["opp_goals"] = (res.get("right_goals", 0)
                        if t1h == our_team else res.get("left_goals", 0))
    return res


def dossier(team_id):
    """Досье команды со страницы статистики: строка ТЕКУЩЕГО сезона
    ('Сезон <год>'). Числа берём из той же строки после метки года:
    И В ВО ВПн Н ППн ПО П МЗ МП ЖК КК (хвостовую колонку минут
    игнорируем). Контроль сходимости: победы + ничьи + поражения =
    матчи. Если строки текущего сезона нет — блок опускается."""
    if not team_id:
        return None
    md = bot.jina("https://ollf.ru/team/" + str(team_id) + "/stats")
    if not md:
        return None
    year = str(datetime.now(bot.MSK).year)
    for line in md.splitlines():
        if "сезон" not in line.lower() or year not in line:
            continue
        # Числа — только после метки года в ЭТОЙ строке, иначе в
        # захват попадёт индекс строки или id сезона из ссылки
        tail = line.split(year, 1)[1]
        nums = [int(x) for x in re.findall(r"\d{1,4}", tail)]
        if len(nums) < 12:
            continue
        g, w1, w2, w3, dr, l1, l2, l3, gf, ga, yc, rc = nums[:12]
        wins, losses = w1 + w2 + w3, l1 + l2 + l3
        if wins + dr + losses == g:
            return {"games": g, "wins": wins, "draws": dr,
                    "losses": losses, "gf": gf, "ga": ga,
                    "yc": yc, "rc": rc}
        print("Досье: контроль не сошёлся (для отладки), строка:",
              line[:200])
    idx = md.find("Сезон")
    print("Досье: строка сезона", year, "не найдена (для отладки), "
          "окно:", md[max(0, idx - 100): idx + 500].replace("\n", " ¶ "))
    return None


_num_cache = {}


def player_number(url):
    """Игровой номер со страницы игрока. Формат страницы не
    подтверждён: ищем 'Номер ... цифры'; при неудаче печатаем окно
    в лог и возвращаем None — имя уйдёт в пост без номера."""
    if not url:
        return None
    if url in _num_cache:
        return _num_cache[url]
    num = None
    md = bot.jina(url)
    if md:
        m = re.search(r"[Нн]омер[^0-9\n]{0,20}(\d{1,2})", md)
        if m:
            num = int(m.group(1))
        else:
            i = md.lower().find("номер")
            print("Номер игрока не распознан (для отладки):", url,
                  "окно:", (md[max(0, i - 80): i + 300]
                            .replace("\n", " ¶ ") if i >= 0
                            else md[:300]))
    _num_cache[url] = num
    return num


def parse_players(team_id):
    """Ростовка со страницы заявки (полный HTML — маркдаун теряет
    числовые колонки). Формат строки подтверждён прогоном:
    # | Амплуа | Имя Фамилия | дата рождения | И Г П ЖК КК
    (прочерк = нет данных). Ячейки берём и из <th>, и из <td> —
    колонка '#' может быть заголовочной. Дата рождения после имени
    отсекает строки сайдбара — у них её нет."""
    if not team_id:
        return []
    app_url = ("https://ollf.ru/tournament/" + TOURN_ID
               + "/teams/application?team_id=" + str(team_id))
    html = bot.jina_full_html(app_url)
    if not html:
        print("Заявка: HTML не скачался")
        return []
    out = []
    raw_rows = re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I)
    for tr in raw_rows:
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
        nums_before = [int(c) for c in cells[:ni]
                       if re.fullmatch(r"\d{1,3}", c)]
        num = nums_before[-1] if nums_before else None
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
        pm = re.search(r"player/(\d+)", tr)
        out.append({"num": num, "name": cells[ni],
                    "games": vals[0] or 0,
                    "g": vals[1] if len(vals) > 1
                    and vals[1] is not None else 0,
                    "a": vals[2] if len(vals) > 2
                    and vals[2] is not None else 0,
                    "url": ("https://ollf.ru/player/" + pm.group(1))
                    if pm else None})
        print("Игрок:", ("№" + str(num)) if num is not None else "№?",
              cells[ni], "| И:", vals[0], "Г:", vals[1], "П:", vals[2])
    # Эвристика: если чисел до имени образуют сплошную 1,2,3... —
    # это индексы строк таблицы, а не игровые номера
    seq = [p["num"] for p in out if p["num"] is not None]
    if len(seq) >= 5 and seq == list(range(1, len(seq) + 1)):
        print("Числа в колонке '#' — индексы строк, не номера: "
              "сбрасываем, номер доберём со страниц игроков")
        for p in out:
            p["num"] = None
    if not out:
        print("Заявка: ростовка не распознана (для отладки). Фрагмент:")
        i = html.find("Дата рождения")
        print(html[i: i + 1200])
    elif all(p["num"] is None for p in out):
        print("Номера в ростовке не найдены (для отладки). "
              "Первая строка целиком:", raw_rows[0][:600])
    return out


def key_players_block(team_id):
    """Блок «Ключевые игроки соперника»: топ-3 бомбардиров, топ-3
    ассистентов, топ-3 по гол+пас — с номерами, если они найдены
    (в ростовке или на страницах игроков). Имя без номера — без
    приставки «№», блок всё равно публикуется."""
    players = [p for p in parse_players(team_id)
               if (p["g"] or p["a"]) and p["games"]]
    if not players:
        print("Ключевые игроки не распознаны — блок опускается")
        return ""

    def tag(p):
        n = ("№" + str(p["num"]) + " ") if p["num"] is not None else ""
        return n + "<b>" + bot.esc(p["name"]) + "</b>"

    scorers = sorted(players, key=lambda p: (-p["g"], -p["a"]))[:3]
    assists = sorted(players, key=lambda p: (-p["a"], -p["g"]))[:3]
    combo = sorted(players,
                   key=lambda p: (-(p["g"] + p["a"]), -p["g"]))[:3]
    # Номера: добираем со страниц игроков только для тех, кто попал
    # в топы (не гоняем запросы по всей ростовке)
    for p in {id(q): q for q in scorers + assists + combo}.values():
        if p["num"] is None and p.get("url"):
            p["num"] = player_number(p["url"])
    lines = ["\n🥇 <b>КЛЮЧЕВЫЕ ИГРОКИ СОПЕРНИКА</b>\n\n"]
    lines.append("⚽ Бомбардиры: " + ", ".join(
        tag(p) + " — " + str(p["g"]) for p in scorers) + "\n")
    lines.append("🎯 Ассистенты: " + ", ".join(
        tag(p) + " — " + str(p["a"]) for p in assists) + "\n")
    lines.append("⚡ Гол+пас: " + ", ".join(
        tag(p) + " — " + str(p["g"] + p["a"]) for p in combo) + "\n")
    return "".join(lines)


def status_block(opp_row, our_row, form_rows):
    """Блок «Статус соперника»: место и очки одной строкой, форма
    значками и сравнение среднего счёта за игру. Умышленно не похож
    на турнирный блок воскресного анонса."""
    if not opp_row or not our_row:
        return ""
    opp_gf = opp_row["gf"] / max(1, opp_row["games"])
    opp_ga = opp_row["ga"] / max(1, opp_row["games"])
    our_gf = our_row["gf"] / max(1, our_row["games"])
    our_ga = our_row["ga"] / max(1, our_row["games"])
    form = " ".join(FORM_BADGE[r["res"]] for r in form_rows[-5:]) \
        if form_rows else ""
    s = ("\n📊 <b>СТАТУС СОПЕРНИКА</b>\n\n"
         + bot.esc(opp_row.get("name", "Соперник")) + " — "
         + str(opp_row["place"]) + "-е место, "
         + str(opp_row["pts"]) + " "
         + bot.plural(opp_row["pts"], "очко", "очка", "очков")
         + " в " + str(opp_row["games"]) + " "
         + bot.plural(opp_row["games"], "игре", "играх", "играх")
         + "\n")
    if form:
        s += "Форма последних 5 матчей: " + form + "\n"
    s += ("Забивает ~" + num_str(opp_gf) + " за игру (наши — "
          + num_str(our_gf) + "), пропускает ~" + num_str(opp_ga)
          + " (наши — " + num_str(our_ga) + ")\n")
    return s


def build_post(match_url, cal_md=""):
    """Пост «Соперник недели». Блоки, которые не распознались,
    просто опускаются — пост всегда уходит."""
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
    body = ["🎯 <b>СОПЕРНИК НЕДЕЛИ — «" + bot.esc(opp_team) + "»</b>\n\n"]
    # Статус соперника: standings + форма + средние
    try:
        tmd = bot.tables_text()
        stand = bot.parse_standings(tmd, t1, t2) if tmd else {}
        if opp_team in stand and our_team in stand:
            o = dict(stand[opp_team])
            o["name"] = opp_team
            cal_rows = team_results(cal_md, opp_team,
                                    datetime.now(bot.MSK).date()) \
                if cal_md else []
            body.append(status_block(o, stand[our_team], cal_rows))
    except Exception:
        print("Пост соперника: статус не собран (продолжаем):")
        print(traceback.format_exc())
    # Последние матчи соперника
    try:
        if cal_md:
            rows = team_results(cal_md, opp_team,
                                datetime.now(bot.MSK).date())
            if rows:
                body.append("\n📈 <b>ПОСЛЕДНИЕ МАТЧИ СОПЕРНИКА</b>\n\n")
                for r in rows:
                    body.append("• " + str(r["date"][2]) + "."
                                + format(r["date"][1], "02d") + " — "
                                + str(r["mine"]) + ":" + str(r["his"])
                                + " (" + r["res"] + ", "
                                + bot.esc(r["other"]) + ")\n")
    except Exception:
        print("Пост соперника: последние матчи не собраны (продолжаем)")
    # Личные встречи или дебют
    try:
        h2h = h2h_info(match_url, our_team)
        if h2h:
            total = h2h.get("total") or (h2h.get("our_wins", 0)
                                         + h2h.get("opp_wins", 0)
                                         + len(h2h["rows"]))
            body.append("\n🤝 <b>ЛИЧНЫЕ ВСТРЕЧИ</b>\n\n"
                        + str(total) + " "
                        + bot.plural(total, "матч", "матча", "матчей")
                        + ", побед у нас " + str(h2h.get("our_wins", 0))
                        + ", у соперника " + str(h2h.get("opp_wins", 0))
                        + ", мячи " + str(h2h.get("our_goals", 0)) + ":"
                        + str(h2h.get("opp_goals", 0)) + "\n")
            for row in h2h["rows"][:3]:
                body.append("• " + bot.esc(row) + "\n")
        else:
            body.append("\n🤝 <b>ЛИЧНЫЕ ВСТРЕЧИ</b>\n\n"
                        "Дебют — встречаемся впервые!\n")
    except Exception:
        print("Пост соперника: история не собрана (продолжаем)")
    # Ключевые игроки соперника: ростовка из полного HTML
    try:
        body.append(key_players_block(opp_id))
    except Exception:
        print("Пост соперника: игроки не собраны (продолжаем):")
        print(traceback.format_exc())
    # Досье соперника: строка текущего сезона
    try:
        d = dossier(opp_id)
        if d:
            rate = d["yc"] / max(1, d["games"])
            if rate >= 0.4:
                manner = "играют жёстко — карточки для них обычное дело"
            elif rate >= 0.2:
                manner = "умеренно жёсткая манера игры"
            else:
                manner = "играют деликатно, без грубости"
            body.append(
                "\n🛡 <b>ДОСЬЕ СОПЕРНИКА</b> (текущий сезон)\n\n"
                + str(d["games"]) + " "
                + bot.plural(d["games"], "матч", "матча", "матчей")
                + ": побед " + str(d["wins"]) + ", ничьих "
                + str(d["draws"]) + ", поражений " + str(d["losses"])
                + "\nСредний счёт за игру: "
                + num_str(d["gf"] / max(1, d["games"])) + ":"
                + num_str(d["ga"] / max(1, d["games"]))
                + "\nДисциплина: " + str(d["yc"]) + " ЖК, "
                + str(d["rc"]) + " КК — " + manner + "\n")
    except Exception:
        print("Пост соперника: досье не собрано (продолжаем):")
        print(traceback.format_exc())
    body.append("\nВсе карты на стол — остаётся обыграть их на поле!"
                " ⚽🔥")
    return "\n".join(body)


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
