import json
import base64
import os
import sqlite3
import threading
import time
import urllib.request
from pathlib import Path
from contextlib import contextmanager
from flask import Flask, request
from avito_search import search_real_avito
from filters import quick_filter, assess
from vision import analyze
from query import variants, category_for, identify

app = Flask(__name__)
DB_PATH = os.getenv("DB_PATH", str(Path(__file__).with_name("searchschmot.sqlite3")))
ADMIN = str(os.getenv("ADMIN_ID", ""))
CATEGORIES = ("Обувь", "Штаны", "Верх")

@contextmanager
def db():
    c = sqlite3.connect(DB_PATH, timeout=15)
    try:
        c.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        with c:
            yield c
    finally:
        c.close()

def load(uid):
    with db() as c:
        row = c.execute("SELECT data FROM users WHERE id=?", (uid,)).fetchone()
    defaults = dict(free=5, sizes={}, color="", mode="delivery", city="", state="",
                    seller_mode="personal_used", original_mode=True, favorites={}, last_items={},
                    min_price=None, max_price=None, flow=False, pending_query="")
    if row:
        defaults.update(json.loads(row[0]))
    # Older versions stored favorites as IDs only. Keep recoverable cards.
    if isinstance(defaults["favorites"], list):
        old = defaults["favorites"]
        pool = defaults.get("last_items") or []
        if isinstance(pool, dict):
            pool = pool.values()
        defaults["favorites"] = {str(i["id"]): i for i in pool if str(i["id"]) in map(str, old)}
    if isinstance(defaults["last_items"], list):
        defaults["last_items"] = {str(i["id"]): i for i in defaults["last_items"]}
    return defaults

def save(uid, data):
    with db() as c:
        c.execute("INSERT OR REPLACE INTO users VALUES (?,?)", (uid, json.dumps(data, ensure_ascii=False)))

def api(method, payload):
    token = os.environ["BOT_TOKEN"]
    req = urllib.request.Request("https://api.telegram.org/bot" + token + "/" + method,
        data=json.dumps(payload, ensure_ascii=False).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=40) as r:
        result = json.load(r)
    if not result.get("ok"):
        raise RuntimeError("Telegram API error")
    return result["result"]

HOME = [("🔎 Поиск", "search"), ("🎛 Фильтры", "filters"), ("❤️ Избранное", "favorites")]
MENU = [("📏 Размеры", "sizes"), ("🎨 Цвет", "color"), ("💰 Цена", "price"),
        ("👤 Продавцы", "sellers"), ("✨ Оригинал", "original"), ("🚚 Получение", "mode"),
        ("💳 Баланс", "balance"), ("⬅️ Меню", "menu")]

def send(uid, text, buttons=None):
    payload = dict(chat_id=uid, text=text[:4000])
    if buttons:
        payload["reply_markup"] = {"inline_keyboard": [
            [{"text": label, ("url" if value.startswith("https://") else "callback_data"): value}]
            for label, value in buttons]}
    api("sendMessage", payload)

def card(uid, item):
    ai = item.get("analysis") or {}
    seller = {"private": "Личная продажа", "secondhand": "Секонд-хенд",
              "mass_copy": "Признаки массовой продажи копий", "unknown": "Не определён"}.get(ai.get("seller_type"), "Не определён")
    reasons = ai.get("authenticity_reasons") or []
    seller_reasons = ai.get("seller_reasons") or []
    problems = ai.get("problems") or []
    def short(values):
        return "; ".join(str(v) for v in values[:3])[:350] if isinstance(values, list) else ""
    rating = item.get("rating")
    rating_text = f"⭐ {rating} · {item.get('reviews') or 0} отзывов" if rating else "⭐ Рейтинг неизвестен"
    original = "Есть признаки оригинальности" if ai.get("authenticity") == "positive_signs" else "Подлинность не установлена"
    text = (f"{item['name']} — {item.get('price') or '—'} ₽\n"
        f"📏 {item.get('size') or '—'} {'✓' if item.get('size') else ''}\n"
        f"🎨 {ai.get('color') or item.get('color') or '—'} {'✓' if ai.get('color') or item.get('color') else ''}\n"
        f"👤 {seller}\n{original}\n"
        f"Почему: {short(reasons) or 'Недостаточно данных'}\n"
        f"Продавец: {short(seller_reasons) or 'Недостаточно данных'}\n"
        f"Проблемы: {short(problems) or 'Нет сведений'}\n"
        f"{rating_text}\n"
        "ИИ может ошибаться. Подлинность не гарантирована.\n"
        f"Отзывы: {ai.get('review_summary') or 'Тексты отзывов недоступны'}")
    buttons = [("❤️ В избранное / убрать", "fav:" + str(item["id"])),
               ("📋 Полный отчёт", "report:" + str(item["id"]))]
    url = item.get("url") or ""
    from urllib.parse import urlparse
    parsed = urlparse(url)
    if parsed.scheme == "https" and parsed.hostname in ("avito.ru", "www.avito.ru") and not parsed.path.startswith("/rossiya"):
        buttons.append(("Открыть на Авито", url))
    photo = item.get("photo_url")
    if photo and photo.startswith("https://") and len(text) <= 1024:
        keyboard = {"inline_keyboard": [
            [{"text": label, ("url" if value.startswith("https://") else "callback_data"): value}]
            for label, value in buttons]}
        try:
            api("sendPhoto", dict(chat_id=uid, photo=photo, caption=text, reply_markup=keyboard))
            return
        except Exception:
            pass  # Telegram may be unable to fetch the image.
    send(uid, text, buttons)

