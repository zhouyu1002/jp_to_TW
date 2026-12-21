# 決鬥王卡牌辨識工具

Windows 桌面遊戲的輔助查卡工具。手動框選主螢幕上的日文卡名位置，程式會定期辨識各區域，在獨立視窗顯示比對到的卡牌效果。

## 功能

- 拖曳新增多個辨識框，可復原上一框或清除全部。
- 自動辨識及暫停，獨立效果視窗預設置頂，可移動及調整大小。
- 依日文卡名比對資料，信心不足或候選過於接近時不顯示結果。
- 支援手動輸入日文卡名查詢。
- 框選設定儲存在 Windows 的 `%APPDATA%\DuelCardReader\settings.json`。

## 安裝

1. 安裝 Windows 版 Python 3.11 或 3.12，安裝時啟用 Python 加入 PATH。
2. 安裝 Tesseract OCR，並安裝日文語言資料 `jpn.traineddata`。確認 `tesseract --list-langs` 列出 `jpn`。若未加入 PATH，程式也會尋找常見的 Tesseract-OCR 安裝位置。
3. 下載本儲存庫，在 PowerShell 開啟專案資料夾，執行

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

若使用 Python 3.12，將第一行的 `-3.11` 改為 `-3.12`。

## 使用

1. 將遊戲顯示在主螢幕。視窗模式或無邊框模式通常較適合擷取。
2. 按「框選區域」。畫面會暫時顯示靜態截圖，逐一拖曳框住每張卡的日文卡名，避免包含插圖或其他文字。按「完成」儲存。
3. 將效果視窗移到辨識框以外，按「開始自動辨識」。
4. 遊戲版面或解析度改變時，重新框選。可隨時暫停辨識。

## 資料來源與限制

程式執行時透過網路讀取 [Ether1013 的卡牌資料](https://github.com/Ether1013/DuelMastersCardSearchTaiwan/blob/main/Python/carddata.json)，即 [參考查卡網站](https://duelmasterscardsearchtaiwan.onrender.com/)作者公開的資料。資料由原作者及相關權利人管理，使用前請確認適用的授權與條款。此專案未複製完整資料庫。

效果直接顯示資料中的 `wdata.sp` 文字，可能混有日文或缺少繁中翻譯。相同卡名的多個版本會採用第一筆，尚未依卡號辨別版本。特殊延伸欄位尚未展開。首次啟動需連線載入資料，離線時無法查詢。辨識品質受卡名字體、大小、畫面清晰度及 Tesseract 影響。

目前只支援主螢幕固定位置框選。獨占全螢幕、受保護畫面或部分遊戲的顯示方式可能無法擷取。程式只擷取框選區域供本機 OCR 使用，沒有上傳截圖的功能。

## 測試

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```
