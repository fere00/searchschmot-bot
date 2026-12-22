import json
import os
import sqlite3
import urllib.request
from pathlib import Path
from threading import Thread
from flask import Flask, request, jsonify

from ai_check import check_legit, rate_seller
from avito_search import search_real_avito

DB_PATH = Path(__file__).with_name('searchschmot.sqlite3')

ITEMS = [
    dict(id='1', name='Nike Air Max 95', price=7500, size='42', color='бордовый',
         seller='личный', rating=4.9, reviews=38,
         note='Хвалят аккуратную упаковку', copy=False, delivery=True,
         city='Москва', url='https://www.avito.ru/', photo_url=''),
    dict(id='2', name='Nike Air Max 95', price=6800, size='43', color='алый',
         seller='личный', rating=4.8, reviews=12,
         note='Есть отзыв о долгой отправке', copy=False, delivery=True,
         city='Казань', url='https://www.avito.ru/', photo_url=''),
]

RED = {'красный', 'бордовый', 'алый', 'вишнёвый', 'вишневый', 'малиновый', 'винный', 'кирпичный'}
ADMIN_ID = int(os.environ.get('ADMIN_ID', '0') or 0)

app = Flask(__name__)


def _db():
    return sqlite3.connect(DB_PATH)


def init_db():
    with _db() as conn:
        conn.execute('CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, data TEXT NOT NULL)')


def load(uid):
    with _db() as conn:
        row = conn.execute('SELECT data FROM users WHERE id=?', (uid,)).fetchone()
    return json.loads(row[0]) if row else dict(
        free=3, sizes={}, favorites=[], color='', mode='delivery',
        city='', state='', last_items=[]
    )


def save(uid, data):
    with _db() as conn:
        conn.execute('INSERT OR REPLACE INTO users VALUES (?,?)',
                     (uid, json.dumps(data, ensure_ascii=False)))


def matches(item, data, query):
    q = query.casefold().strip(' .,!?')
    name = (item.get('name') or '').casefold()
    note = (item.get('note') or '').casefold()

    if q and q not in name and q not in note:
        return False

    # Стоп-слова / копии
    if item.get('copy'):
        return False

    # Продавец: если явно указан не личный — отсекаем
    seller = item.get('seller', 'личный')
    if seller and seller != 'личный':
        return False

    # Рейтинг: если есть и ниже 4.5 — отсекаем
    rating = item.get('rating') or 0
    if rating and rating < 4.5:
        return False

    # Размер: если у пользователя выбран и у товара известен — сверяем
    size = (data['sizes'].get('Обувь') or '').strip()
    item_size = (item.get('size') or '').strip()
    if size and item_size and size != item_size:
        return False

    # Цвет: если у пользователя выбран и у товара известен — сверяем
    color = (data.get('color') or '').casefold().strip()
    item_color = (item.get('color') or '').casefold().strip()
    if color and item_color:
        if color != item_color and not (color == 'красный' and item_color in RED):
            return False

    # Доставка / встреча
    if data.get('mode') == 'delivery' and item.get('delivery') is False:
        return False
    if data.get('mode') == 'meeting' and data.get('city'):
        item_city = (item.get('city') or '').casefold().strip()
        if item_city and item_city != data['city'].casefold().strip():
            return False

    return True


def _opener():
    proxy = os.environ.get('PROXY_URL')
    if proxy:
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({'http': proxy, 'https': proxy})
        )
    return urllib.request.build_opener()


def api(method, payload):
    token = os.environ['BOT_TOKEN']
    req = urllib.request.Request(
        'https://api.telegram.org/bot' + token + '/' + method,
        data=json.dumps(payload, ensure_ascii=False).encode(),
        headers={'Content-Type': 'application/json'},
    )
    with _opener().open(req, timeout=40) as response:
        result = json.load(response)
    if not result.get('ok'):
        raise RuntimeError('Telegram API error: ' + str(result.get('description', '')))
    return result['result']


