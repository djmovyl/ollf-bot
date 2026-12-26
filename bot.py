import os, re, time, json, hashlib, requests, traceback
from datetime import datetime, timedelta, timezone

VERSION = "bot-2.59 (26.12.2026)"

TOKEN = os.environ.get("BOT_TOKEN", "")
CHANNEL = os.environ.get("CHANNEL", "")
# Вторая группа-зеркало: посты дублируются туда, если секрет задан.
# Если CHANNEL_2 пуст — бот просто шлёт только в основную группу
CHANNEL_2 = os.environ.get("CHANNEL_2", "")
# Основной канал ФК: боевые посты уходят сюда вместе с CHANNEL_2.
# CHANNEL — только тестовая площадка (реплеи), в prod не входит.
CHANNEL_3 = os.environ.get("CHANNEL_3", "")
# Адрес Telegram API: через Cloudflare Worker, если задан TG_API_URL
TG_API = os.environ.get("TG_API_URL", "https://api.telegram.org")
# Секрет прокси из воркера (заголовок x-proxy-secret)
TG_PROXY_SECRET = os.environ.get("TG_PROXY_SECRET", "")
# Ключ Jina Reader: страховой режим. Анонимный доступ пробуем первым,
# с ключом — только когда обе анонимные ступени не взяли
JINA_KEY = os.environ.get("JINA_API_KEY", "")
# Ключ Firecrawl: платная резервная ступень после анонимного Jina.
# Бесплатные пути (воркер, прокси, direct, анонимный Jina) — всегда
# первыми; Firecrawl включается, только если они отдали заглушки
FIRECRAWL_API_KEY = os.environ.get("FIRECRAWL_API_KEY", "")
# Эндпоинты Firecrawl по приоритету: v2 актуален, v1 — запасной
# (раньше стоял один v1 и API отвечал 410 Gone)
FIRECRAWL_APIS = ["https://api.firecrawl.dev/v2/scrape",
                  "https://api.firecrawl.dev/v1/scrape"]
# Бюджет платных трат за прогон: живой цикл перечитывает страницы
# каждую минуту — без бюджета упорные заглушки сожгли бы кредиты.
# После исчерпания ступень молчит до конца прогона
FIRECRAWL_MAX_PER_RUN = 15
# Фото анонса: URL картинки из секрета ANNOUNCE_PHOTO (обновляется
# раз в неделю) или локальный файл assets/preview.jpg в репозитории.
# Локальный файл имеет приоритет — его видно сразу в git
ANNOUNCE_PHOTO_URL = os.environ.get("ANNOUNCE_PHOTO", "").strip()
ANNOUNCE_PHOTO_FILE = "assets/preview.jpg"
CALENDAR_URL = "https://ollf.ru/tournament/1067343/calendar"
TABLES_URL = "https://ollf.ru/tournament/1067343/tables"
OUR_KEY = "ITPROVIDER"
# Режимы работы:
#   "prod"      -> боевой: календарь + реальные посты в канал
#   "test_log"  -> полный боевой сценарий на реальном матче,
#                  но посты только в лог (проверка без рассылки)
#   "test_live" -> РЕПЛЕЙ полного матч-дня на MATCH_URL (адрес можно
#                  задать переменной BOT_TEST_MATCH), посты только в лог
# Режим берём из окружения: ручной запуск workflow выбирает режим
# в выпадающем списке (prod / test_log / test_live), плановые прогоны
# по cron — prod. Значение в коде — фолбэк для локального запуска.
MODE = os.environ.get("BOT_MODE", "test_log").strip().strip('"').lstrip("\\")
# Для совместимости со старыми проверками
PAST_MATCH = MODE != "test_log"
# Матч для реплея: из переменной окружения BOT_TEST_MATCH (ручной
# запуск с URL в поле match_url) или запасной тестовый матч
# (ChessBall — ФК Группа компаний 369)
MATCH_URL = os.environ.get("BOT_TEST_MATCH", "").strip() \
    or "https://ollf.ru/match/5905529"
START_H, START_M = 18, 0
DURATION_MIN = 75
# Окно состава растянуто до 20 минут до старта — при редких прогонах
# планировщика не проскочим мимо
LINEUP_CHECK_BEFORE = 20
# Живой цикл: во время матч-дня бот не выходит из прогона и
# перечитывает страницу матча раз в минуту — события уходят в канал
# с лагом до минуты вместо 10 минут крона
LIVE_POLL_SEC = 60
# Страховка: после старта матча крутимся не дольше 150 минут.
# Цикл теперь не закрывается на tend — он ждёт подтверждения финала,
# чтобы финальный пост не уезжал на вечер при редких крон-прогонах.
LIVE_LOOP_LIMIT_MIN = 150
# Экономия ключа Jina в живом цикле: полный HTML — самая дорогая
# страница, перечитываем его раз в HTML_REREAD_MIN минут; md нужен
# только для шапки и финального счёта — раз в MD_REREAD_MIN минут.
# Протокол — главный источник событий, перечитывается каждую итерацию.
HTML_REREAD_MIN = 5
MD_REREAD_MIN = 15
# Кэш турнирной таблицы: страница таблиц — самая дорогая в пайплайне,
# а стендинги нужны только для блока в анонсе. TTL — 48 часов.
STANDINGS_TTL_H = 48
VK_TRANSLATION = "https://vkvideo.ru/@club154907309/all"
# Ссылка на трансляцию: берём из секрета STREAM_URL, если задан,
# иначе — запасная ссылка на канал VK
STREAM_URL = os.environ.get("STREAM_URL", VK_TRANSLATION)
# У каждого режима своё состояние: тесты не должны оставлять «seen»
# и пометки синка статистики в боевом prod_state.json
STATE_FILE = {"prod": "prod_state.json",
              "test_log": "test_state.json",
              "test_live": "test_live_state.json"}[MODE]

# Речевой слой: постген с клише, милстоунами и сезонной статистикой.
# Если файла нет рядом с ботом — работаем в старом формате постов.
try:
    import postgen as pg
except ImportError:
    pg = None
    print("postgen.py не найден — посты пойдут старым форматом")

# Поля сезонной статистики: переживают ежедневный сброс состояния
STATS_KEYS = ("season_stats", "stats_synced_at", "stats_synced_match_urls")

# Отладочные дампы: печатаем один раз за прогон, иначе живой цикл
# на каждой пустой итерации раздувает лог сотнями тысяч символов
_DEBUG_DUMPED = {"events": False, "lineups": False, "score": False}

# Кулдаун траты ключа Jina в обходе кэша: живой цикл не должен
# выжигать ключ каждую минуту при упорных заглушках
_LAST_KEY_TS = {"ts": 0.0}

# Счётчик трат ключа Jina за прогон: печатаем в итерациях живого цикла
# и в конце реплея — единица сверки с расходом в кабинете Jina
_KEY_SPENDS = {"n": 0}

# Firecrawl: счётчик трат за прогон и флаг исчерпания кредитов (402)
_FC_SPENDS = {"n": 0}
_FC_EXHAUSTED = {"flag": False}

# Служебные константы для регулярок: избегаем опасных последовательностей
BS = chr(92)
LB = BS + "["
RB = BS + "]"
LP = BS + "("
RP = BS + ")"
S = BS + "s"

# Время события: '4'10"', '4'10''' — минуты и секунды, любые кавычки,
# пробелы факультативны (в лайве ОЛЛФ встречаются оба варианта)
TIME_PAT = re.compile(r"(\d{1,3})'(?:\s*(\d{1,2})\s*[\"″'’]{1,2})?")
SCORE_END = re.compile(r"(\d{1,2})\s*:\s*(\d{1,2})\s*$")
# Счёт в маркдауне ОЛЛФ бывает и через двоеточие, и через дефис
# ('1 : 1', '1 - 1', '4 - 2') — общий регэксп для обоих разделителей
SCORE_ANY = re.compile(r"(\d{1,2})\s*[:\-–—]\s*(\d{1,2})")
NAME = r"[А-ЯЁ][а-яё\-]+"
NAME_RE = re.compile(NAME + r"\s+" + NAME)

IMG_MD = re.compile(
    "!" + LB + "[^" + RB + "]*" + RB + LP + "[^" + RP + "]*" + RP)
# Маркдаун-ссылка: [текст](адрес) -> текст
PAT_LINK = re.compile(
    LB + "([^" + RB + "]*)" + RB + LP + "[^" + RP + "]*" + RP)
PAT_P = re.compile(
    r"\*\s+(\d{1,2})\s+" + LB + r"\s*"
    + "(" + NAME + r")\s+(" + NAME + r")"
    + r"([^" + RB + "]*)" + RB + LP
    + r"\s*https://ollf\.ru/player/", re.I)
PAT_TEAM = re.compile(
    LB + r"([^" + LB + RB + "!]+?)" + RB + LP
    + r"https://ollf\.ru/tournament/\d+/teams/application\?team_id=\d+",
    re.I)

# --- Живая лента онлайн-табло (HTML страницы матча) ---
# Блок события: <li class="match-broadcast__event">...</li>.
# Внутри: время (event-min), тип — класс svg-иконки ('goal' и др.),
# автор (comment-primary), ассистент (comment-muted) и бейдж команды
# с team_id в URL логотипа (st.joinsport.io/team/<id>/...)
LIVE_BLOCK = re.compile(
    r'<li class="match-broadcast__event">(.*?)</li>', re.S)
LIVE_MIN = re.compile(r'event-min[^>]*>\s*(\d+)\'\s*(\d+)?')
LIVE_ICON = re.compile(r'event-ico.*?<svg class="([\w-]+)"', re.S)
LIVE_PRIMARY = re.compile(
    r'comment-primary">\s*([^<]+?)\s*(?:<span|</div>)')
LIVE_MUTED = re.compile(r'comment-muted">\s*([^<]+?)\s*<')
LIVE_TEAM = re.compile(r'comment-logo"><img src="[^"]*/team/(\d+)/')

# team_id нашей команды — фолбэк, если на странице не найден
OUR_TEAM_ID = 1381365

CARD_RED = ("кк", "красн", "🟥", "red card", "удал",
            "card-red", "card_red", "redcard")
CARD_YELLOW = ("жк", "жёлт", "желт", "жолт", "🟨", "yellow card",
               "предупреждение", "card-yellow", "card_yellow",
               "yellowcard")
# Автогол: проверяется первым — строка содержит счёт, и без своей
# ветки она уходила бы в обычный гол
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

# Шапка матч-дня: '15 ноября / воскресенье / 20:00'.
# Разделитель нежадный и без двоеточия — не съедает цифру из времени
DT_LINE = re.compile(
    r"(\d{1,2})\s+(" + MONTH_RE + r")[^:]{0,30}?(\d{1,2}):(\d{2})",
    re.I)
# Числовой фолбэк: '22.11.2026' и рядом '18:00'
NUM_DATE = re.compile(r"\b(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?\b")
TIME_ONLY = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
# Площадка в контексте календаря: 'Манеж Физра', 'Стадион Тасма'
VENUE_CTX = re.compile(
    "(Манеж|Стадион|Арена|Спорткомплекс|ФОК)" + S + "+"
    + "[A-ZА-ЯЁA-Za-z0-9][^" + S + "|,;]*")
# Площадка в строке календаря: токен сразу после времени ('19:10 Тасма')
VENUE_AFTER_TIME = re.compile(r"\b(\d{1,2}):(\d{2})\s+([^\s|]+)")
VENUE_STRIP = ".,;:!?()[]|«»\"'*"

OUR_IS_HOME = True
LOCATION = "уточняется"
TIME_STR = "уточняется"

# Порядок путей загрузки страниц: перебираем по очереди, удачный путь
# запоминаем в состоянии — следующий прогон начнёт с него.
# Firecrawl — последний путь: платная резервная ступень, включается,
# только если все бесплатные отдали заглушку анти-бота
PATH_PREF = ["worker", "allorigins", "codetabs", "direct", "jina",
             "firecrawl"]

# Крупный счёт: кейкап-цифры. Основная реализация — в postgen,
# здесь локальный фолбэк на случай, если postgen не найден
def score_big(sc):
    """Счёт эмодзи-цифрами: (4,3) -> '4️⃣ : 3️⃣'.
    Кейкапы собираются из код-поинтов: цифра + вариационный
    селектор + combining keycap — копирование не ломает символы."""
    def digits(n):
        return " ".join(chr(48 + int(c)) + chr(0xFE0F) + chr(0x20E3)
                        for c in str(n))
    return digits(sc[0]) + " : " + digits(sc[1])


def stream_link():
    """Кликабельная строка 'Ссылка на трансляцию' или пустая строка,
    если ссылка не задана."""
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
    # Маршруты рассылки: бой — в CHANNEL_2 + CHANNEL_3 (канал ФК).
    # CHANNEL в prod не участвует (только тестовая площадка).
    if MODE == "prod":
        for ch in (CHANNEL_2, CHANNEL_3):
            if not ch:
                continue
            res = tg("sendMessage", chat_id=ch, text=text[:3900],
                     parse_mode="HTML")
            if not res.get("ok"):
                print("Telegram error (" + str(ch) + "):", res)
        return
    # test_log и test_live: посты только в лог, канал не трогаем
    print("[ТЕСТ] Сообщение НЕ отправлено в канал:")
    print(text.replace("<b>", "").replace("</b>", ""))


def announce_photo():
    """Источник фото анонса: локальный файл assets/preview.jpg, если
    он есть в репозитории, иначе URL из секрета ANNOUNCE_PHOTO.
    Пустая строка — анонс без фото (обычный текст)."""
    if os.path.exists(ANNOUNCE_PHOTO_FILE):
        return ANNOUNCE_PHOTO_FILE
    return ANNOUNCE_PHOTO_URL


def _send_photo_to(ch, photo, caption):
    """sendPhoto в один канал. photo — URL (Telegram скачает сам)
    или локальный файл (multipart). Возвращает ответ Telegram."""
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
    """Анонс с фото: фото вложением, текст — подписью (лимит 1024)
    или отдельным сообщением, если длиннее. Если фото не ушло —
    канал получает обычный текст, анонс не теряется ни при каких
    обстоятельствах."""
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
                    # Подпись не влезла: фото отдельно, текст следом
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
            # Фолбэк: текст без фото — анонс всё равно выходит
            res = tg("sendMessage", chat_id=ch, text=text[:3900],
                     parse_mode="HTML")
            if not res.get("ok"):
                print("Telegram error (" + str(ch) + "):", res)


def html_to_md(raw):
    """Сырой HTML в грубый маркдаун — общий конвертер для воркера,
    прокси и прямого запроса (ссылки и списки, как у Jina).
    Ссылки собираем в формат Jina [текст](адрес), при этом
    ОТНОСИТЕЛЬНЫЕ адреса дополняем до абсолютных: в сыром HTML ОЛЛФ
    ссылки идут как '/match/123' и '/tournament/.../teams/application',
    а все разборщики (find_our_match, PAT_TEAM, parse_team_ids)
    ждут полный 'https://ollf.ru/...'. Без этой правки прямая загрузка
    скачала календарь, но матч в нём не нашёлся."""
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw,
               flags=re.I | re.S)

    def _abs_link(m):
        href = m.group(1)
        if href.startswith("//"):
            href = "https:" + href
        elif href.startswith("/"):
            href = "https://ollf.ru" + href
        text = re.sub(r"<[^>]*>", "", m.group(2)).strip()
        return "[" + text + "](" + href + ")"

    s = re.sub(r"<a\s+[^>]*href\s*=\s*[\"']([^\"']+)[\"'][^>]*>(.*?)</a>",
               _abs_link, s, flags=re.I | re.S)
    s = re.sub(r"<(br|/p|/li|/tr|/h[1-6])[^>]*>", "\n", s, flags=re.I)
    s = re.sub(r"<li[^>]*>", "* ", s, flags=re.I)
    s = re.sub(r"<img[^>]*>", " ", s, flags=re.I)
    s = strip_tags(s)
    s = re.sub(r"[ \t]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n", s)


