"""Duel Masters screen card reader for Windows."""
import ctypes
from concurrent.futures import ThreadPoolExecutor
import json
import os
import queue
import re
import shutil
import sys
import threading
import time
import unicodedata
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

import mss
from PIL import Image, ImageChops, ImageStat, ImageTk, ImageOps
import pytesseract
import requests
from rapidfuzz import fuzz, process

DATA_URL = "https://raw.githubusercontent.com/Ether1013/DuelMastersCardSearchTaiwan/main/Python/carddata.json"
SETTINGS = Path(os.environ.get("APPDATA", str(Path.home()))) / "DuelCardReader" / "settings.json"


def normalize(text):
    text = unicodedata.normalize("NFKC", str(text)).casefold()
    return "".join(c for c in text if c.isalnum())


def build_index(records):
    index = {}
    if not isinstance(records, list):
        raise ValueError("資料格式錯誤，預期卡牌清單")
    for card in records:
        if not isinstance(card, dict) or not isinstance(card.get("name"), str):
            continue
        key = normalize(card["name"])
        if key:
            index.setdefault(key, []).append(card)
    if not index:
        raise ValueError("資料庫沒有可用的卡名")
    return index


def match_name(text, index, threshold=86):
    key = normalize(text)
    if len(key) < 2:
        return None
    if key in index:
        return key
    hits = process.extract(key, list(index), scorer=fuzz.ratio, limit=2)
    if not hits or hits[0][1] < threshold:
        return None
    if len(hits) > 1 and hits[0][1] - hits[1][1] < 5:
        return None
    return hits[0][0]


def match_ocr(text, index, choices):
    """Find a card name among multiple lines or surrounding text."""
    lines = [normalize(line)[:120] for line in text.splitlines()]
    lines = [line for line in lines if len(line) >= 2]
    exact = {line for line in lines if line in index}
    if exact:
        longest = max(map(len, exact))
        best = [key for key in exact if len(key) == longest]
        return best[0] if len(best) == 1 else None

    embedded = set()
    for line in lines:
        for start in range(len(line)):
            for end in range(start+5, min(len(line), start+80)+1):
                key = line[start:end]
                if key in index:
                    embedded.add(key)
    if embedded:
        longest = max(map(len, embedded))
        best = [key for key in embedded if len(key) == longest]
        return best[0] if len(best) == 1 else None

    scores = {}
    for line in lines:
        hits = process.extract(line, choices, scorer=fuzz.ratio, score_cutoff=86, limit=3)
        for key, score, _ in hits:
            scores[key] = max(scores.get(key, 0), score)
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    if not ranked or (len(ranked) > 1 and ranked[0][1] - ranked[1][1] < 5):
        return None
    return ranked[0][0]


def image_signature(image):
    return ImageOps.grayscale(image).resize((96, 32), Image.Resampling.BILINEAR)


def image_changed(previous, current):
    diff = ImageChops.difference(previous, current)
    histogram = diff.histogram()
    strong = sum(histogram[24:])
    return ImageStat.Stat(diff).mean[0] > 2.0 or strong > 45


def effect_text(card):
    parts = []
    data = card.get("wdata") or []
    if isinstance(data, dict):
        data = [data]
    for section in data:
        if not isinstance(section, dict):
            continue
        lines = section.get("sp") or []
        if isinstance(lines, str):
            lines = [lines]
        parts.extend(str(line) for line in lines if line)
    return "\n".join(parts) or "資料來源未提供效果文字。"


def primary_monitor():
    with mss.mss() as capture:
        for monitor in capture.monitors[1:]:
            if monitor["left"] == 0 and monitor["top"] == 0:
                return dict(monitor)
    raise RuntimeError("無法取得主螢幕範圍")


def capture_region(capture, region):
    shot = capture.grab(region)
    return Image.frombytes("RGB", shot.size, shot.rgb)


