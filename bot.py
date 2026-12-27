import os, re, time, json, hashlib, requests, traceback
from datetime import datetime, timedelta, timezone

VERSION = "bot-2.69 (27.12.2026)"

TOKEN = os.environ.get("BOT_TOKEN", "")
CHANNEL = os.environ.get("CHANNEL", "")
# Группа-зеркало и основной канал ФК: в prod боевые посты идут
# в CHANNEL_2 + CHANNEL_3, CHANNEL — только тестовая площадка
CHANNEL_2 = os.environ.get("CHANNEL_2", "")
CHANNEL_3 = os.environ.get("CHANNEL_3", "")
TG_API = os.environ.get("TG_API_URL", "https://api.telegram.org")
TG_PROXY_SECRET = os.environ.get("TG_PROXY_SECRET", "")
JINA_KEY = os.environ.get("JINA_API_KEY", "")
# Firecrawl — платная резервная ступень после бесплатных путей
FIRECRAWL_API_KEY = os.environ.get("FIRECRAWL_API_KEY", "")
# Эндпоинты по приоритету: v2 актуален, v1 — запасной (410 у старого)
FIRECRAWL_APIS = ["https://api.firecrawl.dev/v2/scrape",
                  "https://api.firecrawl.dev/v1/scrape"]
# Бюджет платных трат за прогон. Настраивается env-переменной.
FIRECRAWL_MAX_PER_RUN = int(
    os.environ.get("FIRECRAWL_MAX_PER_RUN", "100"))
# Фото анонса: файл assets/preview.jpg (приоритет) или секрет
ANNOUNCE_PHOTO_URL = os.environ.get("ANNOUNCE_PHOTO", "").strip()
ANNOUNCE_PHOTO_FILE = "assets/preview.jpg"
CALENDAR_URL = "https://ollf.ru/tournament/1067343/calendar"
TABLES_URL = "https://ollf.ru/tournament/1067343/tables"
OUR_KEY = "ITPROVIDER"
# prod — боевой; test_log — полный сценарий, посты только в лог;
# test_live — реплей матча MATCH_URL, посты только в лог
MODE = os.environ.get("BOT_MODE", "test_log").strip().strip('"').lstrip("\\")
PAST_MATCH = MODE != "test_log"
MATCH_URL = os.environ.get("BOT_TEST_MATCH", "").strip() \
    or "https://ollf.ru/match/5905529"
START_H, START_M = 18, 0
DURATION_MIN = 75
LINEUP_CHECK_BEFORE = 20
LIVE_POLL_SEC = 60
LIVE_LOOP_LIMIT_MIN = 150
HTML_REREAD_MIN = 5
MD_REREAD_MIN = 15
STANDINGS_TTL_H = 48
VK_TRANSLATION = "https://vkvideo.ru/@club154907309/all"
STREAM_URL = os.environ.get("STREAM_URL", VK_TRANSLATION)
STATE_FILE = {"prod": "prod_state.json",
              "test_log": "test_state.json",
              "test_live": "test_live_state.json"}[MODE]

try:
    import postgen as pg
except ImportError:
    pg = None
    print("postgen.py не найден — посты пойдут старым форматом")

STATS_KEYS = ("season_stats", "stats_synced_at", "stats_synced_match_urls")
_DEBUG_DUMPED = {"events": False, "lineups": False, "score": False}
_LAST_KEY_TS = {"ts": 0.0}
_KEY_SPENDS = {"n": 0}
_FC_SPENDS = {"n": 0}
_FC_EXHAUSTED = {"flag": False}
# Реплей сыгранного матча: шапка страницы прошлого матча разрешена
_ALLOW_PAST_DATES = {"flag": False}

# Служебные константы регулярок: без опасных последовательностей
BS = chr(92)
LB, RB, LP, RP, S = BS + "[", BS + "]", BS + "(", BS + ")", BS + "s"

TIME_PAT = re.compile(r"(\d{1,3})'(?:\s*(\d{1,2})\s*[\"″'’]{1,2})?")
SCORE_END = re.compile(r"(\d{1,2})\s*:\s*(\d{1,2})\s*$")
SCORE_ANY = re.compile(r"(\d{1,2})\s*[:\-–—]\s*(\d{1,2})")
NAME = r"[А-ЯЁ][а-яё\-]+"
NAME_RE = re.compile(NAME + r"\s+" + NAME)

IMG_MD = re.compile(
    "!" + LB + "[^" + RB + "]*" + RB + LP + "[^" + RP + "]*" + RP)
PAT_LINK = re.compile(
    LB + "([^" + RB + "]*)" + RB + LP + "[^" + RP + "]*" + RP)
# v2.64: маркер пункта списка [-*] — Firecrawl использует '- '
# Опциональная ссылка-картинка внутри текста ссылки (v2.65): запись
# игрока Firecrawl после склейки содержит '[![Фото](img) Имя Фамилия]'
OPT_IMG = ("!" + LB + "[^" + RB + "]*" + RB + LP + "[^" + RP + "]*" + RP)
PAT_P = re.compile(
    r"[-*]\s+(\d{1,2})\s+" + LB + "(?:" + OPT_IMG + r")?\s*"
    + "(" + NAME + r")\s+(" + NAME + r")"
    + r"([^" + RB + "]*)" + RB + LP
    + r"\s*https://ollf\.ru/player/", re.I)
PAT_TEAM = re.compile(
    LB + r"([^" + LB + RB + "!]+?)" + RB + LP
    + r"https://ollf\.ru/tournament/\d+/teams/application\?team_id=\d+",
    re.I)

# --- Живая лента онлайн-табло (HTML страницы матча) ---
LIVE_BLOCK = re.compile(
    r'<li class="match-broadcast__event">(.*?)</li>', re.S)
LIVE_MIN = re.compile(r'event-min[^>]*>\s*(\d+)\'\s*(\d+)?')
LIVE_ICON = re.compile(r'event-ico.*?<svg class="([\w-]+)"', re.S)
LIVE_PRIMARY = re.compile(
    r'comment-primary">\s*([^<]+?)\s*(?:<span|</div>)')
LIVE_MUTED = re.compile(r'comment-muted">\s*([^<]+?)\s*<')
LIVE_TEAM = re.compile(r'comment-logo"><img src="[^"]*/team/(\d+)/')

OUR_TEAM_ID = 1381365

CARD_RED = ("кк", "красн", "🟥", "red card", "удал",
            "card-red", "card_red", "redcard")
CARD_YELLOW = ("жк", "жёлт", "желт", "жолт", "🟨", "yellow card",
               "предупреждение", "card-yellow", "card_yellow",
               "yellowcard")
WORD_AUTOGOAL = "автогол"

JUNK = ("кубок", "чемпионат", "лига", "турнир", "календарь", "группа",
        "сезон", "тур ", "оллф", "статистика", "таблица", "протокол",
        "события")
MONTHS_RU = ("января февраля марта апреля мая июня "
             "июля августа сентября октября ноября декабря").split()
WEEKDAYS_RU = ("понедельник вторник среда четверг "
               "пятница суббота воскресенье").split()
MSK = timezone(timedelta(hours=3))
MONTH_RE = "|".join(MONTHS_RU)

CITY_WORDS = ("нижнекамск", "казань", "альметьевск", "чебоксары",
              "уфа", "нижний", "новгород", "набережные", "челны",
              "москва", "татарстан", "чемпионат", "лига", "турнир",
              "матч", "соперник", "емпионат")
# Токены площадок, которые встречаются отдельной строкой
VENUE_ALONE = ("тасма", "манеж физра", "манеж физрукова")

# Шапка матч-дня: '15 ноября / воскресенье / 20:00'
DT_LINE = re.compile(
    r"(\d{1,2})\s+(" + MONTH_RE + r")[^:]{0,30}?(\d{1,2}):(\d{2})",
    re.I)
NUM_DATE = re.compile(r"\b(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?\b")
TIME_ONLY = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
VENUE_CTX = re.compile(
    "(Манеж|Стадион|Арена|Спорткомплекс|ФОК|Тасма)" + S + "+"
    + "[A-ZА-ЯЁA-Za-z0-9][^" + S + "|,;]*")
VENUE_STRIP = ".,;:!?()[]|«»\"'*"

OUR_IS_HOME = True
LOCATION = "уточняется"
TIME_STR = "уточняется"

# Порядок путей загрузки: удачный путь запоминается в состоянии.
# Firecrawl — последний, платный, только после заглушек бесплатных
PATH_PREF = ["worker", "allorigins", "codetabs", "direct", "jina",
             "firecrawl"]


def disp_name(nm):
    """Имя для постов: без хвоста 'Казань' (как на вывеске)."""
    return re.sub(r"\s+Казань$", "", (nm or "").strip())


def score_big(sc):
    """Счёт кейкап-цифрами: (4,3) -> '4️⃣ : 3️⃣'."""
    def digits(n):
        return " ".join(chr(48 + int(c)) + chr(0xFE0F) + chr(0x20E3)
                        for c in str(n))
    return digits(sc[0]) + " : " + digits(sc[1])


def stream_link():
    if not STREAM_URL:
        return ""
    return "📺 <a href=\"" + esc(STREAM_URL) + "\">Ссылка на трансляцию</a>"


def tg(method, **p):
    last = None
    for attempt in range(4):
        try:
            r = requests.post(
                TG_API.rstrip("/") + "/bot" + TOKEN + "/" + method,
                data=p, timeout=30,
                headers={"x-proxy-secret": TG_PROXY_SECRET})
            return r.json()
        except Exception as e:
            last = e
            print("Telegram ошибка (попытка", attempt + 1, "из 4):", e)
            time.sleep(5)
    raise last


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def send(text):
    if MODE == "prod":
        for ch in (CHANNEL_2, CHANNEL_3):
            if not ch:
                continue
            res = tg("sendMessage", chat_id=ch, text=text[:3900],
                     parse_mode="HTML")
            if not res.get("ok"):
                print("Telegram error (" + str(ch) + "):", res)
        return
    print("[ТЕСТ] Сообщение НЕ отправлено в канал:")
    print(text.replace("<b>", "").replace("</b>", ""))


def announce_photo():
    """Фото анонса: локальный файл приоритетнее секрета ANNOUNCE_PHOTO."""
    if os.path.exists(ANNOUNCE_PHOTO_FILE):
        return ANNOUNCE_PHOTO_FILE
    return ANNOUNCE_PHOTO_URL


def _send_photo_to(ch, photo, caption):
    data = {"chat_id": ch, "parse_mode": "HTML"}
    if caption:
        data["caption"] = caption[:1024]
    if photo.startswith("http"):
        return requests.post(
            TG_API.rstrip("/") + "/bot" + TOKEN + "/sendPhoto",
            data=data, timeout=60,
            headers={"x-proxy-secret": TG_PROXY_SECRET}).json()
    with open(photo, "rb") as f:
        return requests.post(
            TG_API.rstrip("/") + "/bot" + TOKEN + "/sendPhoto",
            data=data, files={"photo": f}, timeout=120,
            headers={"x-proxy-secret": TG_PROXY_SECRET}).json()


def send_with_photo(text, photo):
    """Анонс с фото: фото + подпись (лимит 1024), длинный текст —
    следом отдельно. Если фото не ушло — канал получает обычный текст."""
    if not photo:
        send(text)
        return
    if MODE != "prod":
        print("[ТЕСТ] Анонс с фото НЕ отправлен в канал:")
        print(text.replace("<b>", "").replace("</b>", ""))
        return
    caption = text if len(text) <= 1024 else ""
    for ch in (CHANNEL_2, CHANNEL_3):
        if not ch:
            continue
        sent = False
        try:
            res = _send_photo_to(ch, photo, caption)
            if res.get("ok"):
                sent = True
                if not caption:
                    time.sleep(2)
                    r2 = tg("sendMessage", chat_id=ch, text=text[:3900],
                            parse_mode="HTML")
                    if not r2.get("ok"):
                        print("Telegram error (" + str(ch) + "):", r2)
            else:
                print("sendPhoto error (" + str(ch) + "):", res)
        except Exception as e:
            print("sendPhoto error (" + str(ch) + "):", e)
        if not sent:
            res = tg("sendMessage", chat_id=ch, text=text[:3900],
                     parse_mode="HTML")
            if not res.get("ok"):
                print("Telegram error (" + str(ch) + "):", res)


