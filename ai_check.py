import os
import logging
import urllib.parse
import urllib.request
from google import genai
from google.genai import types

MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
logger = logging.getLogger(__name__)


def _get_client():
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return None
    return genai.Client(api_key=key, http_options=types.HttpOptions(timeout=20000))


def _fetch(url: str, timeout=25):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
            ),
            "Referer": "https://www.avito.ru/",
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
        mime = r.headers.get("Content-Type", "image/jpeg")
        if not mime.startswith("image/"):
            mime = "image/jpeg"
        return data, mime


def _download_image(url: str):
    if not url or not url.startswith(("http://", "https://")):
        return None
    try:
        return _fetch(url)
    except Exception:
        pass
    try:
        proxied = "https://wsrv.nl/?url=" + urllib.parse.quote(url, safe="")
        return _fetch(proxied)
    except Exception:
        pass
    try:
        proxied = "https://api.allorigins.win/raw?url=" + urllib.parse.quote(url, safe="")
        return _fetch(proxied)
    except Exception:
