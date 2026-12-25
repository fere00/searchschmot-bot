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
from ai_check import analyze, identify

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
    defaults = dict(free=5, sizes={}, color="", mode="any", mode_explicit=False, city="", state="",
                    seller_mode="all", original_mode=False, favorites={}, last_items={},
                    min_price=None, max_price=None, flow=False, pending_query="")
    if row:
        defaults.update(json.loads(row[0]))
    # Earlier versions enabled delivery automatically.
    if not defaults.get("mode_explicit"):
        defaults["mode"] = "any"
    # Older versions stored favorites as IDs only. Keep recoverable cards.
    if isinstance(defaults["favorites"], list):
        old = defaults["favorites"]
        pool = defaults.get("last_items") or []
        if isinstance(pool, dict):
            pool = pool.values()
        defaults["favorites"] = {str(i["id"]): i for i in pool if str(i["id"]) in map(str, old)}
    if isinstance(defaults["last_items"], list):
        defaults["last_items"] = {str(i["id"]): i for i in defaults["last_items"]}
    legacy_modes = {"nopal": "personal_used", "private": "private", "pal": "mass_copy"}
    defaults["seller_mode"] = legacy_modes.get(defaults.get("seller_mode"), defaults.get("seller_mode"))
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

HOME = [("🔎 Поиск", "search"), ("🎛 Фильтры", "filters"), ("❤️ Избранное", "favorites"),
        ("💳 Баланс", "balance")]
MENU = [("📏 Размеры", "sizes"), ("🎨 Цвет", "color"), ("💰 Цена", "price"),
        ("👤 Продавцы", "sellers"), ("✨ Оригинал", "original"), ("🚚 Получение", "mode"),
        ("♻️ Сбросить фильтр", "reset_menu"), ("🔄 Сбросить всё", "reset_filters"), ("⬅️ Меню", "menu")]

RESET = [("📏 Все размеры", "reset:sizes"), ("🎨 Цвет", "reset:color"),
         ("💰 Цена", "reset:price"), ("👤 Продавцы", "reset:sellers"),
         ("🛡️ Оригинальность", "reset:original"), ("🚚 Получение", "reset:mode"),
         ("⬅️ Фильтры", "filters")]

def send(uid, text, buttons=None, parse_mode=None):
    payload = dict(chat_id=uid, text=text[:4000])
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if buttons:
        payload["reply_markup"] = {"inline_keyboard": [
            [{"text": label, ("url" if value.startswith("https://") else "callback_data"): value}]
            for label, value in buttons]}
    api("sendMessage", payload)