def html_to_md(raw):
    """HTML в грубый маркдаун (формат парсеров). Относительные ссылки
    дополняем до абсолютных. ВАЖНО (v2.63): внутренние теги внутри
    текста ссылки заменяются пробелом, а не пустой строкой — иначе
    имена команд и ролей слипаются ('FC ITPROVIDERКазань',
    'Коротков АрсенийВР' — вратарь выпадал из состава). Ячейки
    таблицы </td> и </th> дают новую строку — без этого календарь
    склеивает время и площадки соседних матчей."""
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw,
               flags=re.I | re.S)

    def _abs_link(m):
        href = m.group(1)
        if href.startswith("//"):
            href = "https:" + href
        elif href.startswith("/"):
            href = "https://ollf.ru" + href
        text = re.sub(r"<[^>]*>", " ", m.group(2))
        text = re.sub(r"\s+", " ", text).strip()
        return "[" + text + "](" + href + ")"

    s = re.sub(r"<a\s+[^>]*href\s*=\s*[\"']([^\"']+)[\"'][^>]*>(.*?)</a>",
               _abs_link, s, flags=re.I | re.S)
    s = re.sub(r"<(br|/p|/li|/tr|/td|/th|/h[1-6])[^>]*>", "\n", s,
               flags=re.I)
    s = re.sub(r"<li[^>]*>", "* ", s, flags=re.I)
    s = re.sub(r"<img[^>]*>", " ", s, flags=re.I)
    s = strip_tags(s)
    s = re.sub(r"[ \t]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n", s)


def worker_fetch(url):
    """Путь через наш Cloudflare Worker (/proxy)."""
    try:
        r = requests.get(TG_API.rstrip("/") + "/proxy",
                         params={"url": url}, timeout=40,
                         headers={"x-proxy-secret": TG_PROXY_SECRET})
        print("worker:", url, "->", r.status_code, len(r.text))
        if r.status_code == 200 and r.text.strip():
            return r.text
    except Exception as e:
        print("worker error:", e)
    return ""


def proxy_fetch(url):
    """Путь через allorigins, возвращает сырой HTML."""
    try:
        r = requests.get("https://api.allorigins.win/raw",
                         params={"url": url}, timeout=40)
        print("allorigins:", r.status_code, len(r.text))
        if r.status_code == 200 and r.text.strip():
            return r.text
    except Exception as e:
        print("allorigins error:", e)
    return ""


def codetabs_fetch(url):
    """Путь через codetabs, без ключей."""
    try:
        r = requests.get("https://api.codetabs.com/v1/proxy",
                         params={"quest": url}, timeout=40)
        print("codetabs:", r.status_code, len(r.text))
        if r.status_code == 200 and r.text.strip():
            return r.text
    except Exception as e:
        print("codetabs error:", e)
    return ""


def direct_fetch(url, html=False):
    """Прямой запрос. ОЛЛФ отвечает 468 на серверные IP — пустая строка."""
    try:
        r = requests.get(url, timeout=30, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) "
                          "Chrome/120.0 Safari/537.36"})
        print("direct:", url, "html" if html else "md",
              "->", r.status_code, len(r.text))
        if r.status_code != 200 or not r.text.strip():
            return ""
        return r.text if html else html_to_md(r.text)
    except Exception as e:
        print("direct error:", e)
        return ""


FC_UNWRAP = re.compile(
    r"\[?!\[([^\]]*)\]\([^)]*\)\]?\(([^)]+)\)")
ESC_MD = re.compile(r"\\([\-\.\|!\(\)\[\]\#_\*\~\>\+\,\;\:\/\"\' ])")
DUP_SEQ = re.compile(r"\b(.+?)\s+\1\b")
# v2.64: ссылка, разорванная Firecrawl по строкам:
# '[Имя\n[](url)' -> '[Имя](url)'
BROKEN_LINK = re.compile(
    r"\[([^\[\]!][^\[\]]*)\n\s*[^\[\(\n]*\[\]\(([^)]+)\)")


def fc_md_clean(s):
    """Маркдаун Firecrawl -> вид парсеров (порт из opponent v1.31+).
    Цикл до стабильности:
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


def fc_fix_md(md):
    """Склейка ссылок, разорванных Firecrawl по строкам:
    '[FC ITPROVIDER
    [](url)' -> '[FC ITPROVIDER](url)'."""
    if not md:
        return md
    return BROKEN_LINK.sub(
        lambda m: "[" + m.group(1).strip() + "](" + m.group(2) + ")", md)


def _merge_broken_links(md):
    """Склейка строк внутри незакрытой ссылки ('- 16
    [![Фото](img)' + 'Имя' + 'ВР](url)') — записи протокола
    Firecrawl разорваны. Строки добавляются к буферу, пока счёт '['
    не сравняется со счётом ']'. Переводы строк внутри буфера
    сохраняются."""
    if not md:
        return md
    out = []
    buf = ""
    for ln in md.splitlines():
        s = (buf + "\n" + ln) if buf else ln
        if s.count("[") > s.count("]"):
            buf = s
            continue
        out.append(s)
        buf = ""
    if buf:
        out.append(buf)
    return "\n".join(out)


def _merge_entry_lines(md):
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
        if re.fullmatch(r"[-*]?\s*\d{1,2}\s*", s.strip()):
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
    return "\n".join(out)


def _clean_name(nm):
    """Имя команды: бэкслэши/скобки в пробелы, схлопывание пробелов
    и повторяющихся последовательностей ('Банк ДОМ.РФ Банк ДОМ.РФ
    Казань' -> 'Банк ДОМ.РФ Казань'), затем срез хвостового дубля
    ('Волна Казань Волна' -> 'Волна Казань')."""
    s = nm.replace("\\", " ")
    s = re.sub(r"[!\[\]\(\)]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    for _ in range(3):
        new = DUP_SEQ.sub(r"\1", s)
        if new == s:
            break
        s = new
    w = s.split()
    if len(w) > 2 and w[-1].lower() == w[0].lower():
        s = " ".join(w[:-1])
    return s


def firecrawl_scrape(url, fmt, timeout=60):
    """Платная резервная ступень Firecrawl. fmt: 'markdown'/'rawHtml'.
    waitFor 10000 — SafeLine WAF ОЛЛФ требует JS-челлендж, за 3 сек
    браузер Firecrawl не успевает его пройти. Малый ответ (страница
    челленджа) повтору не подлежит — кредиты не жжём."""
    if _FC_EXHAUSTED["flag"] or not FIRECRAWL_API_KEY:
        return ""
    if _FC_SPENDS["n"] >= FIRECRAWL_MAX_PER_RUN:
        print("firecrawl: бюджет прогона исчерпан — ступень пропущена")
        return ""
    headers = {"Authorization": "Bearer " + FIRECRAWL_API_KEY,
               "Content-Type": "application/json"}
    payload = {"url": url, "formats": [fmt], "onlyMainContent": False,
               "waitFor": 10000, "timeout": timeout * 1000}
    for attempt in range(3):
        r = None
        content = ""
        for api in FIRECRAWL_APIS:
            try:
                r = requests.post(api, json=payload, headers=headers,
                                  timeout=timeout + 15)
            except Exception as e:
                print("firecrawl error:", e)
                return ""
            if r.status_code == 429:
                wait = 5 * (attempt + 1)
                print("firecrawl: 429 — ждём", wait, "сек (попытка",
                      attempt + 1, "из 3)")
                time.sleep(wait)
                break
            if r.status_code == 402:
                _FC_EXHAUSTED["flag"] = True
                print("firecrawl: 402 — кредиты закончились, ступень "
                      "отключена до следующего прогона")
                return ""
            if r.status_code != 200:
                print("firecrawl:", api, url, fmt, "->", r.status_code,
                      "| ответ:", r.text[:200].replace("\n", " "))
                continue
            try:
                data = r.json().get("data", {})
            except Exception:
                print("firecrawl: ответ не разобран как JSON")
                return ""
            if fmt == "markdown":
                content = fc_md_clean(data.get("markdown") or "")
            else:
                content = data.get("rawHtml") or data.get("html") or ""
            _FC_SPENDS["n"] += 1
            print("firecrawl:", url, fmt, "-> 200", len(content),
                  "| трат за прогон:", _FC_SPENDS["n"])
            break
        if content:
            if len(content) < 500:
                print("firecrawl: контент мал (", len(content),
                      "симв.) — содержимое:",
                      content[:300].replace("\n", " "))
                return ""
            return content
        if r is None or r.status_code == 429:
            continue
        return ""
    print("firecrawl: не удалось получить контент —", url)
    return ""


def mark_key_fail():
    """Ключ Jina вернул заглушку — кулдаун 20 минут на его
    использование (переживает прогоны через состояние)."""
    try:
        s = load_state()
        s["key_fail_ts"] = time.time()
        save_state(s)
        print("Ключ Jina вернул заглушку — кулдаун 20 минут")
    except Exception:
        pass


def jina_reader(url, html=False, no_cache=False, must_contain=None):
    """Jina Reader ступенями: 2 анонимные попытки на исходном адресе,
    2 с обходом кэша (?r=2 или nonce), 1 с ключом (не чаще раза
    в 20 минут после заглушки)."""
    h0 = {"X-Return-Format": "html" if html else "markdown",
          "X-Retain-Images": "none"}
    h1 = dict(h0)
    h1["Authorization"] = "Bearer " + JINA_KEY
    sep = "&" if "?" in url else "?"
    if no_cache:
        stages = [("обход кэша", h0, url, 2)]
    else:
        stages = [("исходный", h0, url, 2),
                  ("обход кэша", h0, url + sep + "r=2", 2)]
    key_ok = True
    if JINA_KEY:
        try:
            kf = load_state().get("key_fail_ts", 0)
            if kf and time.time() - kf < 1200:
                print("Ключ Jina на кулдауне после заглушки — пропускаем")
                key_ok = False
        except Exception:
            pass
    if JINA_KEY and key_ok and ((not no_cache)
                                or (time.time()
                                    - _LAST_KEY_TS["ts"] > 300)):
        stages.append(("ключ", h1, url, 1))
    for i, (label, h, base_url, tries) in enumerate(stages):
        with_key = h is h1
        nxt = stages[i + 1][0] if i + 1 < len(stages) else None
        for attempt in range(tries):
            u = base_url
            if no_cache and not with_key:
                u = (base_url + sep + "r="
                     + str(int(time.time() * 10)) + str(attempt))
            try:
                r = requests.get("https://r.jina.ai/" + u,
                                 headers=h, timeout=60)
                print("jina" + ("*" if with_key else "") + ":",
                      url, "html" if html else "md",
                      "->", r.status_code, len(r.text),
                      "|", label, "| попытка", attempt + 1, "из", tries)
                if r.status_code == 200 and r.text.strip():
                    if with_key:
                        _LAST_KEY_TS["ts"] = time.time()
                        _KEY_SPENDS["n"] += 1
                    if must_contain \
                            and must_contain.lower() not in r.text.lower():
                        print("jina: в контенте нет маркера '"
                              + must_contain
                              + "' — похоже на заглушку анти-бота")
                        if with_key:
                            mark_key_fail()
                        continue
                    if html and not with_key and len(r.text) < 30000:
                        print("Анонимный HTML подозрительно мал"
                              + (" — следующая ступень: " + nxt
                                 if nxt else ""))
                        break
                    return r.text
                if r.status_code == 401:
                    print("Jina 401 — доступ закрыт"
                          + (", следующая ступень: " + nxt
                             if nxt else ""))
                    break
                time.sleep(10)
            except Exception as e:
                print("jina error:", e)
                time.sleep(10)
    return ""


def init_path_pref():
    """Порядок путей из состояния прошлого прогона (набор путей
    должен совпадать полностью)."""
    global PATH_PREF
    try:
        s = load_state()
        p = s.get("fetch_path")
        if p and set(p) == set(PATH_PREF):
            PATH_PREF = list(p)
            print("Порядок загрузки из состояния:", " -> ".join(PATH_PREF))
    except Exception:
        pass


def remember_path(name):
    """Удачный путь становится первым."""
    global PATH_PREF
    if not PATH_PREF or PATH_PREF[0] == name:
        return
    PATH_PREF.remove(name)
    PATH_PREF.insert(0, name)
    print("Порядок загрузки теперь:", " -> ".join(PATH_PREF))
    try:
        s = load_state()
        s["fetch_path"] = list(PATH_PREF)
        save_state(s)
    except Exception:
        pass


def jina(url, html=False, must_contain=None, no_cache=False):
    """Общий загрузчик: пути в запомненном порядке (worker, прокси,
    direct, Jina Reader, Firecrawl). must_contain — маркер настоящей
    страницы, заглушка анти-бота им отбрасывается."""
    for name in list(PATH_PREF):
        if name == "worker":
            raw = worker_fetch(url)
        elif name == "allorigins":
            raw = proxy_fetch(url)
        elif name == "codetabs":
            raw = codetabs_fetch(url)
        elif name == "direct":
            raw = direct_fetch(url, html=True)
        elif name == "firecrawl":
            raw = firecrawl_scrape(url, "rawHtml" if html else "markdown")
        elif name == "jina":
            raw = jina_reader(url, html, no_cache, must_contain)
        else:
            raw = None
        if not raw:
            continue
        md = raw if (name in ("jina", "firecrawl") or html) \
            else html_to_md(raw)
        if must_contain and must_contain.lower() not in md.lower():
            print(name + ": в контенте нет маркера '" + must_contain
                  + "' — похоже на заглушку анти-бота, идём дальше")
            continue
        remember_path(name)
        return raw if (name in ("jina", "firecrawl") or html) else md
    return ""


def jina_full_html(url, no_cache=False):
    """Полный HTML: у каждого пути проверка 'подозрительно мал'.
    Firecrawl отдаёт rawHtml с рендерингом JS."""
    best = ""
    for name in list(PATH_PREF):
        if name == "worker":
            raw = worker_fetch(url)
        elif name == "allorigins":
            raw = proxy_fetch(url)
        elif name == "codetabs":
            raw = codetabs_fetch(url)
        elif name == "direct":
            raw = direct_fetch(url, html=True)
        elif name == "firecrawl":
            raw = firecrawl_scrape(url, "rawHtml")
        else:
            raw = jina_reader(url, html=True, no_cache=no_cache)
        if len(raw) >= 50000:
            remember_path(name)
            return raw
        if len(raw) > len(best):
            best = raw
        print("Полный HTML мал (", len(raw),
              "байт) у пути", name, "— пробуем следующий")
    if best:
        remember_path("jina" if PATH_PREF[-1] == "jina" else PATH_PREF[0])
    return best


def find_brackets(s):
    res = []
    i = 0
    while True:
        a = s.find("[", i)
        if a < 0:
            break
        b = s.find("]", a + 1)
        if b < 0:
            break
        res.append(s[a + 1:b])
        i = b + 1
    return res


def strip_tags(html):
    return re.sub("<[^>]*>", " ", html)


def html_text(html):
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html,
               flags=re.I | re.S)
    return strip_tags(s)