def configure_tesseract():
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")
    bundle = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "tesseract"
    bundled_exe = bundle / "tesseract.exe"
    if bundled_exe.is_file():
        pytesseract.pytesseract.tesseract_cmd = str(bundled_exe)
        os.environ["TESSDATA_PREFIX"] = str(bundle / "tessdata")
    path = str(bundled_exe) if bundled_exe.is_file() else shutil.which("tesseract")
    if not path:
        for root in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                     os.environ.get("LOCALAPPDATA", "")):
            candidate = Path(root) / "Tesseract-OCR" / "tesseract.exe"
            if candidate.is_file():
                path = str(candidate)
                break
    if path:
        pytesseract.pytesseract.tesseract_cmd = path
    languages = pytesseract.get_languages(config="")
    if "jpn" not in languages:
        raise RuntimeError("請安裝 Tesseract 的 jpn 日文語言資料。")


def read_name(image):
    gray = ImageOps.autocontrast(ImageOps.grayscale(image))
    if gray.height < 90:
        scale = min(4, max(2, 90 // max(1, gray.height)))
        gray = gray.resize((gray.width * scale, gray.height * scale), Image.Resampling.LANCZOS)
    return pytesseract.image_to_string(gray, lang="jpn", config="--psm 6", timeout=10).strip()


def load_settings():
    try:
        data = json.loads(SETTINGS.read_text(encoding="utf-8"))
        regions = []
        for item in data.get("regions", []):
            if all(isinstance(item.get(k), int) for k in ("left", "top", "width", "height")):
                if item["left"] >= 0 and item["top"] >= 0 and item["width"] >= 8 and item["height"] >= 8:
                    regions.append({k: item[k] for k in ("left", "top", "width", "height")})
        return regions
    except (OSError, ValueError, TypeError, AttributeError):
        return []


def load_opacity():
    try:
        value = float(json.loads(SETTINGS.read_text(encoding="utf-8")).get("opacity", 1.0))
        return value if 0.35 <= value <= 1.0 else 1.0
    except (OSError, ValueError, TypeError, AttributeError):
        return 1.0


def save_settings(regions, opacity=1.0):
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps({"regions": regions, "opacity": opacity}, ensure_ascii=False, indent=2), encoding="utf-8")


class RegionSelector:
    def __init__(self, root, image, initial, callback):
        self.callback = callback
        self.regions = list(initial)
        self.start = None
        self.preview = None
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.geometry(f"{image.width}x{image.height}+0+0")
        self.canvas = tk.Canvas(self.win, highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)
        self.photo = ImageTk.PhotoImage(image)
        self.canvas.create_image(0, 0, image=self.photo, anchor="nw")
        bar = ttk.Frame(self.win, padding=8)
        self.canvas.create_window(12, 12, anchor="nw", window=bar)
        ttk.Label(bar, text="拖曳框選每張卡的日文卡名區域").pack(side="left", padx=6)
        ttk.Button(bar, text="復原上一框", command=self.undo).pack(side="left", padx=4)
        ttk.Button(bar, text="清除全部", command=self.clear).pack(side="left", padx=4)
        ttk.Button(bar, text="完成", command=lambda: self.finish(True)).pack(side="left", padx=4)
        ttk.Button(bar, text="取消", command=lambda: self.finish(False)).pack(side="left", padx=4)
        self.canvas.bind("<ButtonPress-1>", self.press)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        self.win.bind("<Escape>", lambda e: self.finish(False))
        self.draw()
        self.win.focus_force()

    def draw(self):
        self.canvas.delete("region")
        for i, r in enumerate(self.regions, 1):
            x, y, w, h = (r[k] for k in ("left", "top", "width", "height"))
            self.canvas.create_rectangle(x, y, x+w, y+h, outline="#00ff80", width=3, tags="region")
            self.canvas.create_text(x+4, y+4, text=str(i), anchor="nw", fill="#00ff80",
                                    font=("Arial", 14, "bold"), tags="region")

    def press(self, e):
        self.start = (e.x, e.y)

    def drag(self, e):
        if self.start:
            if self.preview:
                self.canvas.delete(self.preview)
            self.preview = self.canvas.create_rectangle(*self.start, e.x, e.y, outline="yellow", width=2)

    def release(self, e):
        if self.start:
            x1, x2 = sorted((self.start[0], e.x))
            y1, y2 = sorted((self.start[1], e.y))
            if x2-x1 >= 8 and y2-y1 >= 8:
                self.regions.append({"left": x1, "top": y1, "width": x2-x1, "height": y2-y1})
        self.start = None
        if self.preview:
            self.canvas.delete(self.preview)
            self.preview = None
        self.draw()

    def undo(self):
        if self.regions:
            self.regions.pop()
            self.draw()

    def clear(self):
        self.regions.clear()
        self.draw()

    def finish(self, accepted):
        self.win.destroy()
        self.callback(self.regions if accepted else None)


class GuideOverlay:
    """An interactive border around one capture region."""
    def __init__(self, owner, index):
        self.owner = owner
        self.index = index
        self.drag_origin = None
        self.win = tk.Toplevel(owner.root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-transparentcolor", "#ff00ff")
        self.canvas = tk.Canvas(self.win, bg="#ff00ff", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<ButtonPress-1>", self.press)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        self.canvas.bind("<Motion>", self.hover)
        self.draw()

    def draw(self):
        r = self.owner.regions[self.index]
        x, y, w, h = (r[k] for k in ("left", "top", "width", "height"))
        left, top = max(0, x-10), max(0, y-10)
        right = min(self.owner.screen_w, x+w+10)
        bottom = min(self.owner.screen_h, y+h+10)
        self.win.geometry(f"{right-left}x{bottom-top}+{left}+{top}")
        self.canvas.delete("all")
        x1 = max(1, x-left-3)
        y1 = max(1, y-top-3)
        x2 = min(right-left-2, x+w-left+3)
        y2 = min(bottom-top-2, y+h-top+3)
        self.canvas.create_rectangle(x1, y1, x2, y2, outline="#00ef9a", width=3)
        for cx, cy in ((x1,y1), (x2,y1), (x1,y2), (x2,y2)):
            self.canvas.create_rectangle(cx-4, cy-4, cx+4, cy+4,
                                         fill="#00ef9a", outline="#123a30", width=1)

    def corner(self, event):
        r = self.owner.regions[self.index]
        x, y, w, h = (r[k] for k in ("left", "top", "width", "height"))
        horizontal = "l" if abs(event.x_root-x) <= 15 else "r" if abs(event.x_root-x-w) <= 15 else ""
        vertical = "t" if abs(event.y_root-y) <= 15 else "b" if abs(event.y_root-y-h) <= 15 else ""
        return vertical + horizontal if horizontal and vertical else "move"

    def hover(self, event):
        self.canvas.configure(cursor="fleur" if self.corner(event) == "move" else "crosshair")

    def press(self, event):
        self.drag_origin = (event.x_root, event.y_root, dict(self.owner.regions[self.index]), self.corner(event))
        self.canvas.grab_set()

    def drag(self, event):
        if not self.drag_origin:
            return
        px, py, r, mode = self.drag_origin
        dx, dy = event.x_root-px, event.y_root-py
        x, y, w, h = (r[k] for k in ("left", "top", "width", "height"))
        if mode == "move":
            x = max(0, min(self.owner.screen_w-w, x+dx))
            y = max(0, min(self.owner.screen_h-h, y+dy))
        else:
            right, bottom = x+w, y+h
            if "l" in mode:
                x = max(0, min(right-8, x+dx))
            if "r" in mode:
                right = min(self.owner.screen_w, max(x+8, right+dx))
            if "t" in mode:
                y = max(0, min(bottom-8, y+dy))
            if "b" in mode:
                bottom = min(self.owner.screen_h, max(y+8, bottom+dy))
            w, h = right-x, bottom-y
        self.owner.regions[self.index] = dict(left=x, top=y, width=w, height=h)
        self.owner.version += 1
        self.draw()

    def release(self, event):
        if self.drag_origin:
            self.drag_origin = None
            self.canvas.grab_release()
            self.owner.persist_guides()

    def destroy(self):
        self.win.destroy()


class App:
    def __init__(self, root):
        self.root = root
        root.title("決鬥王卡牌辨識")
        root.geometry("440x260")
        self.screen_w = root.winfo_screenwidth()
        self.screen_h = root.winfo_screenheight()
        self.regions = []
        for r in load_settings():
            x = min(r["left"], max(0, self.screen_w-8))
            y = min(r["top"], max(0, self.screen_h-8))
            self.regions.append(dict(left=x, top=y, width=min(r["width"], self.screen_w-x),
                                     height=min(r["height"], self.screen_h-y)))
        self.guides = []
        self.guides_visible = True
        self.events = queue.Queue()
        self.enabled = threading.Event()
        self.closed = threading.Event()
        self.index = None
        self.choices = ()
        self.results = {}
        self.version = 0
        self.status = tk.StringVar(value="正在載入卡牌資料……")
        self.count = tk.StringVar(value=f"已設定 {len(self.regions)} 個辨識區域")
        frame = ttk.Frame(root, padding=14)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="決鬥王卡牌辨識", font=("Microsoft JhengHei", 16, "bold")).pack(anchor="w")
        ttk.Label(frame, textvariable=self.count).pack(anchor="w", pady=6)
        row = ttk.Frame(frame)
        row.pack(fill="x")
        ttk.Button(row, text="框選區域", command=self.select_regions).pack(side="left", padx=3)
        self.toggle = ttk.Button(row, text="開始自動辨識", command=self.toggle_scan)
        self.toggle.pack(side="left", padx=3)
        ttk.Button(row, text="效果視窗", command=self.show_effects).pack(side="left", padx=3)
        self.guide_button = ttk.Button(frame, text="隱藏框線", command=self.toggle_guides)
        self.guide_button.pack(anchor="w", pady=6)
        ttk.Label(frame, text="拖曳框線移動，拖曳四角調整大小。").pack(anchor="w")
        ttk.Label(frame, textvariable=self.status, wraplength=400).pack(anchor="w", pady=10)
        self.effects = tk.Toplevel(root)
        self.effects.title("卡牌效果")
        self.effects.geometry("460x540")
        self.effects.protocol("WM_DELETE_WINDOW", self.effects.withdraw)
        self.effects.attributes("-topmost", True)
        self.opacity_timer = None
        self.opacity = tk.DoubleVar(value=load_opacity() * 100)
        self.opacity_label = tk.StringVar(value=f"{self.opacity.get():.0f}%")
        self.effects.attributes("-alpha", self.opacity.get() / 100)
        top = ttk.Frame(self.effects, padding=8)
        top.pack(fill="x")
        self.query = tk.StringVar()
        entry = ttk.Entry(top, textvariable=self.query)
        entry.pack(side="left", fill="x", expand=True)
        entry.bind("<Return>", lambda e: self.manual_search())
        ttk.Button(top, text="手動查卡", command=self.manual_search).pack(side="left", padx=4)
        transparency = ttk.Frame(self.effects, padding=(8, 0, 8, 8))
        transparency.pack(fill="x")
        ttk.Label(transparency, text="不透明度").pack(side="left", padx=(0, 6))
        ttk.Scale(transparency, from_=35, to=100, variable=self.opacity,
                  command=self.change_opacity).pack(side="left", fill="x", expand=True)
        ttk.Label(transparency, textvariable=self.opacity_label, width=5).pack(side="left", padx=6)
        ttk.Button(transparency, text="重設", command=self.reset_opacity).pack(side="left")
        self.output = tk.Text(self.effects, wrap="word", font=("Microsoft JhengHei", 11))
        scroll = ttk.Scrollbar(self.effects, command=self.output.yview)
        self.output.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.output.pack(fill="both", expand=True)
        self.display("請先設定辨識區域，或輸入日文卡名查詢。")
        root.protocol("WM_DELETE_WINDOW", self.close)
        threading.Thread(target=self.load_data, daemon=True).start()
        threading.Thread(target=self.scan_worker, daemon=True).start()
        root.after(100, self.poll)
        root.after(200, self.refresh_guides)

    def display(self, text):
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.insert("1.0", text)
        self.output.configure(state="disabled")

    def reset_opacity(self):
        self.opacity.set(100)
        self.change_opacity(100)

    def change_opacity(self, value):
        percent = max(35.0, min(100.0, float(value)))
        self.opacity_label.set(f"{percent:.0f}%")
        self.effects.attributes("-alpha", percent / 100)
        if self.opacity_timer is not None:
            self.root.after_cancel(self.opacity_timer)
        self.opacity_timer = self.root.after(500, self.persist_opacity)

    def persist_opacity(self):
        self.opacity_timer = None
        try:
            save_settings(self.regions, self.opacity.get() / 100)
        except OSError as exc:
            self.status.set("設定無法儲存：" + str(exc))

    def show_effects(self):
        self.effects.deiconify()
        self.effects.lift()

    def load_data(self):
        try:
            response = requests.get(DATA_URL, timeout=90)
            response.raise_for_status()
            self.events.put(("loaded", build_index(response.json())))
        except Exception as exc:
            self.events.put(("error", "卡牌資料載入失敗：" + str(exc)))

    def poll(self):
        if self.closed.is_set():
            return
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "loaded":
                    self.index = value
                    self.choices = tuple(value)
                    self.status.set(f"已載入 {len(value)} 個卡名。")
                elif kind == "error":
                    self.status.set(value)
                elif kind == "ocr_error":
                    self.enabled.clear()
                    self.toggle.configure(text="開始自動辨識")
                    self.status.set(value)
                elif kind == "results":
                    version, names = value
                    if self.enabled.is_set() and version == self.version:
                        self.results = names
                        self.render_results()
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def clear_guides(self):
        for guide in self.guides:
            guide.destroy()
        self.guides = []

    def refresh_guides(self):
        self.clear_guides()
        if self.guides_visible:
            self.guides = [GuideOverlay(self, i) for i in range(len(self.regions))]

    def toggle_guides(self):
        self.guides_visible = not self.guides_visible
        self.guide_button.configure(text="隱藏框線" if self.guides_visible else "顯示框線")
        self.refresh_guides()

    def persist_guides(self):
        try:
            save_settings(self.regions, self.opacity.get() / 100)
            self.status.set("辨識框位置與大小已儲存。")
        except OSError as exc:
            self.status.set("設定無法儲存：" + str(exc))

    def select_regions(self):
        self.enabled.clear()
        self.toggle.configure(text="開始自動辨識")
        self.clear_guides()
        self.root.withdraw()
        self.effects.withdraw()
        self.root.after(350, self.open_selector)

    def open_selector(self):
        try:
            with mss.mss() as capture:
                image = capture_region(capture, primary_monitor())
            RegionSelector(self.root, image, self.regions, self.finish_selector)
        except Exception as exc:
            self.root.deiconify()
            self.effects.deiconify()
            self.refresh_guides()
            messagebox.showerror("框選失敗", str(exc), parent=self.root)

    def finish_selector(self, regions):
        self.root.deiconify()
        self.effects.deiconify()
        if regions is None:
            self.refresh_guides()
            return
        self.version += 1
        self.regions = regions
        self.refresh_guides()
        self.results = {}
        self.count.set(f"已設定 {len(regions)} 個辨識區域")
        try:
            save_settings(regions, self.opacity.get() / 100)
            self.status.set("區域已儲存，請開始辨識。")
        except OSError as exc:
            self.status.set("設定無法儲存：" + str(exc))

    def toggle_scan(self):
        if self.enabled.is_set():
            self.enabled.clear()
            self.toggle.configure(text="開始自動辨識")
            self.status.set("辨識已暫停。")
            return
        if not self.index or not self.regions:
            self.status.set("請等待資料載入並先框選至少一個區域。")
            return
        self.version += 1
        self.enabled.set()
        self.toggle.configure(text="暫停辨識")
        self.status.set("自動辨識中……")

    def scan_worker(self):
        checked = False
        cache = {}
        with ThreadPoolExecutor(max_workers=3) as pool:
            while not self.closed.is_set():
                if not self.enabled.wait(0.2):
                    cache.clear()
                    continue
                try:
                    if not checked:
                        configure_tesseract()
                        checked = True
                    version = self.version
                    regions = list(self.regions)
                    index, choices = self.index, self.choices
                    with mss.mss() as capture:
                        monitor = next((m for m in capture.monitors[1:]
                                        if m["left"] == 0 and m["top"] == 0), None)
                        if monitor is None:
                            raise RuntimeError("無法取得主螢幕範圍")
                        screen = capture_region(capture, monitor)
                    pending = {}
                    names = {}
                    for i, region in enumerate(regions):
                        x, y, w, h = (region[k] for k in ("left", "top", "width", "height"))
                        geometry = (x, y, w, h)
                        image = screen.crop((x, y, x+w, y+h))
                        signature = image_signature(image)
                        old = cache.get(i)
                        if old and old[0] == geometry and not image_changed(old[1], signature):
                            if old[2]:
                                names[i] = old[2]
                            continue
                        pending[i] = (geometry, signature, pool.submit(read_name, image))
                    for i, (geometry, signature, future) in pending.items():
                        raw = future.result()
                        key = match_ocr(raw, index, choices)
                        cache[i] = (geometry, signature, key)
                        if key:
                            names[i] = key
                    cache = {i: value for i, value in cache.items() if i < len(regions)}
                    if self.enabled.is_set() and version == self.version:
                        self.events.put(("results", (version, names)))
                    else:
                        cache.clear()
                    self.closed.wait(0.35)
                except Exception as exc:
                    cache.clear()
                    self.enabled.clear()
                    self.events.put(("ocr_error", "辨識失敗：" + str(exc)))
                    self.closed.wait(0.2)

    def render_results(self):
        blocks = []
        for i in sorted(self.results):
            cards = self.index.get(self.results[i], [])
            if cards:
                card = cards[0]
                blocks.append(f"區域 {i+1}  {card['name']}\n{effect_text(card)}")
        self.display("\n\n".join(blocks) if blocks else "目前沒有可靠的卡名比對結果。")

    def manual_search(self):
        if not self.index:
            self.display("資料庫尚未載入。")
            return
        query = normalize(self.query.get())
        if not query:
            return
        exact = match_name(self.query.get(), self.index)
        keys = [exact] if exact else [hit[0] for hit in process.extract(query, list(self.index), limit=5)]
        blocks = []
        for key in keys:
            for card in self.index[key][:3]:
                blocks.append(card["name"] + "\n" + effect_text(card))
        self.display("\n\n".join(blocks) or "找不到卡牌。")

    def close(self):
        if self.opacity_timer is not None:
            self.root.after_cancel(self.opacity_timer)
            self.persist_opacity()
        self.closed.set()
        self.enabled.set()
        self.root.destroy()


def main():
    if os.name == "nt":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except (AttributeError, OSError):
            pass
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        try:
            configure_tesseract()
        except Exception:
            sys.exit(1)
    else:
        main()