def card(uid, item):
    from html import escape
    ai = item.get("analysis") or {}
    seller = {"private": "Личная продажа", "secondhand": "Сешка",
              "mass_copy": "Признаки пальшопа", "unknown": "Не определён"}.get(ai.get("seller_type"), "Не определён")
    reasons = ai.get("authenticity_reasons") or []
    seller_reasons = ai.get("seller_reasons") or []
    problems = ai.get("problems") or []
    def short(values):
        return "; ".join(str(v) for v in values[:3])[:350] if isinstance(values, list) else ""
    rating = item.get("rating")
    rating_text = f"⭐ {rating} · {item.get('reviews') or 0} отзывов" if rating else "⭐ Рейтинг неизвестен"
    original = {"positive_signs": "🛡️ Есть признаки оригинальности",
                "copy_signs": "🛡️ Есть признаки копии"}.get(ai.get("authenticity"), "🛡️ Подлинность не установлена")
    def esc(value):
        return escape(str(value))
    def quote(value):
        return "<blockquote>" + esc(value) + "</blockquote>"
    text = (f"<b>{esc(str(item['name'])[:200])} — {esc(item.get('price') or '—')} ₽</b>\n"
        f"📏 {esc(item.get('size') or '—')} {'✓' if item.get('size') else ''}\n"
        f"🎨 {esc(ai.get('color') or item.get('color') or '—')} {'✓' if ai.get('color') or item.get('color') else ''}\n"
        f"{original}\n"
        f"{quote((item.get('description') or 'Описание отсутствует')[:300])}\n"
        f"👤 {esc(seller)} · {esc(rating_text)}\n"
        f"{quote('Принцип оценки: ' + (short(reasons) or 'Недостаточно данных'))}\n"
        f"{quote('Продавец: ' + (short(seller_reasons) or 'Недостаточно данных'))}\n"
        f"{quote('Проблемы: ' + (short(problems) or 'Нет сведений'))}\n"
        f"Отзывы: {esc(str(ai.get('review_summary') or 'Тексты отзывов недоступны')[:400])}\n"
        f"{quote('ИИ может ошибаться. Подлинность не гарантирована.')}")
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
            api("sendPhoto", dict(chat_id=uid, photo=photo, caption=text, parse_mode="HTML", reply_markup=keyboard))
            return
        except Exception:
            pass  # Telegram may be unable to fetch the image.
    send(uid, text, buttons, parse_mode="HTML")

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
    from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError
    admin = bool(ADMIN) and str(uid) == ADMIN
    if not admin and d["free"] <= 0:
        send(uid, "Бесплатные поиски закончились.", HOME)
        return
    send(uid, "Ищу объявления на Авито. Источнику иногда нужно до 3 минут…")
    items, errors = [], []
    # Search the original query first. Try its alternative only if empty.
    for term in variants(query)[:2]:
        results, error = search_real_avito(term, limit=20, size=d["sizes"].get(category, ""))
        if error:
            errors.append(error)
            break  # Do not start another paid run when the source failed.
        if results:
            items = results
            break
    if not items:
        app.logger.warning("Avito source failure: %s", errors)
        send(uid, ("Не удалось получить объявления от источника. " + errors[0] +
                   ". Попробуй позже.") if errors else "По запросу ничего не найдено.", HOME)
        return
    candidates = [i for i in items if quick_filter(i, d, category)]
    needs_ai = bool(d.get("original_mode") or d.get("color") or d.get("seller_mode") != "all")
    found, failures = [], []
    if not needs_ai:
        # Basic results are available immediately. Full analysis runs on request.
        for item in candidates[:5]:
            if assess(item, d, category, {})[0]:
                found.append(item)
    elif candidates:
        send(uid, "Проверяю подходящие объявления. Это может занять до минуты.")
        pool = ThreadPoolExecutor(max_workers=4)
        futures = {pool.submit(analyze, item): item for item in candidates[:20]}
        try:
            for future in as_completed(futures, timeout=90):
                try:
                    ai, error = future.result()
                except Exception:
                    failures.append("Ошибка ИИ")
                    continue
                if error:
                    failures.append(error)
                    continue
                item = futures[future]
                ok, reason = assess(item, d, category, ai)
                if ok:
                    item["analysis"] = ai
                    found.append(item)
                    if len(found) == 5:
                        break
                else:
                    failures.append(reason)
        except TimeoutError:
            failures.append("Время проверки истекло")
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
    app.logger.warning("Search candidates=%s shown=%s failures=%s", len(candidates), len(found), failures)
    if found:
        if any(item.get("partial") for item in found):
            send(uid, "Источник завершился по времени. Показываю собранные объявления.")
        # Searches can take minutes. Preserve settings edited while one runs.
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT data FROM users WHERE id=?", (uid,)).fetchone()
            latest = json.loads(row[0]) if row else d.copy()
            latest["last_items"] = {str(i["id"]): i for i in found}
            if not admin:
                latest["free"] = max(0, latest.get("free", 0) - 1)
            c.execute("INSERT OR REPLACE INTO users VALUES (?,?)", (uid, json.dumps(latest, ensure_ascii=False)))
        for item in found:
            card(uid, item)
        send(uid, "Подборка готова.", HOME)
    else:
        from collections import Counter
        counts = Counter(failures)
        labels = {"size": "размер не совпал или не указан", "color": "цвет не подтверждён",
                  "seller": "тип продавца не подтверждён", "copy": "признаки копии",
                  "original_unknown": "оригинальность не установлена", "basic": "цена или получение"}
        reasons = [f"{labels.get(k, k)} — {v}" for k, v in counts.most_common(5)]
        if len(candidates) < len(items):
            reasons.append(f"Не прошли базовые фильтры — {len(items) - len(candidates)}")
        send(uid, "Среди проверенных карточек совпадений нет.\n" +
             ("Причины: " + "; ".join(reasons) if reasons else "Недостаточно данных для проверки.") +
             "\nНастройки можно изменить в фильтрах.", MENU)