def tables_text():
    """Текст страницы таблиц: приоритет — полный HTML (порядок
    колонок), маркдаун — запасной вариант."""
    html = jina_full_html(TABLES_URL)
    if len(html) >= 50000:
        return html_text(html)
    return jina(TABLES_URL) or html_text(html)


def flatten_table_md(s):
    """Маркдаун таблицы в плоский текст: без картинок, ссылок, черт."""
    s = IMG_MD.sub(" ", s)
    s = PAT_LINK.sub(lambda m: m.group(1), s)
    s = s.replace("|", " ").replace("*", " ")
    return re.sub(r"\s+", " ", s)


def team_row(clean, name):
    """Строка таблицы: 'место Имя [Казань] И В Н П МЗ - МП О'.
    Firecrawl вставляет между именем и цифрами колонку формы
    (десять П/В/Н через дефисы) и хвост 'Казань' после короткого
    имени — оба шума вычищаются, цифры ищем в окне до 250 символов."""
    tries = [name]
    if " Казань" in name:
        tries.append(name.replace(" Казань", ""))
    last_seen = None
    for cand in tries:
        for m in re.finditer(re.escape(cand), clean):
            last_seen = m.start()
            before = clean[max(0, m.start() - 8): m.start()]
            pm = re.search(r"(\d{1,2})\s*$", before)
            place = int(pm.group(1)) if pm else None
            after = clean[m.end(): m.end() + 250]
            fm = re.search(
                r"(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})"
                r"\s+(\d{1,3})\s*-\s*(\d{1,3})\s+(\d{1,3})", after)
            if fm:
                return {"place": place,
                        "games": int(fm.group(1)),
                        "pts": int(fm.group(7)),
                        "gf": int(fm.group(5)),
                        "ga": int(fm.group(6))}
    if last_seen is not None:
        print("СТРОКА НЕ РАСПОЗНАНА (для отладки), окно вокруг имени:",
              clean[max(0, last_seen - 60): last_seen + 150])
    return None


def parse_standings(tmd, t1, t2):
    if tmd and "не сформированы" in tmd:
        print("Таблица: этапы турнира не сформированы — блок опускаем")
        return {}
    clean = flatten_table_md(tmd)
    res = {}
    for team in (t1, t2):
        row = team_row(clean, team)
        if row:
            res[team] = row
            print("Таблица:", team, "->", row)
        else:
            print("Таблица: строка не найдена для", team)
    return res


def plural(n, one, few, many):
    n = abs(n) % 100
    if 11 <= n <= 19:
        return many
    n %= 10
    if n == 1:
        return one
    if 2 <= n <= 4:
        return few
    return many


def standings_block(standings, t1, t2):
    if not standings:
        return ""
    our_team = t1 if OUR_KEY in t1.upper() else t2
    opp_team = t2 if our_team == t1 else t1
    our, opp = standings.get(our_team), standings.get(opp_team)
    if not our or not opp:
        return ""

    def ln(team, d):
        s = (esc(disp_name(team)) + " — <b>" + str(d["place"])
             + "-е место</b>, " + str(d["pts"]) + " "
             + plural(d["pts"], "очко", "очка", "очков"))
        if d.get("gf") is not None:
            s += (" (" + str(d["games"]) + " "
                  + plural(d["games"], "игра", "игры", "игр")
                  + ", голы " + str(d["gf"]) + ":" + str(d["ga"]) + ")")
        else:
            s += (" (" + str(d["games"]) + " "
                  + plural(d["games"], "игра", "игры", "игр") + ")")
        return s

    return ("📊 <b>Турнирное положение</b>\n\n🔵 " + ln(our_team, our)
            + "\n⚪ " + ln(opp_team, opp))


def standings_with_cache(st, t1, t2):
    """Standings с кэшем (TTL 48 ч), переживает дневной сброс состояния."""
    cache = st.get("standings_cache") or {}
    if (cache.get("data") and cache.get("ts")
            and time.time() - cache["ts"] < STANDINGS_TTL_H * 3600
            and set(cache.get("teams") or []) >= {t1, t2}):
        age_h = (time.time() - cache["ts"]) / 3600
        print("Таблица из кэша (возраст", format(age_h, ".1f"), "ч)")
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


def pin_tokens(text):
    """Все 📍 в тексте: [(позиция, название площадки, до 3 слов)]."""
    out = []
    i = text.find("📍")
    while i >= 0:
        toks = []
        for w in text[i + 1:].split():
            t = w.strip(".,;:!?()[]|/«»\"'")
            if t.isalpha():
                toks.append(t)
            elif toks:
                break
        toks = toks[:3]
        while toks and toks[0].lower() in CITY_WORDS:
            toks.pop(0)
        if toks:
            out.append((i, " ".join(toks)))
        i = text.find("📍", i + 1)
    return out


def find_location(texts, date_positions, quiet=False):
    """Локация: 📍, ближайшая к дате матча; фолбэк — регэксп площадки
    или известное название отдельной строкой (Тасма, Манеж Физра)."""
    best = None
    for text, dpos in zip(texts, date_positions):
        if not text or not dpos:
            continue
        for p, tok in pin_tokens(text):
            dist = min(abs(p - d) for d in dpos)
            if not quiet:
                print("📍 кандидат:", tok, "| дистанция до даты:", dist)
            if best is None or dist < best[0]:
                best = (dist, tok)
    if best and best[0] <= 3000:
        return best[1]
    for text in texts:
        if not text:
            continue
        for line in text.splitlines():
            t = line.strip().strip(VENUE_STRIP)
            if t.lower() in VENUE_ALONE:
                return t
            m = VENUE_CTX.search(line)
            if m:
                return m.group(0).strip()
    return "уточняется"


def extract_match_info(md, html, t1, t2, quiet=False):
    """Дата/время/локация со страницы матча. Шапка без имени наших
    команд не считается (защита от чужих шапок). Даты в шапке могут
    быть виджетами прошлых матчей — непрошедшие даты текущего года
    предпочтительны. Если ВСЕ найденные даты в прошлом — дату
    возвращаем None (матч уходит в перепроверку), выдумывать год
    переносом нельзя: виджет прошлого матча не завтрашний."""
    texts = [md]
    if html:
        texts.append(strip_tags(html))
    cands = []
    date_positions = []
    today = datetime.now(MSK).date()
    for text in texts:
        positions = []
        if text:
            for m in DT_LINE.finditer(text):
                positions.append(m.start())
                win = text[max(0, m.start() - 300): m.end() + 600]
                score = 0
                for name in (t1, t2):
                    if any(p in win for p in name.split()):
                        score += 1
                cd = (datetime.now(MSK).year,
                      MONTHS_RU.index(m.group(2).lower()) + 1,
                      int(m.group(1)))
                ct = (int(m.group(3)), int(m.group(4)))
                cands.append((score, -m.start(), cd, ct))
                if score or not quiet:
                    print("Кандидат даты:", m.group(0), "| очки:", score)
        date_positions.append(positions)
    if not cands:
        if not quiet:
            print("Шапок с нашими командами рядом не найдено")
        return None, None, find_location(texts, date_positions, quiet)
    if _ALLOW_PAST_DATES["flag"]:
        good = cands
    else:
        good = [c for c in cands
                if (c[2][1], c[2][2]) >= (today.month, today.day)]
        if not good:
            print("Все даты шапки в прошлом (кандидаты:",
                  [(c[2], c[3]) for c in cands[:5]],
                  ") — дату не берём, перепроверим позже")
            return None, None, find_location(texts, date_positions,
                                             quiet)
    best = max(good, key=lambda c: (c[0], c[1]))
    if not quiet:
        print("Выбранная шапка:", best[2], best[3])
    return best[2], best[3], find_location(texts, date_positions, quiet)


def page_datetime(md, html, t1, t2):
    """Числовой фолбэк: '22.11.2026' и рядом '18:00'. Прошедшие
    даты текущего года не подставляются — это виджеты старых матчей."""
    texts = [md] + ([strip_tags(html)] if html else [])
    today = datetime.now(MSK).date()
    for text in texts:
        if not text:
            continue
        for m in NUM_DATE.finditer(text):
            win = text[max(0, m.start() - 400): m.end() + 500]
            if not any(p in win for p in t1.split()) \
                    and not any(p in win for p in t2.split()):
                continue
            tm = TIME_ONLY.search(win)
            if not tm:
                continue
            d, mo = int(m.group(1)), int(m.group(2))
            y = int(m.group(3)) if m.group(3) else datetime.now(MSK).year
            cd = (y, mo, d)
            if not _ALLOW_PAST_DATES["flag"]:
                if cd < (today.year, today.month, today.day):
                    continue
                if y == today.year and (mo, d) < (today.month, today.day):
                    continue
            print("Числовой кандидат на странице:",
                  m.group(0), tm.group(0))
            return cd, (int(tm.group(1)), int(tm.group(2)))
    return None, None

# ---- ЧАСТЬ 1 КОНЕЦ ---- (продолжение: parse_teams, хозяин/гость,
# ---- ЧАСТЬ 2 НАЧАЛО ----

