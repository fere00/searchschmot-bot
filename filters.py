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
        if settings.get("original_mode", True):
            return False, "copy"
    if settings.get("original_mode", True) and ai.get("authenticity") != "positive_signs":
        return False, "original_unknown"
    mode = settings.get("seller_mode", "private")
    seller = ai.get("seller_type", "unknown")
    if mode == "personal_used" and seller not in ("private", "secondhand"):
        return False, "seller"
    if mode not in ("all", "personal_used") and seller != mode:
        return False, "seller"
    return True, ""
