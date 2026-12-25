import importlib.util
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

class FakeFlask:
    def __init__(self, *args): pass
    def route(self, *args, **kwargs):
        return lambda fn: fn

class FlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        flask = types.ModuleType("flask")
        flask.Flask, flask.request = FakeFlask, None
        apify = types.ModuleType("apify_client")
        apify.ApifyClient = object
        path = Path(__file__).with_name("bot.py")
        spec = importlib.util.spec_from_file_location("test_bot_module", path)
        cls.bot = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"flask": flask, "apify_client": apify}):
            spec.loader.exec_module(cls.bot)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.bot.DB_PATH = str(Path(self.tmp.name) / "test.sqlite3")
        self.sender = patch.object(self.bot, "send")
        self.send = self.sender.start()
        self.addCleanup(self.sender.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_guided_search(self):
        self.bot.handle(1, "/start")
        self.assertEqual([v for _, v in self.send.call_args.args[2]], ["search", "filters", "favorites"])
        self.bot.handle(1, "search", True)
        self.bot.handle(1, "seller:private", True)
        self.bot.handle(1, "orig:yes", True)
        self.assertEqual(self.bot.load(1)["state"], "query")
        self.assertTrue(self.bot.load(1)["original_mode"])
        with patch.object(self.bot, "perform_search") as search:
            self.bot.handle(1, "Nike Air Max 95")
            self.assertEqual(search.call_args.args[3], "Обувь")

    def test_price_and_color_persist(self):
        self.bot.handle(1, "color", True)
        self.bot.handle(1, "красный")
        self.bot.handle(1, "price", True)
        self.bot.handle(1, "3000-9000")
        self.bot.handle(1, "search", True)
        self.assertEqual(self.bot.load(1)["color"], "красный")
        self.assertEqual(self.bot.load(1)["max_price"], 9000)

if __name__ == "__main__":
    unittest.main()