# Ссылка заявки: имя + team_id (для парсинга команд и их id)
TEAM_LINK = re.compile(
    r"\[([^\]!]+?)\]\(https://ollf\.ru/tournament/\d+/"
    r"teams/application\?team_id=(\d+)")


def _team_name_ok(nm):
    low = nm.lower()
    return (nm and not nm.startswith("!") and "image" not in low
            and not low.endswith((".png", ".jpg"))
            and len(nm) > 1)


def parse_teams(md):
    """Имена команд со страницы матча (v2.64, семантика изменена):
    ВСЕГДА возвращает (НАША_КОМАНДА, СОПЕРНИК) — независимо от того,
    кто хозяин. Наша команда определяется по OUR_TEAM_ID, соперник —
    по паре в строке со ссылкой на матч либо в окне ±4 строк.
    Порядок хозяин/гость хранится отдельно в OUR_IS_HOME.
    Без team_id-подсказки Firecrawl отдавал чужие команды из боковых
    блоков ('Молодость' вместо соперника)."""
    md = fc_fix_md(md or "")
    pairs = []
    for m in TEAM_LINK.finditer(md):
        nm = _clean_name(m.group(1))
        if _team_name_ok(nm) and (nm, m.group(2)) not in pairs:
            pairs.append((nm, m.group(2)))
    if not pairs:
        return "Хозяева", "Гости"
    ours = [p for p in pairs if p[1] == str(OUR_TEAM_ID)]
    if ours:
        our_name, our_id = ours[0]
        lines = md.splitlines()
        for line in lines:
            if our_name in line and "ollf.ru/match/" in line:
                for nm, tid in pairs:
                    if tid != our_id and nm in line:
                        return our_name, nm
        for i, line in enumerate(lines):
            if "ollf.ru/match/" not in line:
                continue
            for wline in lines[max(0, i - 4): i + 5]:
                for nm, tid in pairs:
                    if tid != our_id and nm in wline:
                        return our_name, nm
        for nm, tid in pairs:
            if tid != our_id:
                return our_name, nm
    if len(pairs) >= 2:
        return pairs[0][0], pairs[1][0]
    return "Хозяева", "Гости"


def parse_team_ids(md):
    """Имя команды -> team_id из ссылок заявки (для live-событий)."""
    md = fc_fix_md(md or "")
    ids = {}
    for m in TEAM_LINK.finditer(md):
        name = _clean_name(m.group(1))
        if _team_name_ok(name) and name not in ids:
            ids[name] = int(m.group(2))
    return ids


def detect_home_away(md, html, our_name):
    """Хозяин ли наша команда: в шапке страницы счёт стоит между
    именами команд, первым идёт хозяин. Если наша команда по счёту
    СПРАВА — мы гости. Работает и по маркдауну, и по HTML. Счёт
    ' - : - ' (без цифр) не матчатся — тогда вернём None (решит
    календарь)."""
    texts = [fc_fix_md(md or "")] + \
        ([html_text(html)] if html else [])
    for text in texts:
        if not text:
            continue
        zone = text[:8000]
        for m in SCORE_ANY.finditer(zone):
            a, b = int(m.group(1)), int(m.group(2))
            if a > 15 or b > 15:
                continue
            lo = max(0, m.start() - 400)
            win = zone[lo: m.end() + 400]
            p_our = find_name_pos(win, our_name)
            if p_our < 0:
                continue
            home = p_our < (m.start() - lo)
            print("Хозяин/гость из шапки:", disp_name(our_name),
                  "->", "хозяева" if home else "гости")
            return home
    return None


def is_junk(name):
    low = name.lower()
    return any(w in low for w in JUNK)


LINEUP_STOP = ("распечатать протокол", "турнирная таблица",
               "о турнире", "календарь")


def parse_lineups(md):
    idx = md.upper().find("СТАРТОВЫЕ СОСТАВЫ")
    if idx < 0:
        return None
    sections = []
    cur = None
    for raw in md[idx: idx + 8000].splitlines():
        line = IMG_MD.sub(" ", raw)
        low = line.lower()
        if any(k in low for k in LINEUP_STOP):
            break
        m = PAT_TEAM.search(line)
        if m:
            cur = _clean_name(m.group(1))
            sections.append((cur, []))
            continue
        pm = PAT_P.search(line)
        if pm and cur is not None:
            num = int(pm.group(1))
            name = (pm.group(2) + " " + pm.group(3)).strip()
            if is_junk(name):
                continue
            mark = pm.group(4) or ""
            pl = sections[-1][1]
            if all(p[0] != num or p[1] != name for p in pl):
                pl.append((num, name, mark))
    return sections or None


def our_lineup(md, proto, our_name=None):
    """Состав нашей команды (v2.64): Firecrawl разрывает записи
    игроков на 4-5 строк ('- 16' / '[![Фото](img)' / 'Орлов Сергей' /
    'ВР](url)') — перед разбором ссылки склеиваются двумя проходами:
    сначала разорванные '[Имя
[](url)', затем строки внутри
    незакрытой ссылки."""
    for label, text in (("protocol", proto), ("main", md)):
        if not text:
            continue
        text2 = fc_fix_md(text)
        secs = parse_lineups(
            _merge_entry_lines(_merge_broken_links(text2)))
        if not secs:
            secs = parse_lineups(text2)
        if not secs:
            continue
        print("Составы из", label, ":", [s[0] for s in secs][:8], "...")
        _ou = (our_name or "").upper().strip()
        cand = [pl for t, pl in secs
                if OUR_KEY.upper() in t.upper()
                or (_ou and (t.upper().strip() in _ou
                             or _ou in t.upper().strip()))]
        if cand:
            best = max(cand, key=len)
            if len(best) >= 5:
                return best
    if proto and not _DEBUG_DUMPED["lineups"]:
        _DEBUG_DUMPED["lineups"] = True
        print("---- СЫРЫЕ СТРОКИ СОСТАВОВ ----")
        idx = proto.upper().find("СТАРТОВЫЕ СОСТАВЫ")
        shown = 0
        for line in proto[idx: idx + 4000].splitlines():
            s = line.strip()
            if s:
                print("|", s[:160])
                shown += 1
            if shown >= 40:
                break
    return None


def send_lineup(players):
    lines = []
    for num, name, mark in players:
        s = "№" + str(num) + " <b>" + esc(name) + "</b>"
        if "ВР" in mark.upper():
            s += " 🧤"
        if re.search(r"\(\s*К\s*\)", mark, re.I):
            s += " (К)"
        lines.append(s)
    send("📋 <b>НАШ СОСТАВ НА СЕГОДНЯШНЮЮ ИГРУ</b>\n\n"
         + "\n".join(lines) + "\n\nВ бой, ITPROVIDER! 💪")


def _events_zone(md):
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
            LB + r"(" + NAME + r"\s+" + NAME + r")" + RB + LP
            + r"\s*https://ollf\.ru/player/", clean)]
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
            pass  # отладочный принт выключен (v2.68)
        out.append({"et": et, "minute": minute, "tstr": tstr,
                    "players": players, "score": score[:],
                    "scoring": scoring})
    return out


# Строка минуты Firecrawl-вкладки событий: '20'', '- 22'', '2' 05''
FC_MIN = re.compile(r"^(?:-\s*)?(\d{1,3})'(?:\s*(\d{1,2})\s*['\"]{1,2})?"
                    r"\s*$")


def _fc_event(minute, players, score, prev_score):
    """Событие из вертикального формата вкладки событий."""
    scoring = None
    if score:
        nh, na = score
        if nh > prev_score[0]:
            scoring = "home"
        elif na > prev_score[1]:
            scoring = "away"
        et = "goal" if scoring else "unknown"
    else:
        et = "yellow" if len(players) == 1 else "unknown"
    return {"et": et, "minute": minute, "tstr": str(minute) + "'",
            "players": list(players),
            "score": list(score) if score else None,
            "scoring": scoring}


def md_events_fc(md):
    """v2.64: парсер событий Firecrawl-формата (?active=events):
    минута отдельной строкой ('22'' или '- 24''), ниже имена игроков
    ссылками и счёт. Событие эмитится при появлении счёта после имён
    либо при новом имени, если счёт уже известен. Тайм-маркеры
    ('первый тайм', 'голы в первом тайме') и строки без имён
    пропускаются."""
    if not md:
        return []
    zone = _events_zone(md)
    zone = _merge_broken_links(fc_fix_md(zone))
    out = []
    cur_min = None
    players = []
    score = None
    prev_score = [0, 0]

    def emit(minute, plist, sc):
        nonlocal prev_score
        if not plist:
            return
        out.append(_fc_event(minute, plist, sc, prev_score))
        if sc:
            prev_score = list(sc)

    for raw in zone.splitlines():
        s = IMG_MD.sub(" ", raw).strip()
        if not s:
            continue
        low = s.lower()
        if "тайм" in low or low in ("голы в первом тайме",
                                    "голы во втором тайме"):
            continue
        m = FC_MIN.match(s)
        if m:
            sec = int(m.group(2)) if m.group(2) else 0
            minute = int(m.group(1)) + (1 if sec > 0 else 0)
            if minute > 60:
                cur_min = None
                continue
            if cur_min is not None and minute != cur_min and players \
                    and score:
                emit(cur_min, players, score)
                players = []
                score = None
            cur_min = minute
            continue
        if cur_min is None:
            continue
        names = [mm.group(1).strip() for mm in re.finditer(
            LB + r"(" + NAME + r"\s+" + NAME + r")" + RB + LP
            + r"\s*https://ollf\.ru/player/", s)]
        if not names:
            names = [c.strip() for c in find_brackets(s)
                     if NAME_RE.fullmatch(c.strip())]
        if names:
            for n in names:
                if n not in players:
                    players.append(n)
            if score:
                emit(cur_min, players, score)
                players = []
                score = None
            continue
        sm = re.search(r"\b(\d{1,2})\s*:\s*(\d{1,2})\b", s)
        sc = None
        if sm and not names:
            sc = [int(sm.group(1)), int(sm.group(2))]
            if sc[0] > 15 or sc[1] > 15:
                sc = None
        if sc:
            if players:
                emit(cur_min, players, sc)
                players = []
                score = None
            else:
                score = sc
    if players and score:
        emit(cur_min, players, score)
    return out


def merge_events(md, proto, ev_md=None):
    """События (v2.64): строчный формат Jina, вертикальный формат
    Firecrawl (вкладка событий и протокол), склейка разорванных
    ссылок перед разбором протокола."""
    evs = []
    seen = set()
    sources = [md_events(md)]
    if ev_md:
        sources.append(md_events_fc(ev_md))
    if proto:
        p_evs = md_events(fc_fix_md(proto))
        if not p_evs:
            p_evs = md_events_fc(_merge_broken_links(fc_fix_md(proto)))
        sources.append(p_evs)
    for src in sources:
        for e in src:
            if e["et"] in ("unknown", "subst"):
                continue
            key = (e["minute"], e["et"], tuple(e["players"]),
                   tuple(e.get("score") or []))
            if key in seen:
                continue
            seen.add(key)
            evs.append(e)
    evs.sort(key=lambda e: e["minute"])
    if not evs and not _DEBUG_DUMPED["events"]:
        _DEBUG_DUMPED["events"] = True
        src = ev_md or proto or md or ""
        print("---- СЫРЫЕ СТРОКИ СОБЫТИЙ (первый источник, 60 строк) "
              "----")
        idx = src.find("События")
        zone = src[max(0, idx - 200): idx + 3000] \
            if idx >= 0 else src[:3000]
        shown = 0
        for line in zone.splitlines():
            s = line.strip()
            if s:
                print("|", s[:200])
                shown += 1
            if shown >= 60:
                break
    return evs