def worker_fetch(url):
    """Путь через наш Cloudflare Worker (/proxy) — у OLLF анти-бот,
    который отсекает даже IP Cloudflare (468), так что сейчас это
    скорее заготовка на случай, если защита ослабнет."""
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
    """Путь через публичный прокси allorigins. Возвращает сырой HTML
    или пустую строку."""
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
    """Путь через публичный прокси codetabs — без регистрации и ключей.
    Возвращает сырой HTML или пустую строку."""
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
    """Прямой запрос страницы, без посредников. Сайт OLLF отвечает
    анти-ботом (468) на серверные IP — тогда пустая строка."""
    try:
        r = requests.get(url, timeout=30, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) "
                          "Chrome/120.0 Safari/537.36"})
        print("direct:", url, "html" if html else "md",
              "->", r.status_code, len(r.text))
        if r.status_code != 200 or not r.text.strip():
            return ""
        if html:
            return r.text
        return html_to_md(r.text)
    except Exception as e:
        print("direct error:", e)
        return ""


def firecrawl_scrape(url, fmt, timeout=60):
    """Платная резервная ступень Firecrawl. fmt: 'markdown' или
    'rawHtml'. Возвращает контент или пустую строку.
    Защита кредитов: флаг 402 (кредиты кончились — ступень молчит
    до конца прогона), бюджет трат за прогон FIRECRAWL_MAX_PER_RUN,
    повторы только после 429 с нарастающей задержкой.
    Эндпоинты перебираются по списку FIRECRAWL_APIS (v2, затем v1):
    устаревший эндпоинт отвечает 410 — тело ответа печатаем в лог,
    чтобы ошибки были различимы."""
    if _FC_EXHAUSTED["flag"]:
        return ""
    if not FIRECRAWL_API_KEY:
        return ""
    if _FC_SPENDS["n"] >= FIRECRAWL_MAX_PER_RUN:
        print("firecrawl: бюджет прогона исчерпан (",
              FIRECRAWL_MAX_PER_RUN, "трат) — ступень пропущена")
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
                break  # к следующей внешней попытке
            if r.status_code == 402:
                _FC_EXHAUSTED["flag"] = True
                print("firecrawl: 402 — кредиты закончились, ступень "
                      "отключена до следующего прогона")
                return ""
            if r.status_code != 200:
                print("firecrawl:", api, url, fmt, "->", r.status_code,
                      "| ответ:", r.text[:200].replace("\n", " "))
                continue  # пробуем следующий эндпоинт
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
            print("firecrawl:", api, url, fmt, "-> 200", len(content),
                  "| трат за прогон:", _FC_SPENDS["n"])
            break

        if content:
            if len(content) < 500:
                # Малый ответ — печать содержимого для диагноза.
                # Повторы отменены: челлендж WAF одинаков на каждой
                # попытке, кредиты жечь бессмысленно. Шанс один —
                # с длинным waitFor; не прошёл — ступень отступает
                print("firecrawl: контент мал (", len(content),
                      "симв.) — содержимое:",
                      content[:300].replace("\n", " "))
                return ""
            return content
        # Сюда попадаем только после 429 (прочие ошибки выходят
        # раньше по return) — повторяем внешнюю попытку
        continue
    print("firecrawl: не удалось получить контент —", url)
    return ""

FC_UNWRAP = re.compile(
    r"\[!\[([^\]]*)\]\([^)]*\)([^]]*)\]\(([^)]+)\)")

def fc_md_clean(s):
    """Маркдаун Firecrawl -> вид, на который настроены парсеры
    (формат Jina). Две операции:
    1) вложенные ссылки-картинки [![alt](img)](href) -> [alt](href):
       Firecrawl оборачивает логотипы команд в ссылку заявки, без
       разворота PAT_TEAM и parse_team_ids не видят команды;
    2) бэкслэш-эскейпы ('\\-', '\\|', '\\ '): Firecrawl экранирует
       спецсимволы, и даты ('27\\.12\\.2026'), счёт ('\\- : -')
       и таблицы переставали распознаваться."""
    s = FC_UNWRAP.sub(lambda m: "[" + (m.group(1) + m.group(2)).strip()
                      + "](" + m.group(3) + ")", s)
    return re.sub(r"\\([\-\.\|!\(\)\[\]\#_\*\~\>\+\,\;\:\/\"\' ])",
                  r"\1", s)

def mark_key_fail():
    """Ключ Jina вернул заглушку анти-бота — уходим в кулдаун:
    ступень с ключом не пробуем 20 минут (и в этом, и в следующих
    прогонах, пока состояние живо). Анонимные ступени продолжают
    работать, ключ экономится."""
    try:
        s = load_state()
        s["key_fail_ts"] = time.time()
        save_state(s)
        print("Ключ Jina вернул заглушку — кулдаун 20 минут"
              " на его использование")
    except Exception:
        pass


def jina_reader(url, html=False, no_cache=False, must_contain=None):
    """Jina Reader ступенями, ключ — только в крайнем случае:
    1) до 2 анонимных попыток на исходном адресе (при no_cache=True
       пропускаем — кэшированная копия не нужна);
    2) до 2 анонимных попыток с обходом кэша (?r=2 или nonce);
    3) одна попытка с ключом из секрета JINA_API_KEY — не чаще раза
       в 20 минут после заглушки (кулдаун в состоянии) и не чаще
       раза в 5 минут в режиме no_cache.
    Попытки сокращены с 10 до 2: при упорной заглушке Firecrawl в
    конце цепочки надёжнее, чем 20 повторов одного пути (экономия
    ~3 минут на страницу).
    must_contain проверяется на месте: заглушка с ключом помечается
    как провал ключа — состояние переживает прогоны, крон тоже видит
    кулдаун. 401 и «подозрительно мал» HTML переводят на следующую
    ступень. Запросы с ключом помечены звёздочкой в логе."""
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
                    # Маркер настоящей страницы проверяем здесь:
                    # так заглушка с ключом помечается кулдауном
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
    """Восстановить порядок путей загрузки из состояния прошлого прогона.
    Порядок из старого состояния принимается только при полном
    совпадении набора путей (список путей расширялся — firecrawl
    добавлен последним)."""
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
    """Удачный путь становится первым — следующие запросы идут с него."""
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
    """Общий загрузчик: перебираем пути в запомненном порядке —
    Worker, прокси allorigins, прокси codetabs, прямой запрос,
    Jina Reader, Firecrawl (платная резервная ступень). Имя сохранено,
    чтобы не править вызовы по всему файлу.

    must_contain — маркер настоящей страницы: если его в контенте нет,
    это заглушка анти-бота (прокси отдают её со статусом 200). Такой
    ответ отбрасываем, путь заглушки удачным не считаем. Для Jina
    маркер пробрасывается в jina_reader: заглушка с ключом помечает
    ключ кулдауном.

    no_cache=True — пробрасывается в jina_reader: живой опрос матч-дня
    идёт с уникальным nonce, мимо кэша Jina. На Firecrawl не влияет:
    там кэша нет, каждый вызов — свежая загрузка (потому и бюджет)."""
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
    """Полный HTML: пути в запомненном порядке, у каждого — проверка
    на 'подозрительно мал' (защита от заглушек). Для Jina обход кэша
    и ключ уже встроены в jina_reader — здесь просто один вызов.
    Firecrawl отдаёт rawHtml с рендерингом JS — для страницы матча
    этого достаточно. no_cache=True — живой опрос: nonce в каждой
    попытке (только для Jina)."""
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
    """HTML в текст: выкидываем script/style, снимаем теги."""
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html,
               flags=re.I | re.S)
    return strip_tags(s)


def tables_text():
    """Текст страницы таблиц: приоритет — полный HTML (порядок
    колонок сохраняется), маркдаун — запасной вариант:
    он может терять числовые колонки у первой таблицы.
    Оба пути включают Firecrawl как резерв — через общий загрузчик."""
    html = jina_full_html(TABLES_URL)
    if len(html) >= 50000:
        return html_text(html)
    return jina(TABLES_URL) or html_text(html)


