import os
import re
import urllib.parse
from apify_client import ApifyClient

APIFY_TOKEN = os.environ.get("APIFY_TOKEN")
ACTOR_ID = os.environ.get("APIFY_ACTOR_ID", "omkar-cloud/avito-scraper")

COPY_WORDS = (
    "реплика", "копия", "1:1", "люкс", "подделка", "аналог",
    "качественная копия", "мастер копия", "реплика люкс", "фейк",
    "original quality", "top quality", "abibas",
)
MASS_WORDS = (
    "опт", "поставка", "рассрочка 0%", "trade-in", "трейд-ин",
    "магазин", "бутик", "сток", "секонд", "second hand", "stock",
    "outlet", "аутлет", "много моделей", "размеры в наличии",
    "прайс", "перекуп", "рынок", "садовод", "люблино",
)
PRIVATE_WORDS = (
    "частное", "личное", "от себя", "продам", "продаю", "своё", "свое",
)
COLOR_MAP = (
    ("красный", ("красн", "алый", "бордов", "вишн", "малин", "винн", "кирпич")),
    ("чёрный", ("черн", "чёрн")),
    ("белый", ("бел",)),
    ("синий", ("син", "голуб")),
    ("зелёный", ("зелён", "зелен")),
    ("серый", ("сер",)),
    ("бежевый", ("беж", "песоч")),
    ("розовый", ("розов",)),
    ("жёлтый", ("жёлт", "желт")),
    ("оранжевый", ("оранж",)),
    ("фиолетовый", ("фиолет",)),
    ("коричневый", ("корич",)),
    ("хаки", ("хаки",)),
)


def _clean(text) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", str(text)).strip()


def _to_float(val) -> float:
    try:
        if isinstance(val, str):
            val = val.replace(",", ".")
        return float(val)
    except Exception:
        return 0.0