def live_events(html):
    """Живая лента из HTML (вкладка 'Онлайн'). Лента идёт новыми
    сверху — переворачиваем. Замены пропускаем."""
    if not html or "match-broadcast__event" not in html:
        return []
    out = []
    for chunk in LIVE_BLOCK.findall(html):
        mm = LIVE_MIN.search(chunk)
        im = LIVE_ICON.search(chunk)
        if not mm or not im:
            continue
        ico = im.group(1).lower()
        if "autogoal" in ico:
            et = "autogoal"
        elif "goal" in ico:
            et = "goal"
        elif "yellow" in ico or "yc" in ico:
            et = "yellow"
        elif "red" in ico or "rc" in ico or "redcard" in ico:
            et = "red"
        elif ("subst" in ico or "replace" in ico or "change" in ico):
            et = "subst"
        else:
            print("Лайв: НЕИЗВЕСТНАЯ иконка '" + ico + "' (для отладки):",
                  chunk[:250])
            continue
        if et == "subst":
            continue
        players = []
        pm = LIVE_PRIMARY.search(chunk)
        if pm:
            players.append(pm.group(1).strip())
        am = LIVE_MUTED.search(chunk)
        if am:
            players.append(am.group(1).strip())
        sec = int(mm.group(2)) if mm.group(2) else 0
        minute = int(mm.group(1)) + (1 if sec > 0 else 0)
        tm = LIVE_TEAM.search(chunk)
        out.append({"et": et, "minute": minute, "players": players,
                    "team_id": int(tm.group(1)) if tm else None,
                    "score": None})
    out.reverse()
    # v2.69: страховочная дедупликация (минута, тип, первый игрок)
    _seen = set()
    _ded = []
    for e in out:
        k = (e["minute"], e["et"],
             e["players"][0] if e["players"] else "")
        if k in _seen:
            continue
        _seen.add(k)
        _ded.append(e)
    return _ded


def name_variants(name):
    """Варианты имени: полное, без 'г.Казань', без хвоста 'Казань',
    первые два слова."""
    vs = [name]
    n = re.sub(r"\s*г\.\s*\S+\s*$", "", name).strip()
    if n and n not in vs:
        vs.append(n)
    n2 = disp_name(n)
    if n2 and n2 not in vs:
        vs.append(n2)
    w = n2.split()
    if len(w) >= 2:
        short = " ".join(w[:2])
        if short not in vs:
            vs.append(short)
    return vs


def find_name_pos(text, name):
    for v in name_variants(name):
        i = text.find(v)
        if i >= 0:
            return i
    return -1


def html_score(html, t1=None, t2=None):
    if not html:
        return None
    text = html_text(html)
    if not text:
        return None
    zone = text[:8000]
    for m in SCORE_ANY.finditer(zone):
        x, y = int(m.group(1)), int(m.group(2))
        if x > 15 or y > 15:
            continue
        if not (t1 and t2):
            print("Счёт из HTML-шапки:", x, ":", y)
            return [x, y]
        lo = max(0, m.start() - 250)
        win = zone[lo: m.end() + 250]
        p1 = find_name_pos(win, t1)
        p2 = find_name_pos(win, t2)
        if p1 < 0 or p2 < 0:
            continue
        s_pos = m.start() - lo
        if not ((p1 < s_pos < p2) or (p2 < s_pos < p1)):
            continue
        print("Счёт из HTML-шапки:", x, ":", y)
        return [x, y]
    return None


def classify_card(html, tstr, player):
    if not html:
        return "yellow", ""
    frags = []
    for m in re.finditer(re.escape(tstr), html):
        frag = html[max(0, m.start() - 600): m.end() + 600]
        if player and player.split()[0] not in frag:
            continue
        frags.append(frag)
    if not frags:
        for m in re.finditer(re.escape(tstr), html):
            frags.append(html[max(0, m.start() - 600): m.end() + 600])
    for frag in frags:
        low = frag.lower()
        if any(w in low for w in CARD_RED):
            return "red", frag
        if any(w in low for w in CARD_YELLOW):
            return "yellow", frag
    frag = frags[0] if frags else ""
    if frag:
        print("ОКНО КАРТОЧКИ (для отладки):",
              frag[:400].replace("\n", " "))
    return "yellow", frag


def final_score_from_page(md, t1=None, t2=None):
    """Фолбэк итогового счёта из шапки страницы. Счёт считается
    [хозяин, гость]; t1 — ВСЕГДА наша команда (v2.64). Нормализация
    'наши первыми' — забота вызывающего (OUR_IS_HOME). >15 отсекаем
    (защита от времени '20:00')."""
    if not md:
        return None
    idx = md.find("События матча")
    zone = md[:idx] if idx > 0 else md
    for m in SCORE_ANY.finditer(zone):
        a, b = int(m.group(1)), int(m.group(2))
        if a > 15 or b > 15:
            continue
        if t1 and t2:
            lo = max(0, m.start() - 250)
            win = zone[lo: m.end() + 200]
            p1 = find_name_pos(win, t1)
            p2 = find_name_pos(win, t2)
            if p1 < 0 or p2 < 0:
                continue
            s_pos = m.start() - lo
            if not ((p1 < s_pos < p2) or (p2 < s_pos < p1)):
                continue
        print("Счёт из шапки страницы:", a, "-", b)
        return [a, b]
    if t1 and t2 and not _DEBUG_DUMPED["score"]:
        _DEBUG_DUMPED["score"] = True
        print("---- СЫРАЯ ЗОНА СЧЁТА (первые 1500 симв.) ----")
        print(zone[:1500])
    return None


def render_post(ev):
    """Фолбэк-посты, если postgen недоступен."""
    m = ev["minute"]
    ml = "⏱ " + str(m) + "' минута"
    p_b = "<b>" + esc(ev["player"]) + "</b>" \
        if ev.get("player") and ev["player"] != "?" else "игрок"
    if ev["et"] == "goal":
        sc = score_big(ev["score"])
        if ev["ours"]:
            act = (p_b + " забивает — с паса <b>" + esc(ev["assist"])
                   + "</b>.") if ev.get("assist") else p_b + " забивает."
            head, closer = "🔥 <b>ГО-О-О-Л!</b>", \
                "Кто верил — тот не зря верил! 🔥"
        else:
            act = "Соперник делает счёт."
            head, closer = "🥅 <b>ГОЛ В НАШИ ВОРОТА</b>", \
                "Отстаём — значит, пора прибавить! 💪"
        return head + "\n\n" + ml + "\n\n" + act + "\n\n" + sc \
            + "\n\n" + closer
    if ev["et"] == "yellow":
        if ev["ours"]:
            head = "🟡 <b>ПРЕДУПРЕЖДЕНИЕ У НАС</b>"
            act = p_b + " получает жёлтую карточку."
            closer = "Держим голову холодной — впереди ещё игра! ⏳"
        else:
            head = "🟡 <b>ЖЁЛТАЯ У СОПЕРНИКА</b>"
            act = "Соперник получает предупреждение."
            closer = "Сопернику горячо — используем! 💪"
        return head + "\n\n" + ml + "\n\n" + act + "\n\n" + closer
    if ev["et"] == "red":
        if ev["ours"]:
            head = "🚨 <b>КРАСНАЯ КАРТОЧКА У НАС</b>"
            act = p_b + " покидает поле."
            closer = "Играем в меньшинстве — держим строй! 🛡️"
        else:
            head = "🚨 <b>УДАЛЕНИЕ У СОПЕРНИКА</b>"
            act = "Игрок соперника покидает поле."
            closer = "Остались в большинстве — давим! 🔥"
        return head + "\n\n" + ml + "\n\n" + act + "\n\n" + closer
    if ev["et"] == "autogoal":
        sc = score_big(ev["score"])
        if ev["ours"]:
            head = "⚽ <b>АВТОГОЛ — В НАШУ ПОЛЬЗУ!</b>"
            act = "Соперник срезает мяч в свои ворота."
            closer = "Гол есть гол — записываем!"
        else:
            head = "🥅 <b>АВТОГОЛ В НАШИ ВОРОТА</b>"
            act = "Мяч после рикошета оказывается в нашей сетке."
            closer = "Бывает. Никого не виним — идём дальше!"
        return head + "\n\n" + ml + "\n\n" + act + "\n\n" + sc \
            + "\n\n" + closer
    return None


def build_events(md, html, proto, ev_md, lineup, t1=None, t2=None, bc_html=""):
    """Сборка событий (v2.64): t1 — ВСЕГДА наша команда, t2 — соперник.
    Счёт страницы [хозяин, гость] нормализуется к [наши, соперник]
    через OUR_IS_HOME."""
    our_names = set(n for _, n, _ in lineup) if lineup else set()
    if not our_names:
        print("ВНИМАНИЕ: состав пуст — «наши/соперник» по team_id бейджа")
    team_ids = parse_team_ids(md)
    our_tid = None
    for name, tid in team_ids.items():
        if OUR_KEY in name.upper():
            our_tid = tid
    if our_tid is None:
        our_tid = team_ids.get(t1) if t1 else None
    if our_tid is None:
        our_tid = OUR_TEAM_ID
        print("team_id нашей команды не найден на странице — "
              "фолбэк:", our_tid)
    else:
        print("team_id нашей команды:", our_tid)
    id_our = our_tid
    id_opp = team_ids.get(t2) if t2 else None
    page_score = html_score(html, t1, t2) if (html and t1 and t2) else None
    # Счёт страницы в порядке [наши, соперник]
    norm_score = None
    if page_score:
        norm_score = list(page_score) if OUR_IS_HOME \
            else [page_score[1], page_score[0]]
    live_src = bc_html if (bc_html
                           and "match-broadcast__event" in bc_html) \
        else html
    live_evs = live_events(live_src)
    if live_evs:
        print("Лайв-события из HTML:", len(live_evs),
              "| источник:", "broadcast" if live_src is bc_html
              else "базовая страница")
    proto_evs = merge_events(md, proto, ev_md)
    if live_evs:
        def _dup_live(e):
            for l in live_evs:
                if l["minute"] != e["minute"] or not l["players"]                         or not e["players"]:
                    continue
                if l["players"][0] != e["players"][0]:
                    continue
                if e["et"] == "card" or l["et"] == e["et"]:
                    return True
            return False
        proto_evs = [e for e in proto_evs if not _dup_live(e)]
    raw_evs = live_evs + proto_evs
    events = []
    seen = set()
    score = [0, 0]
    for e in sorted(raw_evs, key=lambda e: e["minute"]):
        player = e["players"][0] if e["players"] else "?"
        ev = {"et": e["et"], "minute": e["minute"], "player": player,
              "assist": e["players"][1] if len(e["players"]) > 1
              else None}
        if e["et"] == "card":
            ctype, frag = classify_card(html, e.get("tstr", ""),
                                        ev["player"])
            ev["et"] = ctype
            print("КАРТОЧКА:", ev["player"], "->", ctype)
        if "team_id" in e and e.get("team_id") is not None:
            ev["ours"] = (e["team_id"] == our_tid)
        elif e.get("scoring"):
            ev["ours"] = OUR_IS_HOME == (e["scoring"] == "home")
        else:
            ev["ours"] = any(p in our_names for p in e["players"])
        cand = score[:]
        if ev["et"] in ("goal", "autogoal"):
            tid = e.get("team_id")
            if tid is not None and (id_our is not None
                                    or id_opp is not None):
                if tid == id_our:
                    cand[0] += 1
                elif tid == id_opp:
                    cand[1] += 1
            elif ev["ours"]:
                cand[0] += 1
            else:
                cand[1] += 1
        key = (e["minute"], ev["et"], player, tuple(cand))
        if key in seen:
            continue
        seen.add(key)
        score[:] = cand
        if e.get("score") and e["score"] != [0, 0]:
            raw = list(e["score"])
            # вертикальный счёт страницы [хозяин, гость] — нормализуем
            ev["score"] = raw if OUR_IS_HOME else [raw[1], raw[0]]
        else:
            ev["score"] = norm_score[:] if norm_score else cand[:]
        events.append(ev)
    events.sort(key=lambda e: e["minute"])
    return events