def flatten_table_md(s):
    """Чистим маркдаун таблицы: убираем картинки, ссылки, черты
    таблиц и звёздочки списков — Jina разбивает таблицы на списки,
    и цифры между | и * ломали разбор строки команды."""
    s = IMG_MD.sub(" ", s)
    s = PAT_LINK.sub(lambda m: m.group(1), s)
    s = s.replace("|", " ").replace("*", " ")
    return re.sub(r"\s+", " ", s)


def team_row(clean, name):
    """Строка таблицы: 'место Имя И В Н П МЗ - МП О'.
    Перебираем все вхождения имени — берём то, где цифры сошлись."""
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
            after = clean[m.end(): m.end() + 150]
            fm = re.match(
                r"\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})"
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
    # Сетка ещё не сформирована ('Этапы турнира не сформированы') —
    # не тратим время на разбор и не ловим чужие таблицы из сайдбара.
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
    our = standings.get(our_team)
    opp = standings.get(opp_team)
    if not our or not opp:
        return ""

    def ln(team, d):
        s = (esc(team) + " — <b>" + str(d["place"]) + "-е место</b>, "
             + str(d["pts"]) + " "
             + plural(d["pts"], "очко", "очка", "очков"))
        if d.get("gf") is not None:
            s += (" (" + str(d["games"]) + " "
                  + plural(d["games"], "игра", "игры", "игр")
                  + ", голы " + str(d["gf"]) + ":" + str(d["ga"]) + ")")
        else:
            s += (" (" + str(d["games"]) + " "
                  + plural(d["games"], "игра", "игры", "игр") + ")")
        return "• " + s

    return ("📊 <b>Турнирное положение</b>\n\n🔵 " + ln(our_team, our)
            + "\n⚪ " + ln(opp_team, opp))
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


def pin_tokens(text):
    """Все значки 📍 в тексте: [(позиция, название площадки)].
    Собираем до 3 слов подряд — получаем полное 'Манеж Физра',
    а не обрубок 'Манеж'. Ведущие слова-города отбрасываем."""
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
    """Локация: среди всех 📍 берём ближайшую к дате матча площадку —
    с полным названием. Затем fallback по регэкспу площадки
    в строках текста."""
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
            m = VENUE_CTX.search(line)
            if m:
                return m.group(0).strip()
    return "уточняется"


def extract_match_info(md, html, t1, t2, quiet=False):
    """Дата/время/локация со страницы матча (шапка матч-дня).
    Шапка, рядом с которой нет ни одного имени наших команд,
    датой матча не считается (защита от чужих шапок).
    Для кандидатов с нулевыми очками печатаем окно — сразу видно,
    почему наши имена рядом не нашлись (quiet отключает печать)."""
    texts = [md]
    if html:
        texts.append(strip_tags(html))
    cands = []
    date_positions = []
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
                if score:
                    cands.append((score, -m.start(), cd, ct))
                    print("Кандидат даты:", m.group(0), "| очки:", score)
                else:
                    print("Кандидат даты (очки 0):", m.group(0),
                          "| окно:", win[:150].replace("\n", " "))
        date_positions.append(positions)
    cands = [c for c in cands if c[0] > 0]
    if not cands:
        if not quiet:
            print("Шапок с нашими командами рядом не найдено")
        return None, None, find_location(texts, date_positions, quiet)
    best = max(cands, key=lambda c: (c[0], c[1]))
    if not quiet:
        print("Выбранная шапка:", best[2], best[3])
    return best[2], best[3], find_location(texts, date_positions, quiet)


def page_datetime(md, html, t1, t2):
    """Числовой фолбэк: '22.11.2026' и рядом '18:00' —
    для страницы предстоящего матча, где шапки матч-дня ещё нет."""
    texts = [md] + ([strip_tags(html)] if html else [])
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
            print("Числовой кандидат на странице:",
                  m.group(0), tm.group(0))
            return (y, mo, d), (int(tm.group(1)), int(tm.group(2)))
    return None, None


def parse_teams(md):
    idx = md.find("События матча")
    zone = md[:idx] if idx > 0 else md
    names = []
    for line in zone.splitlines():
        if "teams/application?team_id=" not in line:
            continue
        for c in find_brackets(line):
            c = c.strip()
            if (c and not c.startswith("!") and "Image" not in c
                    and ".png" not in c and c not in names):
                names.append(c)
    if len(names) >= 2:
        return names[0], names[1]
    return "Хозяева", "Гости"


def parse_team_ids(md):
    """Имя команды -> team_id из ссылок заявки в шапке матча.
    Нужно для привязки live-событий: бейдж события содержит team_id
    в URL логотипа — сравниваем с team_id заявки."""
    ids = {}
    for m in re.finditer(
            r"\[([^!\]]+?)\]\(https://ollf\.ru/tournament/\d+/"
            r"teams/application\?team_id=(\d+)", md):
        name = m.group(1).strip()
        if name and name not in ids:
            ids[name] = int(m.group(2))
    return ids


def is_junk(name):
    low = name.lower()
    return any(w in low for w in JUNK)


# Маркеры конца зоны составов — за ними идёт футер/боковая панель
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
            cur = m.group(1).strip()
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
    for label, text in (("protocol", proto), ("main", md)):
        if not text:
            continue
        secs = parse_lineups(text)
        if not secs:
            continue
        print("Составы из", label, ":", [s[0] for s in secs][:8], "...")
        cand = [pl for t, pl in secs
                if OUR_KEY.upper() in t.upper()
                or (our_name and t.strip() == our_name.strip())]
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


def md_events(md):
    out, score = [], [0, 0]
    for raw in md.splitlines():
        s = raw.strip()
        # События приходят и списком ('* ...'), и таблицей ('| ... |') —
        # снимаем ячейки и проверяем минутный формат. TIME_PAT ('4'10"')
        # специфичен для строк событий, в боковых таблицах такого
        # формата нет — случайных срабатываний не будет
        if "|" in s:
            s = s.replace("|", " ").strip()
        m = TIME_PAT.search(s)
        if not m:
            continue
        sec = int(m.group(2)) if m.group(2) else 0
        minute = int(m.group(1)) + (1 if sec > 0 else 0)
        tstr = m.group(0)
        # Убираем картинки: в лайв-протоколе имена идут простым текстом
        clean = IMG_MD.sub(" ", s)
        players = [c.strip() for c in find_brackets(clean)
                   if NAME_RE.fullmatch(c.strip())]
        if not players:
            # Лайв-формат: пары Имя Фамилия простым текстом после времени
            players = [p.group(0) for p in NAME_RE.finditer(clean[m.end():])]
        low = s.lower()
        scoring = None
        ms = SCORE_END.search(s)
        if not ms:
            # Счёт может быть '1:1', '1 - 1' и не в конце строки —
            # ищем общий регэксп по всей строке
            for ms in SCORE_ANY.finditer(clean):
                pass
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
            et = "subst"  # две фамилии без счёта — вероятная замена
        elif len(players) == 1:
            # Одна фамилия без счёта: возможно, карточка — решит HTML
            et = "card"
        else:
            et = "unknown"
            print("НЕОПОЗНАННОЕ СОБЫТИЕ (для отладки):", s[:500])
        out.append({"et": et, "minute": minute, "tstr": tstr,
                    "players": players, "score": score[:],
                    "scoring": scoring})
    return out


def merge_events(md, proto):
    evs = []
    seen = set()
    sources = [md_events(md)]
    if proto:
        sources.append(md_events(proto))
    for src in sources:
        for e in src:
            if e["et"] in ("unknown", "subst"):
                continue
            # Ключ дедупликации включает счёт на момент события:
            # два гола одной минуты и одного игрока (2:1 и 3:1)
            # больше не склеиваются — раньше второе съедалось
            key = (e["minute"], e["et"], tuple(e["players"]),
                   tuple(e.get("score") or []))
            if key in seen:
                continue
            seen.add(key)
            evs.append(e)
    evs.sort(key=lambda e: e["minute"])
    if not evs and not _DEBUG_DUMPED["events"]:
        _DEBUG_DUMPED["events"] = True
        print("---- СЫРЫЕ СТРОКИ СОБЫТИЙ (протокол, первые 60 строк) ----")
        src = proto or md or ""
        idx = src.find("События")
        zone = src[max(0, idx - 200): idx + 3000] if idx >= 0 else src[:3000]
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
    """Живая лента из HTML страницы матча (вкладка 'Онлайн').
    Тип события — по классу svg-иконки ('goal' и т.п.), автор — из
    comment-primary, ассистент — из comment-muted, команда — по
    team_id в URL логотипа бейджа. Лента идёт новыми сверху —
    переворачиваем в порядок по возрастанию минут. Замены пропускаем,
    неизвестная иконка печатается в лог (для отладки)."""
    if not html or "match-broadcast__event" not in html:
        return []
    out = []
    for chunk in LIVE_BLOCK.findall(html):
        mm = LIVE_MIN.search(chunk)
        im = LIVE_ICON.search(chunk)
        if not mm or not im:
            continue
        ico = im.group(1).lower()
        if "goal" in ico:
            et = "goal"
        elif "yellow" in ico or "yc" in ico:
            et = "yellow"
        elif "red" in ico or "rc" in ico or "redcard" in ico:
            et = "red"
        elif ("subst" in ico or "replace" in ico
              or "change" in ico):
            et = "subst"
        else:
            print("Лайв: НЕИЗВЕСТНАЯ иконка '" + ico
                  + "' (для отладки):", chunk[:250])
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
    return out

def name_variants(name):
    """Варианты имени команды: полное, без города ('г.Казань'),
    первые два слова."""
    vs = [name]
    n = re.sub(r"\s*г\.\s*\S+\s*$", "", name).strip()
    if n and n not in vs:
        vs.append(n)
    w = n.split()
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
    """Фолбэк итогового счёта из шапки страницы матча (зона до
    'События матча'). ОЛЛФ в маркдауне пишет счёты и '1 : 1', и
    '1 - 1' (дефис — стандартный разделитель в таблицах и шапках),
    поэтому принимаем оба. Счёт принимается, только если он стоит
    МЕЖДУ полными именами обеих команд: проверка по отдельным словам
    пропускала цифры чужого сайдбара ('Казань' в ссылках турниров,
    названия соперника — в личных встречах). Цифры больше 15 отсекаем,
    чтобы не принять за счёт время '20:00'."""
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
            hi = m.end() + 200
            win = zone[lo:hi]
            p1 = find_name_pos(win, t1)
            p2 = find_name_pos(win, t2)
            if p1 < 0 or p2 < 0:
                print("Кандидат счёта отклонён (нет полного имени "
                      "команды рядом):", a, "-", b)
                continue
            s_pos = m.start() - lo
            if not ((p1 < s_pos < p2) or (p2 < s_pos < p1)):
                print("Кандидат счёта отклонён (имена не по разные "
                      "стороны счёта):", a, "-", b)
                continue
        print("Счёт из шапки страницы:", a, "-", b)
        return [a, b]
    if t1 and t2 and not _DEBUG_DUMPED["score"]:
        _DEBUG_DUMPED["score"] = True
        print("---- СЫРАЯ ЗОНА СЧЁТА (первые 1500 симв.) ----")
        print(zone[:1500])
    return None


def render_post(ev):
    """Фолбэк-посты в новом едином стиле (если postgen недоступен):
    заголовок жирным -> минута -> действие -> счёт кейкапами -> клише.
    Без разделителей-линий."""
    m = ev["minute"]
    ml = "⏱ " + str(m) + "' минута"
    p_b = "<b>" + esc(ev["player"]) + "</b>" \
        if ev.get("player") and ev["player"] != "?" else "игрок"
    if ev["et"] == "goal":
        sc = score_big(ev["score"])
        if ev["ours"]:
            if ev.get("assist"):
                act = (p_b + " забивает — с паса <b>"
                       + esc(ev["assist"]) + "</b>.")
            else:
                act = p_b + " забивает."
            head = "🔥 <b>ГО-О-О-Л!</b>"
            closer = "Кто верил — тот не зря верил! 🔥"
        else:
            act = "Соперник делает счёт."
            head = "🥅 <b>ГОЛ В НАШИ ВОРОТА</b>"
            closer = "Отстаём — значит, пора прибавить! 💪"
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


def build_events(md, html, proto, lineup, t1=None, t2=None):
    our_names = set(n for _, n, _ in lineup) if lineup else set()
    if not our_names:
        print("ВНИМАНИЕ: состав пуст — «наши/соперник» определяем "
              "по team_id бейджа")
    team_ids = parse_team_ids(md)
    our_tid = None
    for name, tid in team_ids.items():
        if OUR_KEY in name.upper():
            our_tid = tid
    if our_tid is None:
        # Наша команда в этом матче — та же, что и в анонсе
        our_name = t1 if OUR_IS_HOME else t2
        our_tid = team_ids.get(our_name) if our_name else None
    if our_tid is None:
        our_tid = OUR_TEAM_ID
        print("team_id нашей команды не найден на странице — "
              "фолбэк:", our_tid)
    else:
        print("team_id нашей команды:", our_tid)
    id1 = team_ids.get(t1) if t1 else None
    id2 = team_ids.get(t2) if t2 else None
    page_score = html_score(html, t1, t2) if (html and t1 and t2) else None
    live_evs = live_events(html)
    if live_evs:
        print("Лайв-события из HTML:", len(live_evs))
    proto_evs = merge_events(md, proto)
    # Карточка из протокола, у которой на той же минуте и с тем же
    # игроком в лайв-ленте уже есть событие — это дубль гола без счёта
    if live_evs:
        proto_evs = [e for e in proto_evs
                     if e["et"] != "card"
                     or not any(l["minute"] == e["minute"]
                                and l["players"] and e["players"]
                                and l["players"][0] == e["players"][0]
                                for l in live_evs)]
    raw_evs = live_evs + proto_evs
    events = []
    seen = set()
    score = [0, 0]
    for e in sorted(raw_evs, key=lambda e: e["minute"]):
        player = e["players"][0] if e["players"] else "?"
        ev = {"et": e["et"], "minute": e["minute"],
              "player": player,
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
        # Счёт после события считаем на копии — до решения о дубле.
        # Ключ дедупликации теперь «минута-тип-игрок-счёт»: голы
        # одной минуты и одного игрока (2:1 и 3:1) разошлись,
        # а дубль из второй ленты не задваивает счёт
        cand = score[:]
        if ev["et"] in ("goal", "autogoal"):
            if "team_id" in e and e.get("team_id") is not None \
                    and (id1 is not None or id2 is not None):
                if e["team_id"] == id1:
                    cand[0] += 1
                elif e["team_id"] == id2:
                    cand[1] += 1
            elif ev["ours"]:
                cand[0 if OUR_IS_HOME else 1] += 1
            else:
                cand[1 if OUR_IS_HOME else 0] += 1
        key = (e["minute"], ev["et"], player, tuple(cand))
        if key in seen:
            continue
        seen.add(key)
        score[:] = cand
        if e.get("score") and e["score"] != [0, 0]:
            ev["score"] = list(e["score"])
        else:
            ev["score"] = page_score[:] if page_score else cand[:]
        events.append(ev)
    events.sort(key=lambda e: e["minute"])
    return events


def post_events(events, st, match_url, do_send=True):
    """Публикация событий: голы, автоголы и карточки — через postgen,
    при сбое — откат в старый формат render_post. Здесь же копится
    статистика матча: вход для сезонных цифр и милстоунов. Автоголы
    в статистику не идут."""
    counts = {}
    prev_our, prev_opp = 0, 0
    prev_goal, prev_goal_min, we_led = None, None, False
    for ev in events:
        # Счётчики матча обновляем ДО поста: сезонная цифра в посте
        # должна включать и текущий гол/пас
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
        # Ключ опубликованных постов со счётом: два гола одной минуты
        # и одного игрока (2:1 и 3:1) имеют одинаковый префикс
        # «минута-тип-игрок» — без счёта пост второго гола съедался
        eid = (str(ev["minute"]) + "-" + ev["et"] + "-" + ev["player"]
               + "-" + str(tuple(ev["score"])))
        if eid not in st["seen"]:
            post = None
            try:
                if pg is None:
                    raise RuntimeError("postgen недоступен")
                if ev["et"] == "goal":
                    cur = ev["score"]
                    our, opp = ((cur[0], cur[1]) if OUR_IS_HOME
                                else (cur[1], cur[0]))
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
                    our, opp = ((cur[0], cur[1]) if OUR_IS_HOME
                                else (cur[1], cur[0]))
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
        # Контекст для классификатора — после поста
        if ev["et"] in ("goal", "autogoal"):
            cur = ev["score"]
            o, p = (cur[0], cur[1]) if OUR_IS_HOME else (cur[1], cur[0])
            if o > p:
                we_led = True
            prev_our, prev_opp = o, p
            prev_goal = "scored" if ev["ours"] else "conceded"
            prev_goal_min = ev["minute"]


def sync_stats_safe(st, force=False, match_url=""):
    """Синк сезонной статистики со страницы заявки. Сбой не роняет
    бот — посты просто выйдут без сезонных цифр."""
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


def venue_from_context(ctx, dctx):
    """Площадка из контекста строки календаря. Приоритет: токен сразу
    ПОСЛЕ времени в строке матча ('19:10 Тасма') — в широком контексте
    VENUE_CTX может подхватить площадку соседнего матча. Если токена
    после времени нет — fallback на VENUE_CTX."""
    mtm = VENUE_AFTER_TIME.search(ctx)
    if mtm:
        tok = mtm.group(3).strip(VENUE_STRIP)
        if (tok and tok.isalpha() and not tok.isdigit()
                and tok.lower() not in CITY_WORDS):
            return tok
    vm = VENUE_CTX.search(dctx)
    if vm:
        return vm.group(0).strip()
    return None


def find_our_match(cal_md, today):
    """Ищем наш матч в календаре. Время и площадка — в соседних ячейках,
    дата — в ближайшем заголовке секции выше строки матча.
    Приоритет: матч с датой «сегодня», затем ближайший будущий.
    Матч без распознанной даты (сыгранный или далёкий) больше
    не подставляется как «матч на сегодня» — раньше бот из-за
    этого застревал на чужом матче на весь день."""
    cands = []
    lines = cal_md.splitlines()
    for i, raw in enumerate(lines):
        s = raw.strip()
        if OUR_KEY not in s or "ollf.ru/match/" not in s:
            continue
        m = re.search(r"match/(\d+)", s)
        if not m:
            continue
        near = [x.strip() for x in lines[max(0, i - 2): i + 3]
                if x.strip()]
        wide = [x.strip() for x in lines[max(0, i - 4): i + 5]
                if x.strip()]
        ctx = " | ".join(near)
        dctx = " | ".join(wide)
        tm = re.search(r"\b(\d{1,2}):(\d{2})\b", ctx)
        date = None
        for j in range(i, max(-1, i - 30), -1):
            date = line_date(lines[j].strip(), today)
            if date:
                break
        print("Кандидат календаря:", s[:120], "| дата:", date,
              "| время:", tm.group(0) if tm else None,
              "| будущий:", "- : -" in ctx)
        cands.append({"url": "https://ollf.ru/match/" + m.group(1),
                      "line": s, "context": ctx,
                      "date": date,
                      "time": (int(tm.group(1)), int(tm.group(2)))
                              if tm else None,
                      "venue": venue_from_context(ctx, dctx),
                      "upcoming": "- : -" in ctx})
    if not cands:
        return "", None, None, None
    tk = (today.year, today.month, today.day)
    today_pool = [c for c in cands if c["date"] == tk]
    if today_pool:
        pick = ([c for c in today_pool if c["upcoming"]] or today_pool)[0]
    else:
        future = sorted([c for c in cands if c["date"] and c["date"] > tk],
                        key=lambda c: c["date"])
        if not future:
            # Фолбэк: будущий матч без распознанной даты — берём первый
            # со счётом «- : -» (календарь идёт по возрастанию дат)
            upcoming_nodate = [c for c in cands if c["upcoming"]]
            if not upcoming_nodate:
                print("В календаре нет нашего матча ни на сегодня, "
                      "ни в будущем (кандидатов с именем:", len(cands), ")")
                return "", None, None, None
            pick = upcoming_nodate[0]
        else:
            pick = future[0]
    print("Строка календаря:", pick["line"][:300])
    print("Контекст строки:", pick["context"][:400])
    print("Дата из календаря:", pick["date"],
          "| время:", pick["time"], "| площадка:", pick["venue"])
    return (pick["url"], pick["date"], pick["time"], pick["venue"])


def announcement(opponent, mdate, time_str, loc, standings_text=""):
    ds = "уточняется"
    if mdate:
        y, mo, d = mdate
        ds = str(d) + " " + MONTHS_RU[mo - 1] + ", "
        ds += WEEKDAYS_RU[datetime(y, mo, d).weekday()]
    body = ("🔥⚽️ <b>FC ITPROVIDER — ДЕНЬ МАТЧА!</b> 🔥⚽️\n\n"
            "🆚 Соперник: «" + esc(opponent) + "»\n"
            "🗓 Дата: " + ds + "\n"
            "⏱ Старт: " + time_str + " (МСК)\n"
            "🗺 Локация: " + esc(loc))
    if standings_text:
        body += "\n\n" + standings_text
    if STREAM_URL:
        body += "\n\n" + stream_link()
    return body + "\n\nСледите за обновлениями в нашей группе!"


def hour_reminder(time_str, loc):
    if loc and loc != "уточняется":
        loc_line = "📍 <b>" + esc(loc).upper() + "</b>"
    else:
        loc_line = ("📍 <b>Локация уточняется</b> — гляньте в календаре "
                    "турнира: " + esc(CALENDAR_URL))
    return ("⏰ <b>ИГРА УЖЕ СКОРО!</b>\n\n"
            "⏱ Начало в <b>" + time_str + "</b> (МСК)\n\n" + loc_line)


def final_post_text(sc, our_team, opp_team):
    """Текст «МАТЧ ЗАВЕРШЁН» — общий для боевого режима и реплея.
    Счёт нормализуется под нашу сторону (наши голы первыми), вердикт
    всегда со счётом и именами — путаницы «хозяин : гость» больше нет,
    при любом исходе (победа, ничья, поражение) формулировка своя."""
    our, opp = (sc[0], sc[1]) if OUR_IS_HOME else (sc[1], sc[0])
    if our > opp:
        emj = "🎉"
        verdict = ("<b>" + esc(our_team) + " побеждает «" + esc(opp_team)
                   + "» со счётом " + str(our) + ":" + str(opp) + "!</b>")
        closer = "Спасибо за игру, команда! 💙"
    elif our < opp:
        emj = "😔"
        verdict = ("«" + esc(opp_team) + "» оказывается сильнее — "
                   + str(opp) + ":" + str(our) + ".")
        closer = "Разбираем ошибки и готовимся к следующей игре! 💪"
    else:
        emj = "🤝"
        verdict = ("Ничья! " + esc(our_team) + " — «" + esc(opp_team)
                   + "» " + str(our) + ":" + str(opp))
        closer = "Борьбу продолжаем — вперёд, ITPROVIDER! 💙"
    return ("🏁 <b>МАТЧ ЗАВЕРШЁН!</b>\n\n"
            + esc(our_team) + " — " + esc(opp_team) + "\n\n"
            + score_big((our, opp)) + "\n\n"
            + emj + " " + verdict + "\n\n" + closer)


def started_post_text(t1, t2):
    """Текст «МАТЧ НАЧАЛСЯ» — общий для боевого режима и реплея."""
    return ("🏟️ <b>МАТЧ НАЧАЛСЯ!</b>\n\n🆚 <b>" + esc(t1) + " — "
            + esc(t2) + "</b>\n\nДержим кулаки за команду! 👊")


def load_page_bundle(match_url):
    """Общая загрузка страницы матча для тестовых режимов:
    маркдаун, полный HTML, команды, шапка (дата/время/локация),
    таблица, протокол, состав. Возвращает словарь или None."""
    global OUR_IS_HOME
    init_path_pref()
    md = jina(match_url, must_contain="teams/application")
    if not md:
        print("Страница матча не скачалась")
        return None
    html = jina_full_html(match_url)
    t1, t2 = parse_teams(md)
    print("Команды:", t1, "vs", t2)
    OUR_IS_HOME = OUR_KEY in t1.upper()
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
    # Локация в реплее: страница матча площадку без слова «стадион»
    # не отдаёт — подтягиваем календарь, как это делает боевой матч-день
    if loc == "уточняется":
        try:
            cal = jina(CALENDAR_URL, must_contain=OUR_KEY)
            if cal:
                cal_url, cal_date, cal_time, cal_venue = \
                    find_our_match(cal, datetime.now(MSK).date())
                if cal_venue:
                    loc = cal_venue
                    print("Локация из календаря:", loc)
        except Exception:
            print("Ошибка получения локации из календаря (продолжаем):")
            print(traceback.format_exc())
    time_str = "уточняется"
    if mtime:
        time_str = format(mtime[0], "02d") + ":" + format(mtime[1], "02d")
    standings = standings_with_cache(load_state(), t1, t2)
    proto = jina(match_url + "?active=protocol")
    lineup = our_lineup(md, proto, t1 if OUR_IS_HOME else t2)
    if lineup:
        print("СОСТАВ — найдено", len(lineup), "игроков")
    else:
        print("СОСТАВ — не найден")
    return {"md": md, "html": html, "t1": t1, "t2": t2,
            "mdate": mdate, "mtime": mtime, "time_str": time_str,
            "loc": loc, "standings": standings, "proto": proto,
            "lineup": lineup}


def replay_full():
    """Реплей полного матч-дня на сыгранном матче: все посты боевого
    режима в боевом порядке печатаются в лог (канал не трогаем).
    Данные — реальные, со страницы реплея: шапка, таблица, протокол,
    состав, заявка. Анонс при наличии фото (assets/preview.jpg или
    секрет ANNOUNCE_PHOTO) печатается как «анонс с фото»."""
    b = load_page_bundle(MATCH_URL)
    if not b:
        return
    t1, t2 = b["t1"], b["t2"]
    opp = t2 if OUR_IS_HOME else t1
    # --- 1. АНОНС ---
    standings_text = ""
    if b["standings"]:
        standings_text = standings_block(b["standings"], t1, t2)
    post = announcement(opp, b["mdate"], b["time_str"], b["loc"],
                        standings_text)
    photo = announce_photo()
    if photo:
        print("---- АНОНС (с фото:", photo, ") ----")
    else:
        print("---- АНОНС ----")
    send_with_photo(post, photo)
    time.sleep(3)
    # --- 2. НАПОМИНАНИЕ ЗА ЧАС ---
    print("---- НАПОМИНАНИЕ ЗА ЧАС ----")
    send(hour_reminder(b["time_str"], b["loc"]))
    time.sleep(3)
    # --- 3. СОСТАВ ---
    if b["lineup"]:
        print("---- СОСТАВ ----")
        send_lineup(b["lineup"])
    else:
        print("СОСТАВ не распознан — пост состава пропущен")
    time.sleep(3)
    # --- 4. МАТЧ НАЧАЛСЯ ---
    print("---- МАТЧ НАЧАЛСЯ ----")
    send(started_post_text(t1, t2))
    time.sleep(2)
    # --- 5. СОБЫТИЯ (голы, карточки, автоголы, милстоуны) ---
    events = build_events(b["md"], b["html"], b["proto"], b["lineup"],
                          t1, t2)
    for e in events:
        info = e["player"]
        if e.get("assist"):
            info += " (пас: " + e["assist"] + ")"
        print("СОБЫТИЕ:", e["et"], str(e["minute"]) + "'",
              info, e["score"], "| наши:", e["ours"])
    if pg is None:
        print("postgen.py не найден — события пойдут фолбэк-форматом")
    st = {"seen": [], "last_tpl": None, "last_closer": None,
          "season_stats": {}, "stats_synced_match_urls": []}
    sync_stats_safe(st, match_url=MATCH_URL)
    post_events(events, st, MATCH_URL, do_send=True)
    # --- 6. МАТЧ ЗАВЕРШЁН ---
    # Счёт: из событий. Лайв-лента счёта в строках не содержит, поэтому
    # нулевой или пустой счёт из событий — повод заглянуть в шапку
    # страницы (там он обновляется в реальном времени)
    sc = events[-1]["score"] if events else None
    if not sc or sc == [0, 0]:
        fs = final_score_from_page(b["md"], t1, t2) \
            or html_score(b["html"], t1, t2)
        if fs:
            sc = fs
    if not sc:
        print("Итоговый счёт не определён — итоговый пост пропущен")
        return
    time.sleep(3)
    print("---- МАТЧ ЗАВЕРШЁН ----")
    # Имена в вердикте — наша команда первой (как в боевом финале),
    # иначе реплей называет победителем команду-хозяина
    our_team = t1 if OUR_IS_HOME else t2
    opp_team = t2 if our_team == t1 else t1
    send(final_post_text(sc, our_team, opp_team))
    # Финальный синк: страница заявки уже включает сыгранный матч
    sync_stats_safe(st, force=True, match_url=MATCH_URL)
    print("Трат ключа Jina за реплей:", _KEY_SPENDS["n"])
    print("Трат Firecrawl за реплей:", _FC_SPENDS["n"])


def clear_match_cache(st0):
    """Убрать матч из состояния (сыгран или без даты)."""
    st0.pop("match_url", None)
    st0.pop("match_url_date", None)
    st0.pop("match_mdate", None)
    st0.pop("match_time", None)
    st0.pop("match_venue", None)
    st0.pop("no_match_date", None)
    st0.pop("no_match_ts", None)
    st0.pop("match_pending_ts", None)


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
    # Логика матча по состоянию:
    #   кэш с датой в прошлом  -> чистим, ищем следующий в календаре;
    #   кэш с датой в будущем  -> печатаем матч и ждём день игры;
    #   кэш с датой «сегодня»  -> работаем матч-день;
    #   кэш без даты           -> ненадёжен, перепроверяем календарь.
    # Календарь при поиске качаем не чаще раза в 2 часа (no_match_ts):
    # матч, добавленный на сайте днём, не потеряется до полуночи.
    st0 = load_state()
    match_url = ""
    mdate = mtime = cal_venue = None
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
            print("Настал день матча из состояния:", match_url,
                  "| старт:", (format(mtime[0], "02d") + ":"
                               + format(mtime[1], "02d")) if mtime
                  else "уточняется",
                  "| площадка:", cal_venue or "уточняется")
        else:
            # Кэш без даты — матч ещё не назначен на сайте («Не задано»).
            # Не гоняем календарь и страницы каждые 10 минут: ждём
            # до 2 часов, потом перепроверяем — дата могла появиться.
            ts = st0.get("match_pending_ts", 0)
            if ts and time.time() - ts < 7200:
                print("Матч в кэше без даты — на сайте он ещё не назначен,"
                      " перепроверим через",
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
        match_url, mdate, mtime, cal_venue = find_our_match(cal, now.date())
        if not match_url:
            st0["no_match_date"] = tk
            st0["no_match_ts"] = time.time()
            save_state(st0)
            print("Наш матч на сегодня не найден — выходим")
            print("---- СЫРОЙ КАЛЕНДАРЬ (первые 3000 симв.) ----")
            print(cal[:3000])
            return
        if mdate is None:
            # Даты нет в кэше — проверим её по странице матча ниже
            print("Матч найден, но дата в календаре не распознана —",
                  match_url, "— дата будет проверена по странице матча")
        elif mdate < tk_tuple:
            # Матч датирован прошлым, но не сыгран ('- : -') — вероятен
            # перенос: дату не кэшируем, ждём появления новой на сайте
            st0["match_url"] = match_url
            st0["match_url_date"] = tk
            st0["match_pending_ts"] = time.time()
            st0.pop("no_match_date", None)
            save_state(st0)
            print("Матч с прошедшей датой не сыгран:", match_url, mdate,
                  "— вероятно перенос, перепроверяем через 2 часа")
            return
        elif mdate != tk_tuple:
            # Будущий матч: кэшируем и молчим до дня игры
            st0["match_url"] = match_url
            st0["match_url_date"] = tk
            st0["match_mdate"] = list(mdate)
            if mtime:
                st0["match_time"] = list(mtime)
            if cal_venue:
                st0["match_venue"] = cal_venue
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
            st0.pop("no_match_date", None)
            st0.pop("match_pending_ts", None)
            save_state(st0)
    # Страница матча: до двух попыток — источник иногда отдаёт
    # урезанную версию без шапки, тогда дата не распознаётся.
    # Полный HTML на этом этапе НЕ качаем: он нужен только для
    # карточек и уточнения локации, а без подтверждённой даты бот
    # всё равно выйдет. Экономим попытки и ключ Jina.
    # Маркер 'teams/application': без него имена команд всё равно
    # не извлечь, так что такой ответ бесполезен.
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
        if OUR_KEY not in t1.upper() and OUR_KEY not in t2.upper():
            print("Это не наш матч:", t1, t2)
            return
        OUR_IS_HOME = OUR_KEY in t1.upper()
        print("Команды:", t1, "vs", t2, "| Мы хозяева:", OUR_IS_HOME)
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
    # Дату должны знать точно: без неё — ни анонса, ни постов
    eff_date = mdate or page_date
    if eff_date is None:
        print("Дату матча определить не удалось — выходим без постов")
        # Матч есть, но дата ещё не назначена: запоминаем, чтобы не
        # качать календарь и страницы каждые 10 минут. Дата появится —
        # перепроверка произойдёт не позже чем через 2 часа.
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

    # Дата подтверждена как «сегодня»: теперь качаем полный HTML —
    # он нужен для лайв-ленты, карточек и уточнения локации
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

    # Локация: сначала из календаря ('Манеж Физра'),
    # потом со страницы матча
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
    lineup = our_lineup(md, proto, t1 if OUR_IS_HOME else t2)

    st = load_state()
    if st.get("match_date") != tk:
        # Ежедневный сброс: статистику и кэш матча сохраняем
        old = {k: st[k] for k in STATS_KEYS if k in st}
        old.update({k: st[k] for k in ("match_url", "match_url_date",
                                       "match_mdate", "match_time",
                                       "match_venue",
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
    save_state(st)

    # Синк сезонной статистики: раз в сутки, со страницы заявки
    sync_stats_safe(st, match_url=match_url)

    if st.get("final"):
        print("Матч уже закрыт в состоянии — выходим")
        return

    # Окна. Если время матча известно: анонс — с 11:00 (для утренних
    # матчей — от T-20), состав — с T-20, старт и итог — по шапке.
    # Если время неизвестно: анонс и состав — с 11:00 до конца дня,
    # «МАТЧ НАЧАЛСЯ» — по первому событию, итог — не раньше, чем через
    # 85 минут после первого события (защита от преждевременного
    # «МАТЧ ЗАВЕРШЁН»).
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
        post = announcement(t2 if OUR_IS_HOME else t1,
                            eff_date, TIME_STR, LOCATION, standings_text)
        print("---- АНОНС ----")
        send_with_photo(post, announce_photo())
        st["announced"] = tk
        save_state(st)
    # Напоминание за час: уходит в первый прогон от старта до T-62,5 —
    # работает даже при редких прогонах планировщика. Если локация ещё
    # не распозналась — откладываем до следующего прогона; последний
    # шанс (за 51 минуту и позже) — шлём с пометкой «уточняется».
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

    # Живой цикл матч-дня: до окна матча выходим как раньше —
    # крон вернётся через 10 минут. С момента T-20 (или 11:00 при
    # неизвестном времени) бот не выходит из прогона: раз в минуту
    # перечитывает страницы матча и постит новые события. После старта
    # цикл НЕ закрывается на tend — он ждёт подтверждения финала,
    # поэтому редкий крон и кэш Jina больше не откладывают итоговый
    # пост на вечер. Параллельные крон-прогоны стоят в очереди
    # (concurrency group) и после завершения цикла увидят final=True
    # и выйдут без дублей.
    iter_n = 0
    loop_deadline = now + timedelta(minutes=LIVE_LOOP_LIMIT_MIN)
    prev_sig = None
    stale_rounds = 0
    force_bypass = False
    while True:
        now = datetime.now(MSK)
        print("Живой цикл: итерация,", now.strftime("%H:%M"))
        win_now = win_start <= now < ann_until

        # Состав: перечитываем протокол — списки появляются не сразу
        if win_now and st.get("lineup") != tk:
            nlineup = our_lineup(md, proto, t1 if OUR_IS_HOME else t2)
            if nlineup:
                lineup = nlineup
                print("СОСТАВ — найдено", len(lineup), "игроков")
        if st.get("lineup") != tk and lineup:
            send_lineup(lineup)
            st["lineup"] = tk
            save_state(st)

        # Сборка событий: приоритет — живая лента HTML, протокол — фолбэк
        events = build_events(md, html, proto, lineup, t1, t2)

        # «МАТЧ НАЧАЛСЯ»: при известном времени — ровно в старт матча
        # по шапке (окно t0..tend), даже если событий в протоколе ещё нет.
        # Если время неизвестно — по первому событию, как раньше.
        start_ok = (t0 <= now < tend) if time_known else bool(events)
        if start_ok and st.get("started") != tk:
            st["started"] = tk
            if events and not st.get("first_ts"):
                st["first_ts"] = time.time()
            save_state(st)
            send(started_post_text(t1, t2))

        # Публикация: постген с фолбэком в единый фолбэк-формат
        post_events(events, st, match_url)
        if events:
            st["score"] = events[-1]["score"]
        save_state(st)

        if st.get("final"):
            return

        # Итог: если время известно — после старта+75 минут;
        # если нет — не раньше, чем через 85 минут после первого события.
        # Счёт: из событий, а если событий не было или счёт пустой —
        # фолбэк из шапки страницы (защита от ложного '0:0' на лайве).
        # Двухитерационное подтверждение: лента ОЛЛФ иногда дозаписывается
        # с лагом. Первая итерация после конца игрового времени
        # запоминает счёт-кандидат; финал уходит, когда счёт на следующей
        # итерации (через минуту) совпал с кандидатом, либо не позднее
        # чем через 60 минут после первого кандидата.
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
                        cur = list(page_sc)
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
                        sc = st["score"]
                        our_team = t1 if OUR_IS_HOME else t2
                        opp_team = t2 if our_team == t1 else t1
                        send(final_post_text(sc, our_team, opp_team))
                        # Финальный синк: заявка включает сыгранный матч
                        sync_stats_safe(st, force=True,
                                        match_url=match_url)
                        print("Трат ключа Jina за прогон:",
                              _KEY_SPENDS["n"])
                        print("Трат Firecrawl за прогон:",
                              _FC_SPENDS["n"])
                        return
                else:
                    print("Финал отложен: счёт не определён — ждём минуту")

        # Страховки цикла: не крутимся вечно
        if now > end_of_day:
            print("День кончился без финала — выходим из живого цикла")
            return
        if st.get("started") and now > loop_deadline:
            print("Живой цикл исчерпал", LIVE_LOOP_LIMIT_MIN,
                  "минут — финал добьют следующие прогоны"
                  " (кандидат счёта сохранён в состоянии)")
            return
        # Вне окна матч-дня выходим только пока матч не начался.
        # После старта крутимся до подтверждения финала — не зависим
        # от редких крон-прогонов (фикс отложенного на вечер итога)
        if not win_now and not st.get("started"):
            return
        # Пауза минуту и перечитываем страницы матча.
        # Защита от кэша Jina: если протокол и HTML не менялись
        # три итерации подряд — следующая перечитка с уникальным
        # nonce мимо кэша (иначе живая лента замирает на старом
        # снимке страницы, как случилось в матч-дне 20.12)
        time.sleep(LIVE_POLL_SEC)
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
        # Реплей — отдельная ветка: он не должен запускать боевой
        # матч-день по календарю. test_log и prod идут через main().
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
