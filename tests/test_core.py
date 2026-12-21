import unittest
from app import normalize, build_index, match_name, match_ocr, effect_text, image_signature, image_changed
from PIL import Image


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.index = build_index([
            {"name": "フェアリー・キャンドル", "wdata": [{"sp": ["阻擋者", "效果文字"]}]},
            {"name": "神帝アージュ", "wdata": []},
        ])

    def test_normalization(self):
        self.assertEqual(normalize("ＡＢＣ・１２"), "abc12")

    def test_exact_match(self):
        self.assertEqual(match_name("フェアリー・キャンドル", self.index),
                         normalize("フェアリー・キャンドル"))

    def test_unknown(self):
        self.assertIsNone(match_name("未知のカード名称", self.index))

    def test_effect(self):
        self.assertEqual(effect_text(self.index[normalize("フェアリー・キャンドル")][0]),
                         "阻擋者\n效果文字")

    def test_ocr_with_surrounding_text(self):
        key = normalize("フェアリー・キャンドル")
        self.assertEqual(match_ocr("コスト 2\nフェアリー・キャンドル\nパワー 1000", self.index, tuple(self.index)), key)
        self.assertEqual(match_ocr("名前：フェアリー・キャンドル 2", self.index, tuple(self.index)), key)

    def test_ambiguous_lines(self):
        index = build_index([{"name": "あいうえお"}, {"name": "かきくけこ"}])
        self.assertIsNone(match_ocr("あいうえお\nかきくけこ", index, tuple(index)))

    def test_image_change(self):
        a = image_signature(Image.new("RGB", (100, 50), "white"))
        b = image_signature(Image.new("RGB", (100, 50), "black"))
        self.assertFalse(image_changed(a, a))
        self.assertTrue(image_changed(a, b))

    def test_invalid_database(self):
        with self.assertRaises(ValueError):
            build_index([])


if __name__ == "__main__":
    unittest.main()