def post_events(events, st, match_url, do_send=True):
    """Публикация событий через postgen, при сбое — render_post."""
    counts = {}
    prev_our, prev_opp = 0, 0
    prev_goal, prev_goal_min, we_led = None, None, False
    for ev in events:
        if ev["et"] == "goal" and ev["ours"]:
            c = counts.setdefault(ev["player"],
                                  {"goals": 0, "assists": 0, "yellow": 0})
            c["goals"] += 1
            if ev.get("assist"):
                counts.setdefault(ev["assist"],
                                  {"goals": 0, "assists": 0,
                                   "yellow": 0})["assists"] += 1
        if ev["et"] == "yellow":
            counts.setdefault(ev["player"],
                              {"goals": 0, "assists": 0,
                               "yellow": 0})["yellow"] += 1
        eid = (str(ev["minute"]) + "-" + ev["et"] + "-" + ev["player"]
               + "-" + str(tuple(ev["score"])))
        if eid not in st["seen"]:
            post = None
            try:
                if pg is None:
                    raise RuntimeError("postgen недоступен")
                if ev["et"] == "goal":
                    cur = ev["score"]
                    our, opp = cur[0], cur[1]
                    post = pg.build_goal_post(
                        st, scored=ev["ours"], scorer=ev["player"],
                        assister=ev.get("assist"), minute=ev["minute"],
                        our=our, opp=opp,
                        prev_our=prev_our, prev_opp=prev_opp,
                        prev_goal=prev_goal, we_led_before=we_led,
                        minutes_since=(ev["minute"] - prev_goal_min)
                        if prev_goal_min is not None else None,
                        scorer_match_goals=counts.get(ev["player"], {})
                        .get("goals", 0),
                        assister_match_assists=(
                            counts.get(ev["assist"], {})
                            .get("assists", 0) if ev.get("assist") else 0),
                        match_url=match_url)
                elif ev["et"] == "autogoal":
                    cur = ev["score"]
                    our, opp = cur[0], cur[1]
                    post = pg.build_autogoal_post(st, ev["ours"],
                                                  ev["minute"], our, opp)
                elif ev["et"] in ("yellow", "red"):
                    post = pg.build_card_post(
                        st, ev["et"], ev["ours"], ev["player"],
                        ev["minute"],
                        yellow_before=counts.get(ev["player"], {})
                        .get("yellow", 0))
            except Exception:
                print("Постген не сработал — fallback в старый формат:")
                print(traceback.format_exc())
                post = render_post(ev)
            if post:
                if do_send:
                    time.sleep(2)
                    send(post)
                else:
                    print("---- ПОСТ ----")
                    print(post.replace("<b>", "").replace("</b>", ""))
                st["seen"].append(eid)
        if ev["et"] in ("goal", "autogoal"):
            cur = ev["score"]
            o, p = cur[0], cur[1]
            if o > p:
                we_led = True
            prev_our, prev_opp = o, p
            prev_goal = "scored" if ev["ours"] else "conceded"
            prev_goal_min = ev["minute"]


def sync_stats_safe(st, force=False, match_url=""):
    if pg is None:
        return
    try:
        pg.sync_season_stats(st, fetch=jina, force=force,
                             match_url=match_url)
    except Exception:
        print("Синк статистики не удался (продолжаем):")
        print(traceback.format_exc())


def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(s):
    with open(STATE_FILE, "w") as f:
        json.dump(s, f)


def line_date(s, today):
    dm = re.search(r"\b(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?\b", s)
    if dm:
        return (int(dm.group(3)) if dm.group(3) else today.year,
                int(dm.group(2)), int(dm.group(1)))
    dm = re.search(r"\b(\d{1,2})\s+(" + "|".join(MONTHS_RU) + r")\b",
                   s, re.I)
    if dm:
        return (today.year, MONTHS_RU.index(dm.group(2).lower()) + 1,
                int(dm.group(1)))
    return None

# ---- ЧАСТЬ 2 КОНЕЦ ---- (продолжение: календарь find_our_match,
# ---- ЧАСТЬ 3 НАЧАЛО ----


def find_our_match(cal_md, today, prefer_url=None):
    """Наш матч в календаре (оба формата — Firecrawl и worker): дата
    до 200 строк вверх и до 30 вниз. Время и площадка ищутся ОТ
    строки матча наружу по близости — в формате worker строка
    '13:50 Тасма' стоит прямо над матчем, а дальние строки
    принадлежат другим матчам. Площадка: короткая строка без цифр
    и скобок либо хвост строки времени ('* 13:50 Тасма').
    prefer_url — приоритетный матч (реплей).
    Возвращает (url, date, time, venue, our_is_home)."""
    cands = []
    lines = cal_md.splitlines()
    for i, raw in enumerate(lines):
        s = raw.strip()
        if OUR_KEY not in s or "ollf.ru/match/" not in s:
            continue
        m = re.search(r"match/(\d+)", s)
        if not m:
            continue
        lo, hi = max(0, i - 20), min(len(lines), i + 5)
        # Строки окна в порядке удалённости от матча (ближние раньше)
        nb = []
        for dist in range(0, max(i - lo, hi - i - 1) + 1):
            for j in ([i] if dist == 0 else [i - dist, i + dist]):
                if lo <= j < hi and lines[j].strip():
                    nb.append((j, lines[j].strip()))
        tm = None
        tm_line = None
        for j, x in nb:
            mt = re.search(r"\b(\d{1,2}):(\d{2})\b", x)
            if mt:
                tm = (int(mt.group(1)), int(mt.group(2)))
                tm_line = x
                break
        date = None
        date_src = None
        for j in range(i, max(-1, i - 200), -1):
            date = line_date(lines[j].strip(), today)
            if date:
                date_src = lines[j].strip()[:100]
                break
        if date is None:
            for j in range(i + 1, min(len(lines), i + 30)):
                date = line_date(lines[j].strip(), today)
                if date:
                    date_src = lines[j].strip()[:100] + " (ниже)"
                    break
        # Площадка: 1) хвост строки времени ('* 13:50 Тасма [Команда]')
        # 2) короткая строка без цифр/скобок; отбрасываем
        # строки-тексты разорванных ссылок (след. строка с '](')
        s_words = set(re.findall(r"[а-яёa-z0-9.]{3,}", s.lower()))
        venue = None
        if tm_line:
            mv = re.match(r"^\*?\s*\d{1,2}:\d{2}\s+(.+)$", tm_line)
            if mv:
                tail = mv.group(1).split("[")[0].strip(VENUE_STRIP)
                if tail and not re.search(r"\d", tail):
                    cand_v = " ".join(tail.split()[:3])
                    if cand_v.lower() not in CITY_WORDS \
                            and cand_v.lower() not in WEEKDAYS_RU \
                            and cand_v.lower() not in MONTHS_RU:
                        venue = cand_v
        if venue is None:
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
                if low in CITY_WORDS or low in WEEKDAYS_RU \
                        or low in MONTHS_RU:
                    continue
                if low.strip() in VENUE_ALONE:
                    venue = x
                    break
                nxt = nb[k + 1][1] if k + 1 < len(nb) else ""
                if "](" in nxt:
                    continue
                toks = re.findall(r"[а-яёa-z0-9.]{3,}", low)
                if any(t in s_words for t in toks):
                    continue
                if any(w in ("лого", "команды") for w in low.split()):
                    continue
                venue = x
                break
        # Хозяин/гость: наша ссылка ДО якоря матча — мы дома
        anchor = s.find("match/" + m.group(1))
        pos_our = s.upper().find(OUR_KEY)
        is_home = (pos_our < anchor) if (pos_our >= 0 and anchor >= 0) \
            else None
        ctx = " | ".join(x for _, x in nb)
        print("Кандидат календаря:", s[:80], "| дата:", date,
              "| время:", tm if tm else None,
              "| площадка:", venue,
              "| наши дома:", is_home,
              "| будущий:", "- : -" in ctx)
        if date_src:
            print("  дата из строки:", date_src)
        cands.append({"url": "https://ollf.ru/match/" + m.group(1),
                      "line": s, "date": date,
                      "time": tm, "venue": venue, "is_home": is_home,
                      "upcoming": "- : -" in ctx})
    if not cands:
        return "", None, None, None, None
    pick = None
    if prefer_url:
        for c in cands:
            if c["url"] == prefer_url:
                pick = c
                print("Приоритетный матч найден в календаре:",
                      prefer_url)
                break
    if pick is None:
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
                    return "", None, None, None, None
                pick = upcoming_nodate[0]
            else:
                pick = future[0]
    print("Строка календаря:", pick["line"][:300])
    print("Дата из календаря:", pick["date"], "| время:",
          pick["time"], "| площадка:", pick["venue"])
    return (pick["url"], pick["date"], pick["time"], pick["venue"],
            pick["is_home"])


def announcement(opponent, mdate, time_str, loc, standings_text=""):
    ds = "уточняется"
    if mdate:
        y, mo, d = mdate
        ds = str(d) + " " + MONTHS_RU[mo - 1] + ", "
        ds += WEEKDAYS_RU[datetime(y, mo, d).weekday()]
    body = ("🔥⚽️ <b>FC ITPROVIDER — ДЕНЬ МАТЧА!</b> 🔥⚽️\n\n"
            "🆚 Соперник: «" + esc(disp_name(opponent)) + "»\n"
            "🗓 Дата: " + ds + "\n"
            "⏱ Старт: " + time_str + " (МСК)\n"
            "🗺 Локация: " + esc(disp_name(loc)))
    if standings_text:
        body += "\n\n" + standings_text
    if STREAM_URL:
        body += "\n\n" + stream_link()
    return body + "\n\nСледите за обновлениями в нашей группе!"


def hour_reminder(time_str, loc):
    if loc and loc != "уточняется":
        loc_line = "📍 <b>" + esc(disp_name(loc)).upper() + "</b>"
    else:
        loc_line = ("📍 <b>Локация уточняется</b> — гляньте в календаре "
                    "турнира: " + esc(CALENDAR_URL))
    return ("⏰ <b>ИГРА УЖЕ СКОРО!</b>\n\n"
            "⏱ Начало в <b>" + time_str + "</b> (МСК)\n\n" + loc_line)


def final_post_text(sc_ours_opp, our_team, opp_team):
    """«МАТЧ ЗАВЕРШЁН» (v2.64): счёт приходит УЖЕ нормализованным
    [наши, соперник] — здесь только оформление."""
    our, opp = sc_ours_opp[0], sc_ours_opp[1]
    our_t, opp_t = disp_name(our_team), disp_name(opp_team)
    if our > opp:
        emj = "🎉"
        verdict = ("<b>" + esc(our_t) + " побеждает «" + esc(opp_t)
                   + "» со счётом " + str(our) + ":" + str(opp) + "!</b>")
        closer = "Спасибо за игру, команда! 💙"
    elif our < opp:
        emj = "😔"
        verdict = ("«" + esc(opp_t) + "» оказывается сильнее — "
                   + str(opp) + ":" + str(our) + ".")
        closer = "Разбираем ошибки и готовимся к следующей игре! 💪"
    else:
        emj = "🤝"
        verdict = ("Ничья! " + esc(our_t) + " — «" + esc(opp_t)
                   + "» " + str(our) + ":" + str(opp))
        closer = "Борьбу продолжаем — вперёд, ITPROVIDER! 💙"
    return ("🏁 <b>МАТЧ ЗАВЕРШЁН!</b>\n\n"
            + esc(our_t) + " — " + esc(opp_t) + "\n\n"
            + score_big((our, opp)) + "\n\n"
            + emj + " " + verdict + "\n\n" + closer)


def started_post_text(t1, t2):
    """Пост «МАТЧ НАЧАЛСЯ»: t1 — наша команда, t2 — соперник; порядок
    на табло хозяин — гость."""
    h, a = (t1, t2) if OUR_IS_HOME else (t2, t1)
    return ("🏟️ <b>МАТЧ НАЧАЛСЯ!</b>\n\n🆚 <b>" + esc(disp_name(h))
            + " — " + esc(disp_name(a))
            + "</b>\n\nДержим кулаки за команду! 👊")


