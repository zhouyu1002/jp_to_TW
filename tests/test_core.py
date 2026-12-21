import unittest
from app import normalize, build_index, match_name, effect_text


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

    def test_invalid_database(self):
        with self.assertRaises(ValueError):
            build_index([])


if __name__ == "__main__":
    unittest.main()
