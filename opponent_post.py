# -*- coding: utf-8 -*-
"""Пятничный пост «Соперник недели» — отдельный runner.
bot.py не изменяется: загрузчики, парсеры и send() переиспользуются
через import bot. Режим задаётся окружением:
  prod      — пост уходит в CHANNEL_2 + CHANNEL_3 (маршруты bot.py);
  test_log  — только лог (ручная отладка парсеров).
Состояние хранится в собственном файле opponent_state.json —
пост уходит один раз на каждый матч."""

import os
import json
import re
from datetime import datetime

# Режим нужно выставить ДО import bot: от него зависят STATE_FILE
# и маршруты send() внутри bot.py
MODE = os.environ.get("OPP_MODE", "prod").strip().strip('"')
os.environ["BOT_MODE"] = MODE
import bot

VERSION = "opponent-1.0 (18.12.2026)"
OWN_STATE = "opponent_state.json"


def load_own():
    try:
        with open(OWN_STATE) as f:
            return json.load(f)
    except Exception:
        return {}


def save_own(s):
    with open(OWN_STATE, "w") as f:
        json.dump(s, f)


def team_results(cal_md, name, today, limit=5):
    """Прошедшие матчи команды из календаря: дата, счёт (мячи команды
    : мячи соперника), результат В/Н/П, имя соперника."""
    out = []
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
        if date >= today:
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
    # Ориентация: левая колонка — первая команда истории
    res["our_wins"] = (res.get("left_wins", 0)
                       if t1h == our_team else res.get("right_wins", 0))
    res["opp_wins"] = (res.get("right_wins", 0)
                       if t1h == our_team else res.get("left_wins", 0))
    res["our_goals"] = (res.get("left_goals", 0)
                        if t1h == our_team else res.get("right_goals", 0))
    res["opp_goals"] = (res.get("right_goals", 0)
                        if t1h == our_team else res.get("left_goals", 0))
    return res


def top_scorers(team_id, limit=3):
    """Топ-бомбардиры со страницы заявки. Черновик: точный формат
    страницы статистики ещё не подтверждён — при неудаче печатаем
    сырое окно в лог и возвращаем [] (блок опускается)."""
    if not team_id:
        return []
    app = bot.jina("https://ollf.ru/tournament/" +
                   bot.CALENDAR_URL.split("/tournament/")[1].split("/")[0]
                   + "/teams/application?team_id=" + str(team_id))
    if not app:
        return []
    out = []
    for line in app.splitlines():
        if "|" in line:
            line = line.replace("|", " ").strip()
        m = re.search(bot.NAME_RE.pattern + r"[^\d]{0,30}(\d{1,3})", line)
        if m and not bot.is_junk(m.group(0)):
            out.append((m.group(0).strip(), int(m.group(1))))
    out.sort(key=lambda p: -p[1])
    if out:
        return out[:limit]
    idx = app.find(str(team_id))
    print("Бомбардиры не распознаны (для отладки), окно заявки:",
          app[max(0, idx - 100): idx + 900].replace("\n", " ¶ "))
    return []


def build_post(match_url, mdate=None, mtime=None, venue=None, cal_md=""):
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
    if not mdate or not mtime:
        try:
            p_date, p_time, p_loc = bot.extract_match_info(
                md, "", t1, t2, quiet=True)
        except Exception:
            p_date, p_time, p_loc = None, None, "уточняется"
        mdate = mdate or p_date
        mtime = mtime or p_time
        venue = venue or p_loc
    time_str = None
    if mtime:
        time_str = format(mtime[0], "02d") + ":" + format(mtime[1], "02d")
    body = ["🎯 <b>СОПЕРНИК НЕДЕЛИ — «" + bot.esc(opp_team) + "»</b>\n\n"]
    if mdate:
        y, mo, d = mdate
        body.append("🗓 " + str(d) + " " + bot.MONTHS_RU[mo - 1] + ", "
                    + bot.WEEKDAYS_RU[datetime(y, mo, d).weekday()]
                    + ", " + (time_str or "уточняется") + " (МСК)\n")
    else:
        body.append("🗓 Дата уточняется\n")
    if venue:
        body.append("🗺 " + bot.esc(venue).upper() + "\n")
    if bot.STREAM_URL:
        body.append(bot.stream_link() + "\n")
    # Турнирное положение обеих команд
    try:
        tmd = bot.tables_text()
        stand = bot.parse_standings(tmd, t1, t2) if tmd else {}
        sb = bot.standings_block(stand, t1, t2)
        if sb:
            body.append("\n" + sb + "\n")
    except Exception:
        print("Пост соперника: таблицы не собраны (продолжаем)")
    # Последние матчи соперника из календаря
    try:
        if cal_md:
            rows = team_results(cal_md, opp_team, datetime.now(bot.MSK).date())
            if rows:
                body.append("\n📈 <b>Последние матчи соперника</b>\n")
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
            body.append("\n🤝 <b>Личные встречи</b>: " + str(total)
                        + " матч(а/ей), побед у нас "
                        + str(h2h.get("our_wins", 0))
                        + ", у соперника " + str(h2h.get("opp_wins", 0))
                        + ", мячи " + str(h2h.get("our_goals", 0)) + ":"
                        + str(h2h.get("opp_goals", 0)) + "\n")
            for row in h2h["rows"][:3]:
                body.append("• " + bot.esc(row) + "\n")
        else:
            body.append("\n🤝 <b>Личные встречи</b>: дебют — "
                        "встречаемся впервые!\n")
    except Exception:
        print("Пост соперника: история не собрана (продолжаем)")
    # Топ-бомбардиры (черновой блок)
    try:
        ours = top_scorers(ids.get(our_team))
        theirs = top_scorers(ids.get(opp_team))
        if ours or theirs:
            body.append("\n🥇 <b>Лучшие бомбардиры</b>\n")
            if ours:
                body.append("FC ITPROVIDER: " + ", ".join(
                    bot.esc(n) + " — " + str(g) for n, g in ours) + "\n")
            if theirs:
                body.append("«" + bot.esc(opp_team) + "»: " + ", ".join(
                    bot.esc(n) + " — " + str(g) for n, g in theirs) + "\n")
    except Exception:
        print("Пост соперника: бомбардиры не собраны (продолжаем)")
    body.append("\nВ бой, ITPROVIDER! 💪")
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
    if st.get("opponent_post_match") == match_url:
        print("Пост для этого матча уже отправлен — выходим")
        return
    tk = (now.year, now.month, now.day)
    if mdate and mdate < tk:
        print("Ближайший матч в прошлом (вероятен перенос) — выходим")
        return
    print("Собираем пост соперника:", match_url)
    try:
        post = build_post(match_url, mdate, mtime, venue, cal)
    except Exception:
        print("Пост соперника не собрался:")
        print(__import__("traceback").format_exc())
        return
    if not post:
        return
    print("---- ПОСТ СОПЕРНИКА ----")
    bot.send(post)
    st["opponent_post_match"] = match_url
    st["opponent_post_date"] = now.strftime("%Y-%m-%d")
    save_own(st)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        print(traceback.format_exc())
        raise