def begin_query(uid, d, query):
    category = category_for(query)
    if category:
        d["state"] = ""
        save(uid, d)
        perform_search(uid, d, query, category)
    else:
        d["pending_query"] = query
        d["state"] = "category"
        save(uid, d)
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
            return
        else:
            d["state"] = "query"
            send(uid, "Не удалось определить модель. Напиши название вещи.")
    save(uid, d)

def handle(uid, value, callback=False):
    d = load(uid)
    admin = bool(ADMIN) and str(uid) == ADMIN
    value = {"/filters": "filters", "/color": "color", "/price": "price",
             "/sellers": "sellers", "/original": "original", "/mode": "mode"}.get(value, value)
    if value == "/cancel":
        d["state"], d["flow"], d["pending_query"] = "", False, ""
        save(uid, d)
        send(uid, "Действие отменено. Фильтры сохранены.", HOME)
        return
    if value in ("/start", "menu"):
        d["state"] = ""
        d["flow"] = False
        send(uid, "SearchSchmot помогает искать одежду и кроссовки на Авито. "
             "Настрой фильтры по желанию или сразу начни поиск. "
             "Оценка оригинальности носит рекомендательный характер.", HOME)
    elif value == "filters":
        d["state"], d["flow"] = "", False
        send(uid, "Фильтры необязательны. Настройки сохраняются до сброса.", MENU)
    elif value == "reset_menu":
        d["state"], d["flow"] = "", False
        send(uid, "Какой фильтр сбросить?", RESET)
    elif value.startswith("reset:"):
        key = value.split(":", 1)[1]
        if key == "sizes":
            buttons = [(c, "clear:" + str(n)) for n, c in enumerate(CATEGORIES)]
            send(uid, "Выбери размер по категории для сброса.", buttons + [("⬅️ Назад", "reset_menu")])
            d["state"] = ""
        elif key in ("color", "price", "sellers", "original", "mode"):
            if key == "color":
                d["color"] = ""
            elif key == "price":
                d["min_price"], d["max_price"] = None, None
            elif key == "sellers":
                d["seller_mode"] = "all"
            elif key == "original":
                d["original_mode"] = False
            elif key == "mode":
                d["mode"], d["mode_explicit"], d["city"] = "any", True, ""
            d["state"], d["flow"] = "", False
            save(uid, d)
            send(uid, "Фильтр сброшен. Остальные настройки сохранены.", MENU)
    elif value in ("reset_filters", "/resetfilters"):
        d.update(sizes={}, color="", min_price=None, max_price=None, seller_mode="all",
                 original_mode=False, mode="any", mode_explicit=True, city="", state="", flow=False)
        save(uid, d)
        send(uid, "Фильтры сброшены. Избранное и баланс сохранены.", HOME)
        return
    elif value in ("/help", "help"):
        send(uid, "Нажми «Поиск» и введи название. Фильтры сохраняются между поисками. "
             "Изменить или сбросить их можно в разделе «Фильтры». /privacy — данные.", HOME)
    elif value == "/privacy":
        send(uid, "Бот хранит ID Telegram, настройки, избранное и баланс. "
             "Поисковая фраза передаётся Apify. Для ИИ-проверки данные объявления и доступные фото "
             "передаются Gemini. При поиске по фото фото отправляется Gemini для распознавания.", HOME)
    elif value == "/myid":
        send(uid, f"Твой ID: {uid}")
    elif value.startswith("/add_balance") and admin:
        try:
            _, target, amount = value.split()
            target, amount = int(target), int(amount)
            if target <= 0 or amount <= 0:
                raise ValueError()
            other = load(target)
            other["free"] += amount
            save(target, other)
            send(uid, "Баланс пополнен.")
        except ValueError:
            send(uid, "Формат: /add_balance <user_id> <amount>")
    elif value in ("/buy", "buy"):
        send(uid, "Для пополнения напиши администратору.", MENU)
    elif value in ("balance", "/balance"):
        d["state"], d["flow"] = "", False
        send(uid, "Поиски: " + ("безлимит" if admin else str(d["free"])), HOME)
    elif value in ("sizes", "/sizes"):
        d["state"], d["flow"] = "", False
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
        d["state"], d["flow"] = "color", False
        send(uid, f"Цвет: {d['color'] or 'любой'}. Введи цвет или «сброс».")
    elif value == "price":
        d["state"], d["flow"] = "price", False
        send(uid, "Введи диапазон в рублях, например 3000-9000, или «сброс».")
    elif value == "sellers":
        d["state"], d["flow"] = "", False
        send(uid, "Тип продавца сохранится для следующих поисков.", [("Личные + сешка", "seller:personal_used"),
             ("Личные вещи", "seller:private"), ("Сешка", "seller:secondhand"),
             ("Пальшопы", "seller:mass_copy"), ("Все", "seller:all")])
    elif value.startswith("seller:"):
        d["state"] = ""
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
        d["state"] = ""
        d["original_mode"] = value == "orig:yes"
        if d["original_mode"] and d.get("seller_mode") == "mass_copy":
            d["seller_mode"] = "all"
            send(uid, "Для проверки оригинальности фильтр «Пальшопы» сброшен.")
        if d.get("flow"):
            d["flow"], d["state"] = False, "query"
            send(uid, "Напиши название вещи на русском или английском. "
                 "Можно прислать фото с подписью.", [("📷 Поиск по фото", "photo")])
        else:
            send(uid, "Настройка сохранена.", MENU)
    elif value == "original":
        d["state"], d["flow"] = "", False
        send(uid, "Учитывать признаки оригинальности?", [("Да", "orig:yes"), ("Нет", "orig:no")])
    elif value == "mode":
        d["state"], d["flow"] = "", False
        send(uid, "Получение", [("Любое", "any_mode"), ("Доставка", "delivery"), ("Личная встреча", "meeting")])
    elif value == "any_mode":
        d["mode"], d["mode_explicit"], d["state"] = "any", True, ""
        send(uid, "Способ получения не ограничен.", MENU)
    elif value == "delivery":
        d["mode"], d["state"] = "delivery", ""
        d["mode_explicit"] = True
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
            if not item.get("analysis"):
                send(uid, "Проверяю объявление…")
                analysis, error = analyze(item)
                if error:
                    send(uid, error + ". Попробуй позже.")
                    return
                item["analysis"] = analysis
                with db() as c:
                    c.execute("BEGIN IMMEDIATE")
                    row = c.execute("SELECT data FROM users WHERE id=?", (uid,)).fetchone()
                    if row:
                        latest = json.loads(row[0])
                        for group in ("last_items", "favorites"):
                            cached = latest.get(group, {}).get(ident)
                            if cached:
                                cached["analysis"] = analysis
                        c.execute("UPDATE users SET data=? WHERE id=?", (json.dumps(latest, ensure_ascii=False), uid))
            report(uid, item)
            return
        else:
            send(uid, "Отчёт устарел. Повтори поиск.", HOME)
    elif value in ("search", "/search"):
        d["flow"], d["state"], d["pending_query"] = False, "query", ""
        send(uid, "Напиши название вещи или пришли фото. Использую сохранённые фильтры. "
             "Фото для распознавания передаётся Gemini. /privacy — данные.",
             [("📷 Поиск по фото", "photo"), ("🎛 Изменить фильтры", "filters")])
    elif value == "photo":
        d["state"] = "photo"
        send(uid, "Пришли фото вещи. Фото и подпись будут переданы Gemini для распознавания. /privacy — данные.")
    elif value.startswith("category:"):
        category = CATEGORIES[int(value.split(":")[1])]
        query = d.get("pending_query", "")
        d["state"], d["pending_query"] = "", ""
        if query:
            save(uid, d)
            perform_search(uid, d, query, category)
            return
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
            d["mode_explicit"] = True
            send(uid, "Город сохранён.", MENU)
        elif state in ("query", "photo"):
            begin_query(uid, d, value)
            return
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
    if secret and request.headers.get("X-Telegram-Bot-Api-Secret-Token") != secret:
        return "Forbidden", 403
    threading.Thread(target=process, args=(request.get_json(silent=True) or {},), daemon=True).start()
    return "ok"

