"""Single-window Japanese to Traditional Chinese screen translator."""
import ctypes
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import json
import os
from pathlib import Path
import queue
import re
import shutil
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import mss
from PIL import Image, ImageChops, ImageStat, ImageTk, ImageOps
import pytesseract

VERSION = "2.2"
SETTINGS = Path(os.environ.get("APPDATA", str(Path.home()))) / "DuelCardReader" / "settings.json"
JAPANESE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")


def resource_path(name):
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / name


def capture_region(capture, region):
    shot = capture.grab(region)
    return Image.frombytes("RGB", shot.size, shot.rgb)


def primary_monitor():
    with mss.mss() as capture:
        for monitor in capture.monitors[1:]:
            if monitor["left"] == 0 and monitor["top"] == 0:
                return dict(monitor)
    raise RuntimeError("無法取得主螢幕範圍")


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


def image_signature(image):
    return ImageOps.grayscale(image).resize((96, 32), Image.Resampling.BILINEAR)


def image_changed(previous, current):
    diff = ImageChops.difference(previous, current)
    strong = sum(diff.histogram()[24:])
    return ImageStat.Stat(diff).mean[0] > 2.0 or strong > 45


def paragraphs_from_data(data):
    """Group OCR words into paragraphs using block, paragraph and line positions."""
    groups = {}
    for i, raw in enumerate(data.get("text", [])):
        word = str(raw).strip()
        if not word:
            continue
        try:
            if float(data["conf"][i]) < 0:
                continue
            group = (data["block_num"][i], data["par_num"][i])
            line = data["line_num"][i]
            top, height = int(data["top"][i]), int(data["height"][i])
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        lines = groups.setdefault(group, {})
        entry = lines.setdefault(line, {"words": [], "top": top, "height": height})
        entry["words"].append(word)
        entry["top"] = min(entry["top"], top)
        entry["height"] = max(entry["height"], height)
    paragraphs = []
    for lines in groups.values():
        current = []
        previous = None
        for line in lines.values():
            text = "".join(line["words"]).strip()
            if previous and line["top"] - (previous["top"] + previous["height"]) > max(8, previous["height"] * 0.8):
                if current and JAPANESE.search("".join(current)):
                    paragraphs.append("".join(current))
                current = []
            current.append(text)
            previous = line
        text = "".join(current).strip()
        if text and JAPANESE.search(text):
            paragraphs.append(text)
    return paragraphs


