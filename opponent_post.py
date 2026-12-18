# -*- coding: utf-8 -*-
"""Пятничный пост «Соперник недели» — отдельный runner.
bot.py не изменяется: загрузчики, парсеры и send() переиспользуются
через import bot. Режим задаётся окружением:
  prod      — пост уходит в CHANNEL_2 + CHANNEL_3 (маршруты bot.py);
  test_log  — только лог (ручная отладка парсеров).
Состояние хранится в собственном файле opponent_state.json —
пост уходит один раз на каждый матч."""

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

VERSION = "opponent-1.1 (18.12.2026)"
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
    """Прошедшие матчи команды из календаря: дата, счёт (мячи команды
    : мячи соперника), результат В/Н/П, имя соперника."""
    out = []
    tk = (today.year, today.month, today.day)
    lines = cal_md.splitlines()
    for i, raw in enumerate(lines):
        s = raw.strip()
        if name not in s or "ollf.ru/match/" not in s:
            continue
        date = None
        for j in range(i, max(-1, i - 30), -1):
            date = bot.line_date(lines[j].strip(), today)
            if date:
                break
        near = " | ".join(x.strip() for x in lines[max(0, i - 2): i + 3]
                          if x.strip())
        sm = bot.SCORE_ANY.search(near)
        if not date or not sm:
            continue
        if date >= tk:
            continue
        a, b = int(sm.group(1)), int(sm.group(2))
        other = ""
        for c in bot.find_brackets(s):
            c2 = c.strip()
            if (c2 and not c2.startswith("!") and c2 != name
                    and "http" not in c2 and not bot.is_junk(c2)):
                other = c2
                break
        home = s.find(name) < s.find(other) if other else True
        mine, his = (a, b) if home else (b, a)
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
    """Досье команды со страницы статистики 'team/<id>/stats' — строка
    «За все время» (без привязки к годам). Порядок колонок по скрину:
    И, В, ВО, ВТН, Н, ПТН, ПО, П, МЗ, МП, ЖК, КК. Черновой парсер:
    формат подтверждаем ручным прогоном test_log."""
    if not team_id:
        return None
    md = bot.jina("https://ollf.ru/team/" + str(team_id) + "/stats")
    if not md:
        return None
    idx = md.lower().find("за все время")
    if idx < 0:
        print("Досье: строка 'За все время' не найдена (для отладки), "
              "начало страницы:", md[:500].replace("\n", " ¶ "))
        return None
    nums = [int(x) for x in re.findall(r"\d{1,4}", md[idx: idx + 400])]
    if len(nums) < 12:
        print("Досье: мало чисел в строке (для отладки):", nums[:15])
        return None
    d = {"games": nums[0],
         "wins": nums[1] + nums[2] + nums[3],
         "draws": nums[4],
         "losses": nums[5] + nums[6] + nums[7],
         "gf": nums[8], "ga": nums[9],
         "yc": nums[10], "rc": nums[11]}
    # Контроль сходимости: победы + ничьи + поражения = матчи
    if d["wins"] + d["draws"] + d["losses"] != d["games"]:
        print("Досье: разбор сошёлся неверно (для отладки):", d)
        return None
    return d


def parse_players(team_id):
    """Игроки со страницы заявки: (номер, имя, голы, ассисты).
    ЧЕРНОВОЙ ПАРСЕР: реальный формат таблицы заявки не подтверждён —
    каждую строку с именем печатаем в лог целиком, чтобы по следующему
    прогону понять, какой столбец что значит. Пока пробуем гипотезу:
    после имени первые два числа — голы и ассисты."""
    if not team_id:
        return []
    app = bot.jina("https://ollf.ru/tournament/" + TOURN_ID
                   + "/teams/application?team_id=" + str(team_id))
    if not app:
        return []
    out = []
    for line in app.splitlines():
        s = line.strip()
        if "|" in s:
            s = s.replace("|", " ").strip()
        s = bot.PAT_LINK.sub(lambda m: m.group(1), s)
        nm = bot.NAME_RE.search(s)
        if not nm:
            continue
        head = s[max(0, nm.start() - 6): nm.start()]
        hm = re.search(r"(\d{1,2})\s*$", head)
        num = int(hm.group(1)) if hm else None
        tail = s[nm.end(): nm.end() + 80]
        ints = [int(x) for x in re.findall(r"\d{1,2}", tail)]
        g = ints[0] if ints else 0
        a = ints[1] if len(ints) > 1 else 0
        print("Игрок-кандидат:", num, nm.group(0), "| голы:", g,
              "| пас:", a, "| строка:", s[:140])
        out.append({"num": num, "name": nm.group(0).strip(),
                    "g": g, "a": a})
    return out


def key_players_block(team_id, team_name):
    """Блок «Ключевые игроки соперника»: топ-3 бомбардиров, топ-3
    ассистентов, топ-3 по гол+пас — с номерами. Блок опускается,
    если парсер не собрал ни одного игрока с ненулевой статистикой."""
    players = [p for p in parse_players(team_id) if p["g"] or p["a"]]
    if not players:
        print("Ключевые игроки не распознаны — блок опускается")
        return ""

    def tag(p):
        n = "№" + str(p["num"]) if p["num"] is not None else "№?"
        return "№" if False else n + " " + bot.esc(p["name"])

    scorers = sorted(players, key=lambda p: (-p["g"], -p["a"]))[:3]
    assists = sorted(players, key=lambda p: (-p["a"], -p["g"]))[:3]
    combo = sorted(players,
                   key=lambda p: (-(p["g"] + p["a"]), -p["g"]))[:3]
    lines = ["\n🥇 <b>КЛЮЧЕВЫЕ ИГРОКИ СОПЕРНИКА</b>\n"]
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
    # Ключевые игроки соперника (черновой парсер)
    try:
        body.append(key_players_block(opp_id, opp_team))
    except Exception:
        print("Пост соперника: игроки не собраны (продолжаем):")
        print(traceback.format_exc())
    # Досье команды за всё время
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
                "\n🛡 <b>ДОСЬЕ СОПЕРНИКА</b> (за всё время в лиге)\n\n"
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
