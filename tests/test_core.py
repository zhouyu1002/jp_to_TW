import unittest
from PIL import Image
from app import paragraphs_from_data, split_text, image_signature, image_changed


class TranslationTests(unittest.TestCase):
    def test_paragraphs(self):
        data = {
            "text": ["こんにちは。", "元気ですか。", "次の段落。"],
            "conf": [90, 90, 90], "block_num": [1, 1, 1],
            "par_num": [1, 1, 2], "line_num": [1, 2, 1],
            "top": [0, 20, 60], "height": [15, 15, 15],
        }
        self.assertEqual(paragraphs_from_data(data), ["こんにちは。元気ですか。", "次の段落。"])

    def test_split_long_text(self):
        text = "日本語の文章です。" * 40
        chunks = split_text(text, 40)
        self.assertEqual("".join(chunks), text)
        self.assertTrue(all(len(c) <= 40 for c in chunks))

    def test_image_change(self):
        a = image_signature(Image.new("RGB", (100, 50), "white"))
        b = image_signature(Image.new("RGB", (100, 50), "black"))
        self.assertFalse(image_changed(a, a))
        self.assertTrue(image_changed(a, b))


if __name__ == "__main__":
    unittest.main()