def load_page_bundle(match_url):
    """Загрузка страницы матча для тестовых режимов: md, HTML, шапка,
    таблица, протокол, вкладка событий, состав."""
    global OUR_IS_HOME
    init_path_pref()
    md = jina(match_url, must_contain="teams/application")
    if not md:
        print("Страница матча не скачалась")
        return None
    html = jina_full_html(match_url)
    t1, t2 = parse_teams(md)
    print("Команды:", disp_name(t1), "vs", disp_name(t2))
    # t1 — всегда наша команда; хозяин/гость отдельно
    OUR_IS_HOME = OUR_KEY in t1.upper()
    ha = detect_home_away(md, html, t1)
    if ha is not None:
        OUR_IS_HOME = ha
    print("Мы хозяева:", OUR_IS_HOME)
    mdate = mtime = None
    loc = "уточняется"
    try:
        mdate, mtime, loc = extract_match_info(md, html, t1, t2)
        print("Шапка матча: дата", mdate, "| время", mtime,
              "| локация", loc)
    except Exception:
        print("Ошибка разбора шапки (продолжаем):")
        print(traceback.format_exc())
    if mtime is None:
        try:
            n_date, n_time = page_datetime(md, html, t1, t2)
            if n_time:
                mtime = n_time
                mdate = mdate or n_date
                print("Время из числового фолбэка:", n_time)
        except Exception:
            print("Ошибка числового фолбэка (продолжаем):")
            print(traceback.format_exc())
    if loc == "уточняется":
        try:
            cal = jina(CALENDAR_URL, must_contain=OUR_KEY)
            if cal:
                _, _, _, cal_venue, _ = find_our_match(
                    cal, datetime.now(MSK).date(), prefer_url=match_url)
                if cal_venue:
                    loc = cal_venue
                    print("Локация из календаря:", loc)
        except Exception:
            print("Ошибка локации из календаря (продолжаем):")
            print(traceback.format_exc())
    time_str = "уточняется"
    if mtime:
        time_str = format(mtime[0], "02d") + ":" + format(mtime[1], "02d")
    standings = standings_with_cache(load_state(), t1, t2)
    proto = jina(match_url + "?active=protocol")
    ev_md = jina(match_url + "?active=events")
    bc_html = jina_full_html(match_url + "?active=broadcast")
    # t1 — всегда наша команда (v2.64)
    lineup = our_lineup(md, proto, t1)
    if lineup:
        print("СОСТАВ — найдено", len(lineup), "игроков")
    else:
        print("СОСТАВ — не найден")
    return {"md": md, "html": html, "t1": t1, "t2": t2,
            "mdate": mdate, "mtime": mtime, "time_str": time_str,
            "loc": loc, "standings": standings, "proto": proto,
            "ev_md": ev_md, "lineup": lineup,
            "bc_html": bc_html}


def replay_full():
    """Реплей полного матч-дня на сыгранном матче: все посты боевого
    режима в боевом порядке, только в лог. Шапки с прошлыми датами
    разрешены (_ALLOW_PAST_DATES)."""
    _ALLOW_PAST_DATES["flag"] = True
    b = load_page_bundle(MATCH_URL)
    if not b:
        return
    t1, t2 = b["t1"], b["t2"]
    # t1 — всегда наша команда, t2 — соперник (v2.64)
    opp = t2
    standings_text = ""
    if b["standings"]:
        standings_text = standings_block(b["standings"], t1, t2)
    post = announcement(opp, b["mdate"], b["time_str"], b["loc"],
                        standings_text)
    photo = announce_photo()
    print("---- АНОНС" + (" (с фото: " + photo + ")" if photo else "")
          + " ----")
    send_with_photo(post, photo)
    time.sleep(3)
    print("---- НАПОМИНАНИЕ ЗА ЧАС ----")
    send(hour_reminder(b["time_str"], b["loc"]))
    time.sleep(3)
    if b["lineup"]:
        print("---- СОСТАВ ----")
        send_lineup(b["lineup"])
    else:
        print("СОСТАВ не распознан — пост состава пропущен")
    time.sleep(3)
    print("---- МАТЧ НАЧАЛСЯ ----")
    send(started_post_text(t1, t2))
    time.sleep(2)
    events = build_events(b["md"], b["html"], b["proto"], b["ev_md"],
                          b["lineup"], t1, t2, b.get("bc_html", ""))
    for e in events:
        info = e["player"]
        if e.get("assist"):
            info += " (пас: " + e["assist"] + ")"
        print("СОБЫТИЕ:", e["et"], str(e["minute"]) + "'",
              info, e["score"], "| наши:", e["ours"],
              "| tid:", e.get("team_id", "-"))
    if pg is None:
        print("postgen.py не найден — события пойдут фолбэк-форматом")
    st = {"seen": [], "last_tpl": None, "last_closer": None,
          "season_stats": {}, "stats_synced_match_urls": []}
    sync_stats_safe(st, match_url=MATCH_URL)
    post_events(events, st, MATCH_URL, do_send=True)
    # Счёт событий уже нормализован [наши, соперник]
    sc = events[-1]["score"] if events else None
    if not sc or sc == [0, 0]:
        fs = final_score_from_page(b["md"], t1, t2) \
            or html_score(b["html"], t1, t2)
        if fs:
            # счёт страницы [хозяин, гость] -> [наши, соперник]
            sc = list(fs) if OUR_IS_HOME else [fs[1], fs[0]]
    if not sc:
        print("Итоговый счёт не определён — итоговый пост пропущен")
        return
    time.sleep(3)
    print("---- МАТЧ ЗАВЕРШЁН ----")
    send(final_post_text(sc, t1, t2))
    sync_stats_safe(st, force=True, match_url=MATCH_URL)
    print("Трат ключа Jina за реплей:", _KEY_SPENDS["n"])
    print("Трат Firecrawl за реплей:", _FC_SPENDS["n"])


def clear_match_cache(st0):
    """Убрать матч из состояния (сыгран или без даты)."""
    for k in ("match_url", "match_url_date", "match_mdate",
              "match_time", "match_venue", "match_is_home",
              "no_match_date", "no_match_ts", "match_pending_ts"):
        st0.pop(k, None)


