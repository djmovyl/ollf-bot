# patch_bot.py — патчит bot.py до версии 2.57:
# экономия токенов Jina (кэш таблицы, редкие перечитки HTML/md,
# счётчик трат ключа). Запуск: python patch_bot.py
import io, shutil, sys

SRC = "bot.py"

with io.open(SRC, encoding="utf-8") as f:
    code = f.read()

if "_KEY_SPENDS" in code:
    print("Похоже, патч уже применён — выходим без изменений")
    sys.exit(0)

# ---- вставка новой функции кэша таблицы ----
FUNC = r'''
def standings_with_cache(st, t1, t2):
    """Standings с кэшем в состоянии: страница таблиц — самая дорогая
    в пайплайне (~780 КБ), а стендинги нужны только для блока в анонсе.
    Кэш годен STANDINGS_TTL_H часов и переживает ежедневный сброс
    состояния. Принимается, только если обе команды совпадают."""
    cache = st.get("standings_cache") or {}
    if (cache.get("data") and cache.get("ts")
            and time.time() - cache["ts"] < STANDINGS_TTL_H * 3600
            and set(cache.get("teams") or []) >= {t1, t2}):
        age_h = (time.time() - cache["ts"]) / 3600
        print("Таблица из кэша (возраст", format(age_h, ".1f"),
              "ч) — страницу не качаем, экономим токены")
        return cache["data"]
    tmd = tables_text()
    data = parse_standings(tmd, t1, t2) if tmd else {}
    if data and len(data) == 2:
        st["standings_cache"] = {"data": data, "ts": time.time(),
                                 "teams": [t1, t2]}
        try:
            save_state(st)
            print("Таблица скачана и закэширована (TTL",
                  STANDINGS_TTL_H, "ч)")
        except Exception:
            pass
    return data
'''

OLD_REREAD = r'''        time.sleep(LIVE_POLL_SEC)
        bypass_now = force_bypass
        force_bypass = False
        nmd = jina(match_url, must_contain="teams/application",
                   no_cache=bypass_now)
        if nmd:
            md = nmd
        nhtml = jina_full_html(match_url, no_cache=bypass_now)
        if nhtml:
            html = nhtml
        nproto = jina(match_url + "?active=protocol", no_cache=bypass_now)
        if nproto:
            proto = nproto
        sig = (hashlib.md5((nproto or "").encode("utf-8", "ignore"))
               .hexdigest()
               + "|" + hashlib.md5((nhtml or "").encode("utf-8", "ignore"))
               .hexdigest())
        if sig == prev_sig:
            stale_rounds += 1
        else:
            stale_rounds = 0
        prev_sig = sig'''

NEW_REREAD = r'''        time.sleep(LIVE_POLL_SEC)
        iter_n += 1
        bypass_now = force_bypass
        force_bypass = False
        # Протокол — каждую итерацию: главный источник событий,
        # лаг поста — до минуты
        nproto = jina(match_url + "?active=protocol", no_cache=bypass_now)
        if nproto:
            proto = nproto
        # Полный HTML — раз в HTML_REREAD_MIN минут (самая дорогая
        # страница); при байпасе не откладываем: карточки различаются
        # только по HTML
        nhtml = ""
        if bypass_now or iter_n % HTML_REREAD_MIN == 0:
            nhtml = jina_full_html(match_url, no_cache=bypass_now)
            if nhtml:
                html = nhtml
        # md — раз в MD_REREAD_MIN минут: нужен для шапки и финального
        # счёта; в финале свежий HTML важнее, поэтому md не спешим
        if bypass_now or iter_n % MD_REREAD_MIN == 0:
            nmd = jina(match_url, must_contain="teams/application",
                       no_cache=bypass_now)
            if nmd:
                md = nmd
        # Застой считаем только по протоколу: он перечитывается каждую
        # итерацию, а HTML и md вне своего графика пустые — включать их
        # в сигнатуру давало бы ложный «застой» каждые 3-4 минуты
        if nproto:
            sig = hashlib.md5(
                nproto.encode("utf-8", "ignore")).hexdigest()
            if sig == prev_sig:
                stale_rounds += 1
            else:
                stale_rounds = 0
            prev_sig = sig
        if _KEY_SPENDS["n"]:
            print("Трат ключа Jina за прогон:", _KEY_SPENDS["n"])'''