def send(uid, text, buttons=None):
    payload = dict(chat_id=uid, text=text)
    if buttons:
        payload['reply_markup'] = {
            'inline_keyboard': [[{'text': label, 'callback_data': value}] for label, value in buttons]
        }
    api('sendMessage', payload)


MENU = [
    ('🔎 Поиск', 'search'),
    ('📏 Мои размеры', 'sizes'),
    ('🎨 Цвет', 'color'),
    ('🚚 Получение', 'mode'),
    ('❤️ Избранное', 'favorites'),
    ('💰 Баланс', 'balance'),
]


def card(uid, item):
    text = (
        f"{item['name']} — {item['price']} ₽\n"
        f"Размер {item.get('size') or '—'} · {item.get('color') or '—'}\n"
        f"⭐ {item.get('rating') or '—'} · {item.get('reviews') or 0} отзывов\n"
        f"📍 {item.get('city') or '—'}\n"
        f"👤 Похоже на личную продажу\n"
        f"{item.get('note') or ''}\n"
        f"🔗 {item.get('url') or ''}\n"
        "SearchSchmot · подлинность не подтверждена"
    )
    send(uid, text, [
        ('❤️ В избранное', 'fav:' + str(item['id'])),
        ('🤖 ИИ-проверка', 'ai:' + str(item['id'])),
    ])