def report(uid, item):
    ai = item.get("analysis") or {}
    def lines(key):
        value = ai.get(key)
        return "\n".join("• " + str(x)[:400] for x in value[:12]) if isinstance(value, list) and value else "Нет данных"
    reviews = item.get("source_reviews") or []
    if isinstance(reviews, list):
        review_text = "\n".join(str(x)[:400] for x in reviews[:5]) or "Тексты недоступны"
    else:
        review_text = "Тексты недоступны"
    send(uid, f"Отчёт · {item['name']}\n\n"
         f"Признаки оригинальности\n{lines('authenticity_report')}\n\n"
         f"Краткая оценка\n{lines('authenticity_reasons')}\n\n"
         f"Тип продавца\n{lines('seller_reasons')}\n\n"
         f"Проблемы\n{lines('problems')}\n\n"
         f"Отзывы\n{ai.get('review_summary') or ''}\n{review_text}\n\n"
         "Оценка по доступным данным. Подлинность не гарантирована.", [("⬅️ Меню", "menu")])

def perform_search(uid, d, query, category):
    admin = bool(ADMIN) and str(uid) == ADMIN
    if not admin and d["free"] <= 0:
        send(uid, "Бесплатные поиски закончились.", HOME)
        return
    send(uid, "Ищу и проверяю объявления…")
    queries = variants(query)
    # Prefer the model's bilingual names when available; keep the user's query.
    if os.getenv("VISION_CHAT_URL"):
        translated, err = identify(query)
        if not err:
            import re
            other = "query_en" if re.search(r"[А-Яа-яЁё]", query) else "query_ru"
            candidate = str(translated.get(other) or "").strip()
            if candidate and len(candidate) <= 160:
                queries = list(dict.fromkeys([query, candidate]))[:2]
    items, seen, errors = [], set(), 0
    for term in queries[:2]:
        results, error = search_real_avito(term, limit=20, size=d["sizes"].get(category, ""))
        if error:
            errors += 1
            continue
        for item in results:
            ident = str(item.get("id"))
            if ident not in seen:
                seen.add(ident)
                items.append(item)
    found, failures = [], {}
    for item in items:
        if not quick_filter(item, d, category):
            continue
        ai, err = analyze(item)
        if err:
            failures[err] = failures.get(err, 0) + 1
            continue
        ok, reason = assess(item, d, category, ai)
        if ok:
            item["analysis"] = ai
            found.append(item)
            if len(found) == 5:
                break
        else:
            failures[reason] = failures.get(reason, 0) + 1
    if found:
        d["last_items"] = {str(i["id"]): i for i in found}
        if not admin:
            d["free"] -= 1
        for item in found:
            card(uid, item)
        send(uid, "Подборка готова.", HOME)
    else:
        if any("ИИ" in k for k in failures):
            msg = "ИИ не настроен или недоступен."
        elif errors == len(queries):
            msg = "Источник недоступен."
        else:
            msg = "Подходящих объявлений нет."
        send(uid, msg + " Фильтры сохранены. Можно изменить размер, цвет или цену.", MENU)

def begin_query(uid, d, query):
    category = category_for(query)
    if category:
        d["state"] = ""
        perform_search(uid, d, query, category)
    else:
        d["pending_query"] = query
        d["state"] = "category"
        send(uid, "К какой категории относится вещь?", [(c, "category:" + str(n)) for n, c in enumerate(CATEGORIES)])