def read_paragraphs(image):
    gray = ImageOps.autocontrast(ImageOps.grayscale(image))
    if gray.height < 90:
        scale = min(4, max(2, 90 // max(1, gray.height)))
        gray = gray.resize((gray.width * scale, gray.height * scale), Image.Resampling.LANCZOS)
    if gray.height >= 90 and max(gray.size) < 1200:
        gray = gray.resize((gray.width * 2, gray.height * 2), Image.Resampling.LANCZOS)
    def recognize(mode):
        return pytesseract.image_to_data(gray, lang="jpn", config=f"--psm {mode}",
                                         output_type=pytesseract.Output.DICT, timeout=12)
    data = recognize(6)
    paragraphs = paragraphs_from_data(data)
    if not paragraphs:
        data = recognize(11)
        paragraphs = paragraphs_from_data(data)
    return paragraphs


def split_text(text, limit=140):
    sentences = re.findall(r".*?[。！？!?](?:[」』])?|.+$", text, flags=re.DOTALL)
    chunks = []
    current = ""
    for sentence in sentences:
        if current and len(current) + len(sentence) > limit:
            chunks.append(current)
            current = ""
        while len(sentence) > limit:
            chunks.append(sentence[:limit])
            sentence = sentence[limit:]
        current += sentence
    if current:
        chunks.append(current)
    return chunks


class LocalTranslator:
    def __init__(self):
        import numpy as np
        import onnxruntime as ort
        import sentencepiece as spm
        from opencc import OpenCC
        model = resource_path("translation_model")
        self.np = np
        self.source = spm.SentencePieceProcessor(model_file=str(model / "source.spm"))
        self.target = spm.SentencePieceProcessor(model_file=str(model / "target.spm"))
        self.vocab = json.loads((model / "vocab.json").read_text(encoding="utf-8"))
        self.tokens = {int(v): k for k, v in self.vocab.items()}
        self.meta = json.loads((model / "tokens.json").read_text(encoding="utf-8"))
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.encoder = ort.InferenceSession(str(model / "encoder.onnx"), sess_options=options,
                                            providers=["CPUExecutionProvider"])
        self.decoder = ort.InferenceSession(str(model / "decoder.onnx"), sess_options=options,
                                            providers=["CPUExecutionProvider"])
        self.cc = OpenCC("s2twp")

    @lru_cache(maxsize=1024)
    def translate(self, text):
        chunks = split_text(text)
        output = []
        for chunk in chunks:
            pieces = self.source.encode(chunk, out_type=str)
            ids = [self.vocab.get(p, self.meta["unk"]) for p in pieces] + [self.meta["eos"]]
            source = self.np.array([ids], dtype=self.np.int64)
            mask = self.np.ones_like(source)
            hidden = self.encoder.run(None, {"input_ids": source, "attention_mask": mask})[0]
            sequence = [self.meta["start"]]
            for _ in range(min(128, max(24, len(ids) * 3))):
                decoder_ids = self.np.array([sequence], dtype=self.np.int64)
                logits = self.decoder.run(None, {"decoder_ids": decoder_ids,
                    "encoder_hidden": hidden, "attention_mask": mask})[0]
                next_id = int(self.np.argmax(logits[0]))
                if next_id == self.meta["eos"]:
                    break
                sequence.append(next_id)
            specials = {self.meta["start"], self.meta["eos"], self.meta["unk"]}
            result = [self.tokens.get(i, "") for i in sequence[1:] if i not in specials]
            output.append(self.target.decode(result))
        return self.cc.convert("".join(output))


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
        ttk.Label(bar, text="拖曳框選每張卡的日文文字區域").pack(side="left", padx=6)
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
        root.title(f"日文翻譯工具 {VERSION}")
        root.geometry("560x650")
        root.minsize(420, 390)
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
        self.engine = None
        self.results = {}
        self.version = 0
        self.opacity_timer = None
        self.status = tk.StringVar(value="正在載入本機翻譯模型……")
        self.opacity = tk.DoubleVar(value=load_opacity() * 100)
        self.opacity_label = tk.StringVar(value=f"{self.opacity.get():.0f}%")
        self.original = tk.BooleanVar(value=True)
        self.topmost = tk.BooleanVar(value=True)
        root.attributes("-topmost", True)
        root.attributes("-alpha", self.opacity.get()/100)
        frame = ttk.Frame(root, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="日文 → 繁體中文", font=("Microsoft JhengHei", 16, "bold")).pack(anchor="w")
        row = ttk.Frame(frame)
        row.pack(fill="x", pady=8)
        ttk.Button(row, text="框選區域", command=self.select_regions).pack(side="left", padx=3)
        self.toggle = ttk.Button(row, text="開始翻譯", command=self.toggle_scan)
        self.toggle.pack(side="left", padx=3)
        self.guide_button = ttk.Button(row, text="隱藏框線", command=self.toggle_guides)
        self.guide_button.pack(side="left", padx=3)
        options = ttk.Frame(frame)
        options.pack(fill="x")
        ttk.Checkbutton(options, text="顯示日文原文", variable=self.original,
                        command=self.render_results).pack(side="left")
        ttk.Checkbutton(options, text="視窗置頂", variable=self.topmost,
                        command=lambda: root.attributes("-topmost", self.topmost.get())).pack(side="left", padx=8)
        alpha = ttk.Frame(frame)
        alpha.pack(fill="x", pady=6)
        ttk.Label(alpha, text="不透明度").pack(side="left")
        ttk.Scale(alpha, from_=35, to=100, variable=self.opacity,
                  command=self.change_opacity).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Label(alpha, textvariable=self.opacity_label, width=5).pack(side="left")
        ttk.Label(frame, text="拖曳框線移動，拖曳四角調整大小。").pack(anchor="w")
        ttk.Label(frame, textvariable=self.status, wraplength=510).pack(anchor="w", pady=6)
        test_row = ttk.Frame(frame)
        test_row.pack(fill="x", pady=(0, 6))
        self.test_text = tk.StringVar()
        test_entry = ttk.Entry(test_row, textvariable=self.test_text)
        test_entry.pack(side="left", fill="x", expand=True)
        test_entry.bind("<Return>", lambda e: self.manual_translate())
        ttk.Button(test_row, text="測試輸入翻譯", command=self.manual_translate).pack(side="left", padx=4)
        body = ttk.Frame(frame)
        body.pack(fill="both", expand=True)
        self.output = tk.Text(body, wrap="word", font=("Microsoft JhengHei", 11), padx=8, pady=8)
        scroll = ttk.Scrollbar(body, command=self.output.yview)
        self.output.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.output.pack(fill="both", expand=True)
        self.display("框選日文文字後，按「開始翻譯」。")
        root.protocol("WM_DELETE_WINDOW", self.close)
        threading.Thread(target=self.load_model, daemon=True).start()
        threading.Thread(target=self.scan_worker, daemon=True).start()
        root.after(100, self.poll)
        root.after(200, self.refresh_guides)

    def display(self, text):
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.insert("1.0", text)
        self.output.configure(state="disabled")

    def change_opacity(self, value):
        percent = max(35.0, min(100.0, float(value)))
        self.opacity_label.set(f"{percent:.0f}%")
        self.root.attributes("-alpha", percent/100)
        if self.opacity_timer is not None:
            self.root.after_cancel(self.opacity_timer)
        self.opacity_timer = self.root.after(500, self.persist_settings)

    def persist_settings(self):
        self.opacity_timer = None
        try:
            save_settings(self.regions, self.opacity.get()/100)
        except OSError as exc:
            self.status.set("設定無法儲存：" + str(exc))

    def load_model(self):
        try:
            self.events.put(("loaded", LocalTranslator()))
        except Exception as exc:
            self.events.put(("error", "翻譯模型載入失敗：" + str(exc)))

    def poll(self):
        if self.closed.is_set():
            return
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "loaded":
                    self.engine = value
                    self.status.set("翻譯模型已就緒。請框選日文文字。")
                elif kind == "error":
                    self.status.set(value)
                elif kind == "scan_error":
                    self.enabled.clear()
                    self.toggle.configure(text="開始翻譯")
                    self.status.set(value)
                elif kind == "manual":
                    source, translated = value
                    self.display(f"日文原文\n{source}\n\n繁中翻譯\n{translated or '模型未產生翻譯。'}")
                    self.status.set("手動翻譯完成。")
                elif kind == "manual_error":
                    self.status.set(value)
                elif kind == "results":
                    version, results = value
                    if self.enabled.is_set() and version == self.version:
                        count = sum(len(items) for items in results.values())
                        self.status.set(f"已翻譯 {count} 段。" if count else
                                        "未辨識到日文。請框住清晰的日文文字，並確認遊戲畫面可擷取。")
                        if results != self.results:
                            self.results = results
                            self.render_results()
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def render_results(self):
        blocks = []
        for i in sorted(self.results):
            lines = [f"區域 {i+1}"]
            for japanese, chinese in self.results[i]:
                if self.original.get():
                    lines.append(japanese)
                lines.append("繁中翻譯")
                lines.append(chinese or "模型未產生翻譯。")
                lines.append("")
            blocks.append("\n".join(lines).strip())
        self.display("\n\n".join(blocks) or "目前沒有辨識到日文。")

    def manual_translate(self):
        source = self.test_text.get().strip()
        if not source:
            self.status.set("請先輸入日文，例如 ありがとうございます。")
            return
        if not self.engine:
            self.status.set("翻譯模型尚未就緒。")
            return
        self.enabled.clear()
        self.version += 1
        self.toggle.configure(text="開始翻譯")
        self.status.set("正在測試翻譯……")
        def run():
            try:
                self.events.put(("manual", (source, self.engine.translate(source))))
            except Exception as exc:
                self.events.put(("manual_error", "翻譯失敗：" + str(exc)))
        threading.Thread(target=run, daemon=True).start()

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
        self.persist_settings()
        self.status.set("辨識框位置與大小已儲存。")

    def select_regions(self):
        self.enabled.clear()
        self.toggle.configure(text="開始翻譯")
        self.clear_guides()
        self.root.withdraw()
        self.root.after(350, self.open_selector)

    def open_selector(self):
        try:
            with mss.mss() as capture:
                image = capture_region(capture, primary_monitor())
            RegionSelector(self.root, image, self.regions, self.finish_selector)
        except Exception as exc:
            self.root.deiconify()
            self.refresh_guides()
            messagebox.showerror("框選失敗", str(exc), parent=self.root)

    def finish_selector(self, regions):
        self.root.deiconify()
        if regions is not None:
            self.version += 1
            self.regions = regions
            self.results = {}
            self.render_results()
            self.persist_settings()
            self.status.set("區域已儲存，請開始翻譯。")
        self.refresh_guides()

    def toggle_scan(self):
        if self.enabled.is_set():
            self.enabled.clear()
            self.toggle.configure(text="開始翻譯")
            self.status.set("翻譯已暫停。")
            return
        if not self.engine or not self.regions:
            self.status.set("請等待模型載入並先框選至少一個區域。")
            return
        self.version += 1
        self.enabled.set()
        self.toggle.configure(text="暫停翻譯")
        self.status.set("自動翻譯中……")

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
                    with mss.mss() as capture:
                        monitor = next((m for m in capture.monitors[1:]
                                        if m["left"] == 0 and m["top"] == 0), None)
                        if monitor is None:
                            raise RuntimeError("無法取得主螢幕範圍")
                        screen = capture_region(capture, monitor)
                    pending, results = {}, {}
                    for i, region in enumerate(regions):
                        x, y, w, h = (region[k] for k in ("left", "top", "width", "height"))
                        geometry = (x, y, w, h)
                        image = screen.crop((x, y, x+w, y+h))
                        signature = image_signature(image)
                        old = cache.get(i)
                        if old and old[0] == geometry and not image_changed(old[1], signature):
                            results[i] = old[2]
                        else:
                            pending[i] = (geometry, signature, pool.submit(read_paragraphs, image))
                    for i, (geometry, signature, future) in pending.items():
                        paragraphs = future.result()
                        translated = [(p, self.engine.translate(p)) for p in paragraphs]
                        cache[i] = (geometry, signature, translated)
                        results[i] = translated
                    cache = {i: v for i, v in cache.items() if i < len(regions)}
                    if self.enabled.is_set() and version == self.version:
                        self.events.put(("results", (version, results)))
                    else:
                        cache.clear()
                    self.closed.wait(0.35)
                except Exception as exc:
                    cache.clear()
                    self.enabled.clear()
                    self.events.put(("scan_error", "翻譯失敗：" + str(exc)))
                    self.closed.wait(0.2)

    def close(self):
        if self.opacity_timer is not None:
            self.root.after_cancel(self.opacity_timer)
            self.persist_settings()
        self.closed.set()
        self.enabled.set()
        self.root.destroy()


def main():
    if os.name == "nt":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except (AttributeError, OSError):
            pass
    if "--self-test" in sys.argv:
        try:
            configure_tesseract()
            translator = LocalTranslator()
            result = translator.translate("ありがとうございます。")
            if sys.stdout:
                print("Translation self-test:", ascii(result))
            if not re.search(r"[\u4e00-\u9fff]{2}", result) or re.search(r"[\u3040-\u30ff]", result):
                raise RuntimeError("翻譯模型未產生預期的中文：" + result)
        except Exception as exc:
            if sys.stderr:
                print(str(exc), file=sys.stderr)
            sys.exit(1)
        return
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