pairs = [
    (r'''VERSION = "bot-2.56 (21.12.2026)"''',
     r'''VERSION = "bot-2.57 (21.12.2026)"'''),
    (r'''_LAST_KEY_TS = {"ts": 0.0}''',
     r'''_LAST_KEY_TS = {"ts": 0.0}

# Счётчик трат ключа за прогон: печатаем в итерациях живого цикла
# и в конце реплея — единица сверки с расходом в кабинете Jina
_KEY_SPENDS = {"n": 0}'''),
    (r'''LIVE_LOOP_LIMIT_MIN = 150''',
     r'''LIVE_LOOP_LIMIT_MIN = 150
# Экономия ключа Jina в живом цикле: полный HTML — самая дорогая
# страница, перечитываем его раз в HTML_REREAD_MIN минут; md нужен
# только для шапки и финального счёта — раз в MD_REREAD_MIN минут.
# Протокол — главный источник событий, перечитывается каждую итерацию.
HTML_REREAD_MIN = 5
MD_REREAD_MIN = 15
# Кэш турнирной таблицы: страница таблиц — самая дорогая в пайплайне,
# а стендинги нужны только для блока в анонсе. TTL — 48 часов.
STANDINGS_TTL_H = 48'''),
    (r'''                    if with_key:
                        _LAST_KEY_TS["ts"] = time.time()''',
     r'''                    if with_key:
                        _LAST_KEY_TS["ts"] = time.time()
                        _KEY_SPENDS["n"] += 1'''),
    (r'''    return ("📊 <b>Турнирное положение</b>\n\n🔵 " + ln(our_team, our)
            + "\n⚪ " + ln(opp_team, opp))''',
     r'''    return ("📊 <b>Турнирное положение</b>\n\n🔵 " + ln(our_team, our)
            + "\n⚪ " + ln(opp_team, opp))''' + FUNC),
    (r'''    tmd = tables_text()
    standings = parse_standings(tmd, t1, t2) if tmd else {}''',
     r'''    standings = standings_with_cache(load_state(), t1, t2)'''),
    (r'''                                       "fetch_path") if k in st})''',
     r'''                                       "fetch_path",
                                       "standings_cache") if k in st})'''),
    (r'''        standings_text = ""
        try:
            tmd = tables_text()
            if tmd:
                standings = parse_standings(tmd, t1, t2)
                standings_text = standings_block(standings, t1, t2)''',
     r'''        standings_text = ""
        try:
            standings = standings_with_cache(st, t1, t2)
            standings_text = standings_block(standings, t1, t2)'''),
    (r'''    loop_deadline = now + timedelta(minutes=LIVE_LOOP_LIMIT_MIN)''',
     r'''    iter_n = 0
    loop_deadline = now + timedelta(minutes=LIVE_LOOP_LIMIT_MIN)'''),
    (OLD_REREAD, NEW_REREAD),
    (r'''                        sync_stats_safe(st, force=True,
                                        match_url=match_url)
                        return''',
     r'''                        sync_stats_safe(st, force=True,
                                        match_url=match_url)
                        print("Трат ключа Jina за прогон:",
                              _KEY_SPENDS["n"])
                        return'''),
    (r'''    # Финальный синк: страница заявки уже включает сыгранный матч
    sync_stats_safe(st, force=True, match_url=MATCH_URL)''',
     r'''    # Финальный синк: страница заявки уже включает сыгранный матч
    sync_stats_safe(st, force=True, match_url=MATCH_URL)
    print("Трат ключа Jina за реплей:", _KEY_SPENDS["n"])'''),
]

for i, (old, new) in enumerate(pairs, 1):
    n = code.count(old)
    if n != 1:
        print("ОШИБКА: фрагмент", i, "найден", n, "раз (ожидался 1) —",
              "патч прерван, bot.py не изменён")
        sys.exit(1)
    code = code.replace(old, new)

shutil.copy(SRC, SRC + ".bak")
with io.open(SRC, "w", encoding="utf-8") as f:
    f.write(code)
print("Готово: bot.py обновлён до 2.57 (резерв — bot.py.bak)")