def photo_data(file_id):
    info = api("getFile", {"file_id": file_id})
    token = os.environ["BOT_TOKEN"]
    path = info["file_path"]
    with urllib.request.urlopen(f"https://api.telegram.org/file/bot{token}/{path}", timeout=30) as r:
        data = r.read(8 * 1024 * 1024 + 1)
        mime = r.headers.get("Content-Type", "image/jpeg").split(";")[0]
    if len(data) > 8 * 1024 * 1024 or not mime.startswith("image/"):
        raise ValueError("Invalid image")
    return "data:" + mime + ";base64," + base64.b64encode(data).decode()

def handle_photo(uid, photo, caption=""):
    d = load(uid)
    if d.get("state") not in ("query", "photo"):
        send(uid, "Сначала нажми «Поиск».", HOME)
        return
    try:
        image = photo_data(photo[-1]["file_id"])
        result, err = identify(caption or "", image)
    except Exception:
        result, err = {}, "Не удалось прочитать фото"
    if err:
        send(uid, err + ". Можно ввести название текстом.")
        d["state"] = "query"
    else:
        query = str(result.get("query_ru") or result.get("query_en") or "").strip()
        if query:
            begin_query(uid, d, query)
        else:
            d["state"] = "query"
            send(uid, "Не удалось определить модель. Напиши название вещи.")
    save(uid, d)