@app.route("/")
def index():
    return "SearchSchmot running"

"""Evidence-based filtering. Unknown evidence never becomes a positive match."""
import re

COLORS = {
    "красный": ("красн", "алый", "бордов", "вишн", "малинов", "винный", "кирпич"),
    "чёрный": ("черн", "чёрн"), "белый": ("бел", "молоч"),
    "синий": ("син", "голуб", "индиго"), "зелёный": ("зелен", "зелён"),
    "серый": ("сер", "графит"), "бежевый": ("беж", "песоч"),
    "розовый": ("розов",), "жёлтый": ("желт", "жёлт"),
    "оранжевый": ("оранж",), "фиолетовый": ("фиолет",),
    "коричневый": ("корич",), "хаки": ("хаки",),
}

def color_family(value):
    value = str(value or "").casefold().replace("ё", "е").strip()
    if not value:
        return ""
    for family, roots in COLORS.items():
        if any(value.startswith(root.replace("ё", "е")) for root in roots):
            return family
    return value

def quick_filter(item, settings, category):
    if item.get("availability") in ("sold", "reserved"):
        return False
    price = item.get("price") or 0
    if settings.get("min_price") is not None and (not price or price < settings["min_price"]):
        return False
    if settings.get("max_price") is not None and (not price or price > settings["max_price"]):
        return False
    size = str(settings.get("sizes", {}).get(category, "")).strip().upper()
    found = str(item.get("size") or "").strip().upper()
    if size and found and size != found:
        return False
    if settings.get("mode") == "delivery" and item.get("delivery") is not True:
        return False
    if settings.get("mode") == "meeting":
        if not settings.get("city") or str(item.get("city") or "").casefold().strip() != settings["city"].casefold().strip():
            return False
    return True