def handle(uid, value, callback=False):
    data = load(uid)

    if value in ('/start', 'menu'):
        data['state'] = ''
        send(uid, 'SearchSchmot · поиск оригинального шмота\n\nПривет! Я ищу объявления и отсеиваю паль-шопы.\nВыбери действие:', MENU)

    elif value in ('/help', 'help'):
        send(uid, 'Настрой размеры, цвет и получение, затем нажми поиск.\nБот не гарантирует оригинальность на 100%.', MENU)

    elif value in ('/search', 'search'):
        data['state'] = 'query'
        send(uid, 'Напиши название, например Nike Air Max 95.')

    elif value in ('/balance', 'balance'):
        send(uid, f"Бесплатных поисков: {data['free']}\nДля пополнения напиши администратору.", MENU)

    elif value == 'buy':
        send(uid, 'Оплата скоро. Напиши администратору, чтобы получить поиски.', MENU)

    elif value in ('sizes', '/sizes'):
        send(uid, 'Мои размеры', [
            (f"{name} · {data['sizes'].get(name, '—')}", 'size:' + name)
            for name in ('Обувь', 'Штаны', 'Верх')
        ])

    elif value.startswith('size:'):
        category = value.split(':', 1)[1]
        data['state'] = 'sizevalue:' + category
        hints = {
            'Обувь': 'Измерь стопу от пятки до пальца стоя. Введи EU размер.',
            'Штаны': 'Введи W/L или размер.',
            'Верх': 'Введи размер, например M.'
        }
        send(uid, hints.get(category, 'Введи размер.'))

    elif value == 'color':
        data['state'] = 'colorvalue'
        send(uid, 'Напиши цвет. Красный включает бордовый, алый и другие. Для сброса — «любой».')

    elif value == 'mode':
        send(uid, 'Как получить вещь?', [('Доставка', 'delivery'), ('Личная встреча', 'meeting')])

    elif value == 'delivery':
        data['mode'] = 'delivery'
        data['state'] = ''
        send(uid, 'Выбрана доставка.', MENU)

    elif value == 'meeting':
        data['state'] = 'cityvalue'
        send(uid, 'Введи город встречи.')

    elif value in ('favorites', '/favorites'):
        pool = (data.get('last_items') or []) + ITEMS
        selected = [i for i in pool if str(i.get('id')) in map(str, data.get('favorites', []))]
        if not selected:
            send(uid, 'Избранное пока пусто.', MENU)
        for item in selected[:5]:
            card(uid, item)

    elif value.startswith('ai:'):
        item_id = value.split(':', 1)[1]
        pool = (data.get('last_items') or []) + ITEMS
        item = next((i for i in pool if str(i.get('id')) == str(item_id)), None)
        if not item:
            send(uid, 'Товар не найден.', MENU)
        else:
            send(uid, '🤖 Анализирую фото и описание...')
            legit = check_legit(item.get('photo_url', ''), item.get('note', ''))
            seller = rate_seller(item.get('rating', 0), item.get('reviews', 0), item.get('note', ''))
            send(
                uid,
                f"{item['name']}\n"
                f"🔍 Legit Check: {legit}\n"
                f"👤 Продавец: {seller}\n"
                "⚠️ ИИ не даёт 100% гарантии. Решение принимай сам.",
                MENU
            )

    elif value.startswith('fav:'):
        item_id = value.split(':', 1)[1]
        if item_id in map(str, data.get('favorites', [])):
            data['favorites'] = [x for x in data['favorites'] if str(x) != item_id]
            send(uid, 'Удалено из избранного.')
        else:
            data.setdefault('favorites', []).append(item_id)
            send(uid, 'Добавлено в избранное.')

    elif value.startswith('/add_balance') and uid == ADMIN_ID:
        parts = value.split()
        if len(parts) == 3:
            try:
                target, amount = int(parts[1]), int(parts[2])
                td = load(target)
                td['free'] += amount
                save(target, td)
                send(uid, f'Начислено {amount} поисков пользователю {target}.')
            except ValueError:
                send(uid, 'Формат: /add_balance <user_id> <amount>')
        else:
            send(uid, 'Формат: /add_balance <user_id> <amount>')

    elif not callback and data['state']:
        state = data['state']
        data['state'] = ''
        if state.startswith('sizevalue:'):
            data['sizes'][state.split(':', 1)[1]] = value.strip()
            send(uid, 'Размер сохранён.', MENU)
        elif state == 'colorvalue':
            data['color'] = '' if value.casefold().strip() == 'любой' else value.strip()
            send(uid, 'Цвет сохранён.', MENU)
        elif state == 'cityvalue':
            data['mode'], data['city'] = 'meeting', value.strip()
            send(uid, 'Город сохранён.', MENU)
        elif state == 'query':
            if data['free'] <= 0:
                send(uid, 'Бесплатные поиски закончились.', MENU)
            else:
                send(uid, '🔎 Ищу на Авито...')
                real_items, err = search_real_avito(value, limit=10)
                if err:
                    send(uid, f"⚠️ {err}\nПопробуй позже.", MENU)
                else:
                    found = [i for i in real_items if matches(i, data, value)][:5]
                    if found:
                        data['free'] -= 1
                        data['last_items'] = found
                        for item in found:
                            card(uid, item)
                        send(uid, f"Осталось поисков: {data['free']}", MENU)
                    else:
                        send(uid, f"Найдено {len(real_items)} объявлений, но все отсеяны фильтрами.", MENU)
    else:
        send(uid, 'Выбери действие.', MENU)

    save(uid, data)


def process_update(update):
    try:
        if 'callback_query' in update:
            q = update['callback_query']
            api('answerCallbackQuery', dict(callback_query_id=q['id']))
            handle(q['from']['id'], q.get('data', ''), True)
        elif 'message' in update and 'text' in update['message']:
            msg = update['message']
            handle(msg['from']['id'], msg['text'])
    except Exception as exc:
        print('Update error:', exc)


@app.route('/webhook', methods=['POST'])
def webhook():
    update = request.get_json(silent=True) or {}
    Thread(target=process_update, args=(update,)).start()
    return 'ok', 200


@app.route('/setup-webhook')
def setup_webhook():
    webhook_url = request.url_root.rstrip('/') + '/webhook'
    try:
        result = api('setWebhook', dict(url=webhook_url, drop_pending_updates=True))
        return jsonify({'ok': True, 'url': webhook_url, 'result': result})
    except Exception as exc:
        return jsonify({'ok': False, 'error': str(exc), 'url': webhook_url}), 500


@app.route('/')
def index():
    return 'SearchSchmot bot is running'


init_db()