def handle(uid, value, callback=False):
    d = load(uid)
    admin = bool(ADMIN) and str(uid) == ADMIN
    if value in ("/start", "menu"):
        d["state"] = ""
        d["flow"] = False
        send(uid, "SearchSchmot помогает искать одежду и кроссовки на Авито. "
             "Настрой фильтры по желанию или сразу начни поиск. "
             "Оценка оригинальности носит рекомендательный характер.", HOME)
    elif value == "filters":
        d["state"], d["flow"] = "", False
        send(uid, "Фильтры необязательны. Настройки сохраняются до сброса.", MENU)
    elif value in ("/help", "help"):
        send(uid, "Настрой фильтры, затем нажми «Поиск». Параметры сохраняются до сброса.", MENU)
    elif value in ("balance", "/balance"):
        send(uid, "Поиски: " + ("безлимит" if admin else str(d["free"])), MENU)
    elif value in ("sizes", "/sizes"):
        buttons = [(f"{c} · {d['sizes'].get(c, '—')}", "size:" + str(n)) for n, c in enumerate(CATEGORIES)]
        send(uid, "Размеры по категориям", buttons)
    elif value.startswith("size:"):
        c = CATEGORIES[int(value.split(":")[1])]
        send(uid, f"{c} · введи размер или «сброс»", [("Сбросить", "clear:" + str(CATEGORIES.index(c)))])
        d["state"] = "size:" + c
    elif value.startswith("clear:"):
        d["sizes"].pop(CATEGORIES[int(value.split(":")[1])], None)
        d["state"] = ""
        send(uid, "Размер сброшен.", MENU)
    elif value == "color":
        d["state"] = "color"
        send(uid, f"Цвет: {d['color'] or 'любой'}. Введи цвет или «сброс».")
    elif value == "price":
        d["state"] = "price"
        send(uid, "Введи диапазон в рублях, например 3000-9000, или «сброс».")
    elif value == "sellers":
        send(uid, "Тип продавца", [("Личные и секонд-хенд", "seller:personal_used"), ("Личные вещи", "seller:private"), ("Секонд-хенд", "seller:secondhand"),
             ("Массовые копии", "seller:mass_copy"), ("Все", "seller:all")])
    elif value.startswith("seller:"):
        mode = value.split(":")[1]
        if mode in ("private", "secondhand", "personal_used", "mass_copy", "all"):
            d["seller_mode"] = mode
            # Copy-only browsing is incompatible with the original-only filter.
            if mode == "mass_copy":
                d["original_mode"] = False
        if d.get("flow"):
            send(uid, "Учитывать признаки оригинальности?", [("Да", "orig:yes"), ("Нет", "orig:no")])
        else:
            send(uid, "Тип продавца сохранён.", MENU)
    elif value in ("orig:yes", "orig:no"):
        d["original_mode"] = value == "orig:yes"
        if d.get("flow"):
            d["flow"], d["state"] = False, "query"
            send(uid, "Напиши название вещи на русском или английском. "
                 "Можно прислать фото с подписью.", [("📷 Поиск по фото", "photo")])
        else:
            send(uid, "Настройка сохранена.", MENU)
    elif value == "original":
        send(uid, "Учитывать признаки оригинальности?", [("Да", "orig:yes"), ("Нет", "orig:no")])
    elif value == "mode":
        send(uid, "Получение", [("Доставка", "delivery"), ("Личная встреча", "meeting")])
    elif value == "delivery":
        d["mode"], d["state"] = "delivery", ""
        send(uid, "Выбрана доставка.", MENU)
    elif value == "meeting":
        d["state"] = "city"
        send(uid, "Введи город встречи.")
    elif value in ("favorites", "/favorites"):
        if not d["favorites"]:
            send(uid, "Избранное пусто.", MENU)
        for item in d["favorites"].values():
            card(uid, item)
    elif value.startswith("fav:"):
        ident = value[4:]
        if ident in d["favorites"]:
            del d["favorites"][ident]
            send(uid, "Удалено из избранного.")
        else:
            item = d["last_items"].get(ident)
            if item:
                d["favorites"][ident] = item
                send(uid, "Добавлено в избранное.")
            else:
                send(uid, "Карточка устарела. Повтори поиск.")
    elif value.startswith("report:"):
        ident = value[7:]
        item = d["last_items"].get(ident) or d["favorites"].get(ident)
        if item:
            report(uid, item)
        else:
            send(uid, "Отчёт устарел. Повтори поиск.", HOME)
    elif value in ("search", "/search"):
        d["flow"], d["state"] = True, ""
        send(uid, "Каких продавцов показывать?", [("Личные и секонд-хенд", "seller:personal_used"),
             ("Личные вещи", "seller:private"), ("Секонд-хенд", "seller:secondhand"),
             ("Все", "seller:all")])
    elif value == "photo":
        d["state"] = "photo"
        send(uid, "Пришли фото вещи. Можно добавить название в подписи.")
    elif value.startswith("category:"):
        category = CATEGORIES[int(value.split(":")[1])]
        query = d.get("pending_query", "")
        d["state"], d["pending_query"] = "", ""
        if query:
            perform_search(uid, d, query, category)
        else:
            d["state"] = "query"
            send(uid, "Напиши название вещи.")
    elif not callback and d["state"]:
        state, d["state"] = d["state"], ""
        if state.startswith("size:"):
            c = state[5:]
            if value.casefold().strip() == "сброс":
                d["sizes"].pop(c, None)
            else:
                d["sizes"][c] = value.strip().upper()
            send(uid, "Размер сохранён.", MENU)
        elif state == "color":
            d["color"] = "" if value.casefold().strip() in ("сброс", "любой") else value.strip()
            send(uid, "Цвет сохранён.", MENU)
        elif state == "price":
            import re
            if value.casefold().strip() == "сброс":
                d["min_price"], d["max_price"] = None, None
                send(uid, "Цена сброшена.", MENU)
            else:
                match = re.fullmatch(r"\s*(\d+)\s*[-–—]\s*(\d+)\s*", value)
                if not match or int(match[1]) > int(match[2]):
                    d["state"] = "price"
                    send(uid, "Введи диапазон, например 3000-9000.")
                else:
                    d["min_price"], d["max_price"] = int(match[1]), int(match[2])
                    send(uid, "Цена сохранена.", MENU)
        elif state == "city":
            d["mode"], d["city"] = "meeting", value.strip()
            send(uid, "Город сохранён.", MENU)
        elif state in ("query", "photo"):
            begin_query(uid, d, value)
    else:
        send(uid, "Выбери действие.", MENU)
    save(uid, d)

def process(update):
    try:
        if "callback_query" in update:
            q = update["callback_query"]
            api("answerCallbackQuery", {"callback_query_id": q["id"]})
            handle(q["from"]["id"], q.get("data", ""), True)
        elif "message" in update and "photo" in update["message"]:
            msg = update["message"]
            handle_photo(msg["from"]["id"], msg["photo"], msg.get("caption", ""))
        elif "message" in update and "text" in update["message"]:
            msg = update["message"]
            handle(msg["from"]["id"], msg["text"])
    except Exception as e:
        print("Update failed:", type(e).__name__, flush=True)

@app.route("/webhook", methods=["POST"])
def webhook():
    secret = os.getenv("WEBHOOK_SECRET", "")
    if not secret or request.headers.get("X-Telegram-Bot-Api-Secret-Token") != secret:
        return "Forbidden", 403
    threading.Thread(target=process, args=(request.get_json(silent=True) or {},), daemon=True).start()
    return "ok"

@app.route("/")
def index():
    return "SearchSchmot running"

if __name__ == "__main__":
    offset = 0
    while True:
        try:
            for update in api("getUpdates", {"offset": offset, "timeout": 25}):
                offset = update["update_id"] + 1
                process(update)
        except Exception:
            time.sleep(3)
