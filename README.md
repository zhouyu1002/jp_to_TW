# 決鬥王卡牌辨識工具

## Windows 快速使用

1. 前往 [最新版本下載](https://github.com/zhouyu1002/jp_to_TW/releases/latest)。
2. 在 Assets 下載 `DuelCardReader.exe`，雙擊開啟。首次開啟可能需要等待解壓縮。
3. 開啟遊戲，建議使用主螢幕的視窗模式或無邊框模式。
4. 在工具按「框選區域」，逐一拖曳框住每張卡的日文卡名，按「完成」。之後可直接拖曳框線移動，或拖曳四角縮放。
5. 將效果視窗移到遊戲旁，按「開始自動辨識」。

執行檔已包含 Python 與日文 OCR 所需元件，使用者無須另外安裝。程式需要網路載入卡牌資料。設定會存到 `%APPDATA%\DuelCardReader\settings.json`。

## 功能與限制

- 可新增多個辨識框、復原上一框、清除全部並儲存。框線預設顯示，拖曳邊框可移動，拖曳四角可調整大小。可用主視窗按鈕隱藏或顯示框線，調整後自動儲存。
- 可暫停辨識、手動輸入日文卡名查詢。
- 畫面區域未明顯變動時重用上次結果。多個變動區域可平行辨識，並嘗試從其他文字中找出卡名。
- 效果視窗可移動、調整大小並保持置頂。使用視窗上方的不透明度滑桿可即時調整至 35%～100%，設定會自動儲存。
- 目前使用主螢幕固定座標。版面或解析度改變時請重新框選。
- 獨占全螢幕或受保護畫面可能無法擷取。辨識準確率受字體與畫面清晰度影響。
- 同名卡的不同版本目前採用第一筆。來源部分效果可能含日文或缺少翻譯。特殊延伸欄位尚未展開。
- 截圖僅供本機 OCR 使用，程式沒有上傳截圖的功能。

## 資料來源

程式執行時讀取 [Ether1013 的卡牌資料](https://github.com/Ether1013/DuelMastersCardSearchTaiwan/blob/main/Python/carddata.json)，來源為 [簡易決鬥王卡牌效果搜尋器](https://duelmasterscardsearchtaiwan.onrender.com/) 的公開資料。資料由原作者及相關權利人管理，使用前請確認適用的授權與條款。

## 從原始碼執行

需要 Windows、Python 3.11、Tesseract OCR 及日文 `jpn` 語言資料。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

## 建置與測試

GitHub Actions 的 Windows 建置流程會產生執行檔、測試內含的 OCR，並發佈至 Releases。修改建置流程或手動執行工作流程即可建立新版本。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```
