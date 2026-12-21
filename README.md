# 日文翻譯工具

Windows 單視窗日文螢幕翻譯工具。框選畫面文字後，程式會自動辨識段落並翻成繁體中文。

## 快速使用

1. 前往 [最新版本](https://github.com/zhouyu1002/jp_to_TW/releases/latest) 下載 `DuelCardReader.exe`。
2. 雙擊開啟，在遊戲或其他畫面上按「框選區域」。
3. 拖曳框住日文文字，按「完成」。可新增多個框。
4. 按「開始翻譯」。原文與繁中翻譯會顯示在同一個視窗。

可拖曳框線移動、拖曳四角調整大小，並隨時隱藏框線。主視窗支援置頂、不透明度調整與隱藏日文原文。框選位置與不透明度會自動儲存。

## 使用限制

- 翻譯與 OCR 在本機執行，免安裝 Python，執行時不會上傳畫面或文字。
- 模型採用 [shun89/opus-mt-ja-zh](https://huggingface.co/shun89/opus-mt-ja-zh)，以 OpenCC 轉為臺灣繁體。機器翻譯可能誤譯，遊戲專有名詞尤其需要核對。
- OCR 使用 Tesseract 日文資料。清晰的橫排日文效果較佳。直排、低解析度及複雜背景可能影響辨識。
- 目前支援主螢幕固定區域。建議使用視窗或無邊框模式。
- 畫面沒有明顯變動時會重用翻譯結果。多個區域可平行辨識。

## 資料與授權

翻譯模型與來源授權資訊請見 [模型頁面](https://huggingface.co/shun89/opus-mt-ja-zh)。OCR 使用 [Tesseract](https://github.com/tesseract-ocr/tesseract) 與 [日文語言資料](https://github.com/tesseract-ocr/tessdata_fast)。

## 開發

原始碼執行需要 Python 3.11、Tesseract 日文語言資料，以及放在 `translation_model` 的 CTranslate2 模型和 SentencePiece 檔案。Windows 建置與模型轉換步驟請見 `.github/workflows/windows-release.yml`。