def assess(item, settings, category, ai):
    if not quick_filter(item, settings, category):
        return False, "basic"
    size = str(settings.get("sizes", {}).get(category, "")).strip().upper()
    found = str(item.get("size") or "").strip().upper()
    if size and found != size:
        return False, "size"
    wanted = color_family(settings.get("color"))
    detected = color_family(ai.get("color") or item.get("color"))
    if wanted and detected != wanted:
        return False, "color"
    if item.get("copy") or ai.get("authenticity") == "copy_signs":
        if settings.get("original_mode", False):
            return False, "copy"
    if settings.get("original_mode", False) and ai.get("authenticity") != "positive_signs":
        return False, "original_unknown"
    mode = settings.get("seller_mode", "all")
    seller = ai.get("seller_type", "unknown")
    if mode == "personal_used" and seller not in ("private", "secondhand"):
        return False, "seller"
    if mode not in ("all", "personal_used") and seller != mode:
        return False, "seller"
    return True, ""


"""Bilingual query hints, plus optional vision-assisted query identification."""
import re

ALIASES = [
    ("найк", "nike"), ("адидас", "adidas"), ("нью баланс", "new balance"),
    ("конверс", "converse"), ("пума", "puma"), ("рибок", "reebok"),
    ("кархарт", "carhartt"), ("конверс", "converse"),
    ("кроссовки", "sneakers"), ("кеды", "sneakers"), ("куртка", "jacket"),
    ("футболка", "t-shirt"), ("худи", "hoodie"), ("джинсы", "jeans"),
    ("штаны", "pants"), ("брюки", "trousers"),
    ("аир макс", "air max"), ("эйр макс", "air max"),
    ("джордан", "jordan"), ("данк", "dunk"),
]
SIZE_WORDS = {
    "Обувь": ("кроссов", "кед", "обув", "ботин", "sneaker", "shoe", "air max", "jordan", "dunk"),
    "Штаны": ("штаны", "брюк", "джинс", "pants", "jeans", "trousers", "jogger"),
    "Верх": ("куртк", "футбол", "худи", "толстов", "свит", "рубаш", "jacket", "hoodie", "shirt", "sweater"),
}

def variants(text):
    original = " ".join(text.strip().split())[:160]
    if not original:
        return []
    translated = original.casefold()
    for ru, en in sorted(set(ALIASES), key=lambda p: -len(p[0])):
        translated = translated.replace(ru, en)
    return list(dict.fromkeys([original, translated]))[:2]

def category_for(text):
    low = text.casefold()
    for category, words in SIZE_WORDS.items():
        if any(word in low for word in words):
            return category
    return ""


if __name__ == "__main__":
    offset = 0
    while True:
        try:
            for update in api("getUpdates", {"offset": offset, "timeout": 25}):
                offset = update["update_id"] + 1
                process(update)
        except Exception:
            time.sleep(3)