def main():
    print("ВЕРСИЯ КОДА:", VERSION)
    print("Режим:", {"prod": "БОЕВОЙ",
                     "test_log": "БОЕВОЙ, посты только в лог",
                     "test_live": "РЕПЛЕЙ, посты только в лог"
                     }[MODE])
    print("Telegram API через:", TG_API.rstrip("/")
          if TG_API.rstrip("/") != "https://api.telegram.org"
          else "напрямую (TG_API_URL не задан!)")
    print("Ключ Jina:", "задан (страховой режим активен)"
          if JINA_KEY else "не задан — только анонимный Jina")
    print("Ключ Firecrawl:",
          "задан (резервная платная ступень, бюджет "
          + str(FIRECRAWL_MAX_PER_RUN) + " трат за прогон)"
          if FIRECRAWL_API_KEY
          else "не задан — только бесплатные пути загрузки")
    photo = announce_photo()
    print("Фото анонса:", photo if photo else "не задано — анонс без фото")
    init_path_pref()
    now = datetime.now(MSK)
    tk = now.strftime("%Y-%m-%d")
    tk_tuple = (now.year, now.month, now.day)
    # Логика матча по состоянию: сыгран -> чистим; в будущем -> ждём;
    # сегодня -> матч-день; без даты -> ждём до 2 часов и перепроверяем
    st0 = load_state()
    match_url = ""
    mdate = mtime = cal_venue = None
    cal_is_home = None
    if st0.get("match_url"):
        md0 = st0.get("match_mdate") or []
        cdate = (int(md0[0]), int(md0[1]), int(md0[2])) \
            if len(md0) == 3 else None
        if cdate and cdate < tk_tuple:
            print("Матч в кэше уже сыгран:", st0["match_url"],
                  cdate, "— ищем следующий")
            clear_match_cache(st0)
            save_state(st0)
        elif cdate and cdate > tk_tuple:
            mt = st0.get("match_time") or []
            ts = (format(int(mt[0]), "02d") + ":" + format(int(mt[1]),
                                                          "02d")) \
                if len(mt) == 2 else "уточняется"
            print("Следующий матч найден ранее:", st0["match_url"],
                  "| дата", cdate, "| старт", ts,
                  "| площадка:", st0.get("match_venue") or "уточняется",
                  "— ждём день игры")
            return
        elif cdate == tk_tuple:
            match_url = st0["match_url"]
            mdate = cdate
            mt = st0.get("match_time") or []
            mtime = (int(mt[0]), int(mt[1])) if len(mt) == 2 else None
            cal_venue = st0.get("match_venue")
            cal_is_home = st0.get("match_is_home")
            print("Настал день матча из состояния:", match_url,
                  "| старт:", (format(mtime[0], "02d") + ":"
                               + format(mtime[1], "02d")) if mtime
                  else "уточняется",
                  "| площадка:", cal_venue or "уточняется")
        else:
            ts = st0.get("match_pending_ts", 0)
            if ts and time.time() - ts < 7200:
                print("Матч в кэше без даты — перепроверим через",
                      format((7200 - (time.time() - ts)) / 60, ".0f"),
                      "минут")
                return
            print("Матч в кэше без даты — перепроверяем календарь")
            clear_match_cache(st0)
            save_state(st0)
    elif st0.get("no_match_date") == tk:
        ts = st0.get("no_match_ts", 0)
        if time.time() - ts < 7200:
            print("Матч на сегодня не найден ранее (кэш) — выходим")
            return
        print("С прошлой проверки календаря больше 2 часов — перепроверяем")
    if not match_url:
        cal = jina(CALENDAR_URL, must_contain=OUR_KEY)
        if not cal:
            print("Календарь не скачался — выходим, повтор через 5 минут")
            return
        match_url, mdate, mtime, cal_venue, cal_is_home = \
            find_our_match(cal, now.date())
        if not match_url:
            st0["no_match_date"] = tk
            st0["no_match_ts"] = time.time()
            save_state(st0)
            print("Наш матч на сегодня не найден — выходим")
            print("---- СЫРОЙ КАЛЕНДАРЬ (первые 3000 симв.) ----")
            print(cal[:3000])
            return
        if mdate is None:
            print("Матч найден, но дата в календаре не распознана —",
                  match_url, "— дата будет проверена по странице матча")
        elif mdate < tk_tuple:
            st0["match_url"] = match_url
            st0["match_url_date"] = tk
            st0["match_pending_ts"] = time.time()
            st0.pop("no_match_date", None)
            save_state(st0)
            print("Матч с прошедшей датой не сыгран:", match_url, mdate,
                  "— вероятно перенос, перепроверяем через 2 часа")
            return
        elif mdate != tk_tuple:
            st0["match_url"] = match_url
            st0["match_url_date"] = tk
            st0["match_mdate"] = list(mdate)
            if mtime:
                st0["match_time"] = list(mtime)
            if cal_venue:
                st0["match_venue"] = cal_venue
            if cal_is_home is not None:
                st0["match_is_home"] = cal_is_home
            st0.pop("no_match_date", None)
            save_state(st0)
            ts = (format(mtime[0], "02d") + ":"
                  + format(mtime[1], "02d")) if mtime else "уточняется"
            print("Следующий матч найден:", match_url,
                  "| дата", mdate, "| старт", ts,
                  "| площадка:", cal_venue or "уточняется",
                  "— ждём день игры")
            return
        else:
            st0["match_url"] = match_url
            st0["match_url_date"] = tk
            st0["match_mdate"] = list(mdate)
            if mtime:
                st0["match_time"] = list(mtime)
            if cal_venue:
                st0["match_venue"] = cal_venue
            if cal_is_home is not None:
                st0["match_is_home"] = cal_is_home
            st0.pop("no_match_date", None)
            st0.pop("match_pending_ts", None)
            save_state(st0)
    # Страница матча: до двух попыток
    global OUR_IS_HOME, START_H, START_M, TIME_STR
    t1 = t2 = None
    md = html = ""
    page_date = page_time = None
    page_loc = "уточняется"
    for attempt in range(2):
        md = jina(match_url, must_contain="teams/application")
        if not md:
            print("Страница матча не скачалась")
            continue
        t1, t2 = parse_teams(md)
        # t1 — всегда наша команда (v2.64); проверка на всякий случай
        if OUR_KEY not in t1.upper():
            print("Это не наш матч:", t1, t2)
            return
        OUR_IS_HOME = OUR_KEY in t1.upper()
        if cal_is_home is not None:
            OUR_IS_HOME = cal_is_home
            print("Хозяин/гость из календаря:",
                  "мы дома" if OUR_IS_HOME else "мы гости")
        print("Команды:", disp_name(t1), "vs", disp_name(t2),
              "| Мы хозяева:", OUR_IS_HOME)
        try:
            page_date, page_time, page_loc = extract_match_info(md, "",
                                                                t1, t2)
        except Exception:
            page_loc = "уточняется"
            print("Ошибка разбора шапки (продолжаем):")
            print(traceback.format_exc())
        if page_time is None:
            try:
                n_date, n_time = page_datetime(md, "", t1, t2)
                if n_time:
                    page_time = n_time
                    page_date = page_date or n_date
            except Exception:
                print("Ошибка числового фолбэка (продолжаем):")
                print(traceback.format_exc())
        if page_date:
            break
        if page_date is None and t1 and t1 in md:
            idx = md.find(t1)
            print("---- ОКНО ВОКРУГ НАШЕЙ КОМАНДЫ (для отладки) ----")
            print(md[max(0, idx - 300): idx + 1200].replace("\n", " ¶ "))
        print("Шапка не распознана, попытка", attempt + 1, "из 2")
        time.sleep(5)
    if not md or not t1:
        print("Не удалось получить страницу матча — выходим")
        return
    eff_date = mdate or page_date
    if eff_date is None:
        print("Дату матча определить не удалось — выходим без постов")
        st0["match_url"] = match_url
        st0["match_url_date"] = tk
        st0["match_pending_ts"] = time.time()
        save_state(st0)
        return
    if eff_date != (now.year, now.month, now.day):
        print("Наш матч не сегодня:", eff_date, "— кэшируем и ждём")
        st0["match_url"] = match_url
        st0["match_url_date"] = tk
        st0["match_mdate"] = list(eff_date)
        if page_time:
            st0["match_time"] = list(page_time)
        if cal_venue:
            st0["match_venue"] = cal_venue
        st0.pop("no_match_date", None)
        save_state(st0)
        return

    # Дата = сегодня: качаем полный HTML (лайв-лента, карточки, локация)
    html = jina_full_html(match_url)
    if html:
        try:
            h_date, h_time, h_loc = extract_match_info(
                md, html, t1, t2, quiet=True)
            if h_time and page_time is None:
                page_time = h_time
                page_date = page_date or h_date
            if h_loc and h_loc != "уточняется":
                page_loc = h_loc
        except Exception:
            print("Ошибка повторного разбора шапки (продолжаем):")
            print(traceback.format_exc())

    LOCATION = cal_venue or page_loc
    if mtime:
        START_H, START_M = mtime
        TIME_STR = format(START_H, "02d") + ":" + format(START_M, "02d")
    elif page_time:
        START_H, START_M = page_time
        TIME_STR = format(START_H, "02d") + ":" + format(START_M, "02d")
    else:
        TIME_STR = "уточняется"
    print("Старт матча:", TIME_STR, "| Локация:", LOCATION)

    proto = jina(match_url + "?active=protocol")
    ev_md = jina(match_url + "?active=events")
    bc_html = jina_full_html(match_url + "?active=broadcast")
    # t1 — всегда наша команда (v2.64)
    lineup = our_lineup(md, proto, t1)

    st = load_state()
    if st.get("match_date") != tk:
        old = {k: st[k] for k in STATS_KEYS if k in st}
        old.update({k: st[k] for k in ("match_url", "match_url_date",
                                       "match_mdate", "match_time",
                                       "match_venue", "match_is_home",
                                       "fetch_path",
                                       "standings_cache") if k in st})
        st = {"seen": [], "started": False, "final": False,
              "score": [0, 0], "match_date": tk}
        st.update(old)
        save_state(st)
    st.setdefault("seen", [])
    st.setdefault("started", False)
    st.setdefault("final", False)
    st.setdefault("score", [0, 0])
    st["match_url"] = match_url
    st["match_url_date"] = tk
    if mtime:
        st["match_time"] = list(mtime)
    if cal_venue:
        st["match_venue"] = cal_venue
    if cal_is_home is not None:
        st["match_is_home"] = cal_is_home
    save_state(st)

    sync_stats_safe(st, match_url=match_url)

    if st.get("final"):
        print("Матч уже закрыт в состоянии — выходим")
        return

    # Окна: при известном времени анонс с 11:00 (утренние — от T-20),
    # состав с T-20, старт/итог по шапке. Без времени — от 11:00,
    # старт по первому событию, итог через 85 минут после него.
    end_of_day = now.replace(hour=23, minute=59, second=0,
                             microsecond=0)
    if TIME_STR != "уточняется":
        t0 = now.replace(hour=START_H, minute=START_M,
                         second=0, microsecond=0)
        tend = t0 + timedelta(minutes=DURATION_MIN)
        win_start = t0 - timedelta(minutes=LINEUP_CHECK_BEFORE)
        time_known = True
        ann_from = min(now.replace(hour=11, minute=0, second=0,
                                   microsecond=0), win_start)
        ann_until = tend
    else:
        t0 = now.replace(hour=18, minute=0, second=0, microsecond=0)
        tend = t0 + timedelta(minutes=DURATION_MIN)
        win_start = now.replace(hour=11, minute=0, second=0,
                                microsecond=0)
        time_known = False
        ann_from = win_start
        ann_until = end_of_day
    win = win_start <= now < ann_until

    if now < ann_until and now >= ann_from and st.get("announced") != tk:
        standings_text = ""
        try:
            standings = standings_with_cache(st, t1, t2)
            standings_text = standings_block(standings, t1, t2)
        except Exception:
            print("Ошибка блока таблиц (продолжаем):")
            print(traceback.format_exc())
        # Соперник — всегда t2 (v2.64)
        post = announcement(disp_name(t2), eff_date, TIME_STR, LOCATION,
                            standings_text)
        print("---- АНОНС ----")
        send_with_photo(post, announce_photo())
        st["announced"] = tk
        save_state(st)
    if time_known and st.get("hour1") != tk:
        dt_min = (t0 - now).total_seconds() / 60
        if 0 < dt_min <= 62.5 and LOCATION != "уточняется":
            post = hour_reminder(TIME_STR, LOCATION)
            print("---- НАПОМИНАНИЕ ЗА ЧАС ----")
            send(post)
            st["hour1"] = tk
            save_state(st)
        elif LOCATION == "уточняется" and 0 < dt_min <= 62.5:
            print("Напоминание за час отложено: локация не распознана,"
                  " до старта", format(dt_min, ".1f"), "минут")
            if dt_min <= 51:
                post = hour_reminder(TIME_STR, "уточняется")
                print("---- НАПОМИНАНИЕ ЗА ЧАС (локация не найдена) ----")
                send(post)
                st["hour1"] = tk
                save_state(st)
    if win and st.get("lineup") != tk and lineup:
        send_lineup(lineup)
        st["lineup"] = tk
        save_state(st)

    # Живой цикл матч-дня: раз в минуту перечитываем страницы и постим
    # события. После старта не выходим до подтверждения финала.
    iter_n = 0
    loop_deadline = now + timedelta(minutes=LIVE_LOOP_LIMIT_MIN)
    prev_sig = None
    stale_rounds = 0
    force_bypass = False
    bc_html = ""
    while True:
        now = datetime.now(MSK)
        print("Живой цикл: итерация,", now.strftime("%H:%M"))
        win_now = win_start <= now < ann_until

        if win_now and st.get("lineup") != tk:
            nlineup = our_lineup(md, proto, t1)
            if nlineup:
                lineup = nlineup
                print("СОСТАВ — найдено", len(lineup), "игроков")
        if st.get("lineup") != tk and lineup:
            send_lineup(lineup)
            st["lineup"] = tk
            save_state(st)

        events = build_events(md, html, proto, ev_md, lineup,
                              t1, t2, bc_html)

        start_ok = (t0 <= now < tend) if time_known else bool(events)
        if start_ok and st.get("started") != tk:
            st["started"] = tk
            if events and not st.get("first_ts"):
                st["first_ts"] = time.time()
            save_state(st)
            send(started_post_text(t1, t2))

        post_events(events, st, match_url)
        if events:
            st["score"] = events[-1]["score"]
        save_state(st)

        if st.get("final"):
            return

        # Итог: старт+75 мин при известном времени, иначе 85 мин после
        # первого события. Двухитерационное подтверждение счёта.
        if st.get("started"):
            if time_known:
                final_ok = now > tend
            elif st.get("first_ts"):
                final_ok = (time.time() - st["first_ts"]
                            > (DURATION_MIN + 10) * 60)
            else:
                final_ok = False
            if final_ok:
                cur = list(events[-1]["score"]) if events else None
                if not cur or cur == [0, 0]:
                    page_sc = final_score_from_page(md, t1, t2) \
                        or html_score(html, t1, t2)
                    if page_sc:
                        # счёт страницы [хозяин, гость] -> [наши, соперник]
                        cur = list(page_sc) if OUR_IS_HOME \
                            else [page_sc[1], page_sc[0]]
                if cur:
                    pend = st.get("final_pending_score")
                    pend_ts = st.get("final_pending_ts", 0)
                    if pend and cur == pend:
                        print("Финал подтверждён: счёт стабилен —", cur)
                    elif pend and time.time() - pend_ts > 3600:
                        print("Финал по тайм-ауту (60 мин) — берём счёт:",
                              cur)
                    else:
                        if pend:
                            print("Счёт изменился:", pend, "->", cur,
                                  "— финал отложен до следующей минуты")
                        else:
                            print("Финал отложен (кандидат счёта:",
                                  str(cur) + ")")
                        st["final_pending_score"] = list(cur)
                        if not pend_ts:
                            st["final_pending_ts"] = time.time()
                        save_state(st)
                        cur = None
                    if cur:
                        st["final"] = True
                        st["score"] = list(cur)
                        st.pop("final_pending_score", None)
                        st.pop("final_pending_ts", None)
                        save_state(st)
                        # счёт уже [наши, соперник]
                        send(final_post_text(list(st["score"]), t1, t2))
                        sync_stats_safe(st, force=True,
                                        match_url=match_url)
                        print("Трат ключа Jina за прогон:",
                              _KEY_SPENDS["n"])
                        print("Трат Firecrawl за прогон:",
                              _FC_SPENDS["n"])
                        return
                else:
                    print("Финал отложен: счёт не определён — ждём минуту")

        if now > end_of_day:
            print("День кончился без финала — выходим из живого цикла")
            return
        if st.get("started") and now > loop_deadline:
            print("Живой цикл исчерпал", LIVE_LOOP_LIMIT_MIN,
                  "минут — финал добьют следующие прогоны")
            return
        if not win_now and not st.get("started"):
            return
        # Пауза минута + перечитка. При застое (3 итерации) — обход
        # кэша Jina nonce'ом
        time.sleep(LIVE_POLL_SEC)
        iter_n += 1
        bypass_now = force_bypass
        force_bypass = False
        nproto = jina(match_url + "?active=protocol", no_cache=bypass_now)
        if nproto:
            proto = nproto
        if bypass_now or iter_n % MD_REREAD_MIN == 0:
            n_ev = jina(match_url + "?active=events", no_cache=bypass_now)
            if n_ev:
                ev_md = n_ev
        nhtml = ""
        if bypass_now or iter_n % HTML_REREAD_MIN == 0:
            nhtml = jina_full_html(match_url, no_cache=bypass_now)
            if nhtml:
                html = nhtml
        nbc = ""
        if bypass_now or iter_n % HTML_REREAD_MIN == 0:
            nbc = jina_full_html(match_url + "?active=broadcast",
                                 no_cache=bypass_now)
            if nbc and "match-broadcast__event" in nbc:
                bc_html = nbc
        if bypass_now or iter_n % MD_REREAD_MIN == 0:
            nmd = jina(match_url, must_contain="teams/application",
                       no_cache=bypass_now)
            if nmd:
                md = nmd
        if nproto:
            sig = hashlib.md5(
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
                send("🚨 Ошибка бота:\n<pre>"
                     + esc(traceback.format_exc()[-2500:]) + "</pre>")
                st["last_err_ts"] = time.time()
                save_state(st)
        except Exception:
            print("Не удалось отправить отчёт об ошибке")
        raise
