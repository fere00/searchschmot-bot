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
                    seller_mode="personal_used", original_mode=True, favorites={}, last_items={},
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
