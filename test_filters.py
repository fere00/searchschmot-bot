import unittest
from filters import assess, color_family, quick_filter

class FilterTests(unittest.TestCase):
    def setUp(self):
        self.item = dict(size="42", color="бордовый", delivery=True, city="Москва", copy=False)
        self.settings = dict(sizes={"Обувь": "42", "Штаны": "L"}, color="красный",
                             mode="delivery", seller_mode="personal_used", original_mode=True)
        self.ai = dict(color="бордовый", authenticity="positive_signs", seller_type="secondhand")

    def test_shade_and_category(self):
        self.assertEqual(color_family("бордовый"), "красный")
        self.assertTrue(assess(self.item, self.settings, "Обувь", self.ai)[0])
        self.assertFalse(assess(self.item, self.settings, "Штаны", self.ai)[0])

    def test_missing_size(self):
        self.item["size"] = ""
        self.assertEqual(assess(self.item, self.settings, "Обувь", self.ai), (False, "size"))

    def test_unknown_authenticity(self):
        self.ai["authenticity"] = "unknown"
        self.assertEqual(assess(self.item, self.settings, "Обувь", self.ai), (False, "original_unknown"))

    def test_seller_and_delivery(self):
        self.ai["seller_type"] = "mass_copy"
        self.assertFalse(assess(self.item, self.settings, "Обувь", self.ai)[0])
        self.item["delivery"] = None
        self.assertFalse(quick_filter(self.item, self.settings, "Обувь"))

if __name__ == "__main__":
    unittest.main()
