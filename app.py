"""
TextSnap
Offline image-to-text desktop application.

Requirements:
    pip install -r requirements.txt

Also install the Tesseract OCR engine on Windows:
    https://github.com/UB-Mannheim/tesseract/wiki

Then, if Tesseract is not on PATH, set pytesseract.pytesseract.tesseract_cmd below.
"""

import os
import queue
import threading
import warnings
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image, ImageOps, ImageFilter, ImageEnhance
import pytesseract
from docx import Document
from docx.shared import Inches, Pt

try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None
    np = None

try:
    import easyocr
except ImportError:
    easyocr = None


APP_TITLE = "TextSnap"
SUPPORTED_IMAGES = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".webp")
PREPROCESS_MODES = [
    "Original",
    "Grayscale",
    "Enhanced (recommended)",
    "Black & white",
    "Handwriting / Scene",
]

# Midnight Navy, Indigo & Emerald Studio Palette
PALETTE = {
    "navy": "#1E293B",
    "navy_soft": "#334155",
    "indigo": "#4F46E5",
    "indigo_dark": "#3730A3",
    "indigo_soft": "#E0E7FF",
    "emerald": "#059669",
    "emerald_dark": "#047857",
    "emerald_soft": "#D1FAE5",
    "bg": "#EAEEF6",
    "card": "#FFFFFF",
    "well": "#F4F6FB",
    "border": "#D4DCEB",
    "ink": "#0F172A",
    "muted": "#475569",
    "error": "#DC2626",
}

# If Tesseract is not on PATH, uncomment and edit this line:
# pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"


def _hex_to_rgb(color: str) -> tuple[int, int, int]:
    """Convert a #RRGGBB hex string into an (R, G, B) tuple."""
    color = color.lstrip("#")
    return tuple(int(color[i:i + 2], 16) for i in (0, 2, 4))


def _lerp_color(start_hex: str, end_hex: str, t: float) -> str:
    """Linearly interpolate between two hex colors for t in [0, 1]."""
    t = max(0.0, min(1.0, t))
    r1, g1, b1 = _hex_to_rgb(start_hex)
    r2, g2, b2 = _hex_to_rgb(end_hex)
    r = round(r1 + (r2 - r1) * t)
    g = round(g1 + (g2 - g1) * t)
    b = round(b1 + (b2 - b1) * t)
    return f"#{r:02x}{g:02x}{b:02x}"


class TextSnap(ctk.CTk):
    """Main desktop window for TextSnap."""

    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1280x820")
        self.minsize(1060, 660)
        ctk.set_appearance_mode("light")
        ctk.set_default_color_theme("blue")

        self.configure(fg_color=PALETTE["bg"])

        self.original_image = None
        self.processed_image = None
        self.image_path = None
        self.preview_photo = None
        self.busy = False

        # Animation state & scheduled callback IDs
        self._jobs: dict[str, str] = {}
        self._progress_value = 0.0
        self._progress_target = 0.0
        self._pulse_step = 0
        self._easyocr_reader = None
        self._easyocr_lock = threading.Lock()
        self._ocr_queue: queue.Queue = queue.Queue()

        self._build_ui()
        self._show_empty_preview()
        self._start_fade_in()

    # ------------------------------------------------------------------
    # Animation utilities
    # ------------------------------------------------------------------
    def _cancel_job(self, name: str):
        job = self._jobs.pop(name, None)
        if job is not None:
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass

    def _schedule_job(self, name: str, delay_ms: int, callback):
        self._cancel_job(name)
        self._jobs[name] = self.after(delay_ms, callback)

    def destroy(self):
        for name in list(self._jobs.keys()):
            self._cancel_job(name)
        super().destroy()

    def _start_fade_in(self):
        """Smoothly fade the window in on startup."""
        try:
            self.attributes("-alpha", 0.0)
        except tk.TclError:
            return
        self._animate_alpha(0)

    def _animate_alpha(self, step: int):
        total_steps = 14
        progress = min(1.0, step / total_steps)
        eased = 1 - (1 - progress) ** 3
        try:
            self.attributes("-alpha", eased)
        except tk.TclError:
            return
        if step < total_steps:
            self._schedule_job("fade_in", 16, lambda: self._animate_alpha(step + 1))

    def _animate_progress_to(self, target: float):
        """Ease the progress bar smoothly toward a target value."""
        self._progress_target = max(0.0, min(1.0, target))
        self._step_progress()

    def _step_progress(self):
        diff = self._progress_target - self._progress_value
        if abs(diff) < 0.005:
            self._progress_value = self._progress_target
            self.progress.set(self._progress_value)
            self._cancel_job("progress")
            return
        self._progress_value += diff * 0.22
        self.progress.set(self._progress_value)
        self._schedule_job("progress", 16, self._step_progress)

    def _start_processing_pulse(self):
        """Animate status pill color and dots while OCR runs."""
        self._pulse_step = 0
        self._step_processing_pulse()

    def _step_processing_pulse(self):
        if not self.busy:
            self._cancel_job("pulse")
            return
        dots = "." * ((self._pulse_step // 6) % 4)
        phase = (self._pulse_step % 24) / 24.0
        wave = abs(2.0 * phase - 1.0)
        pill_bg = _lerp_color(PALETTE["navy_soft"], PALETTE["indigo"], wave)
        pill_border = _lerp_color(PALETTE["indigo_soft"], PALETTE["emerald_soft"], wave)
        self.status_pill.configure(fg_color=pill_bg, border_color=pill_border)
        self.status_label.configure(text=f"◐  Processing{dots}", text_color="#FFFFFF")
        self._pulse_step += 1
        self._schedule_job("pulse", 55, self._step_processing_pulse)

    def _stop_processing_pulse(self):
        self._cancel_job("pulse")
        self.status_pill.configure(fg_color=PALETTE["navy_soft"], border_color=PALETTE["indigo"])

    def _flash_card_border(self, widget: ctk.CTkFrame, highlight_color: str = PALETTE["indigo"]):
        """Briefly glow a card's border to confirm an action."""
        steps = 14

        def step(idx: int):
            t = idx / steps
            color = _lerp_color(highlight_color, PALETTE["border"], t)
            widget.configure(border_color=color)
            if idx < steps:
                self._schedule_job(f"border_{id(widget)}", 26, lambda: step(idx + 1))

        step(0)

    def _animate_char_count(self, target_chars: int, target_words: int):
        """Smoothly count up the word and character indicators after OCR."""
        steps = 12

        def step(idx: int):
            t = idx / steps
            eased = 1 - (1 - t) ** 2
            chars = round(target_chars * eased)
            words = round(target_words * eased)
            self.char_count.configure(text=f"{words:,} words  •  {chars:,} chars")
            if idx < steps:
                self._schedule_job("count_anim", 20, lambda: step(idx + 1))

        step(0)

    # ------------------------------------------------------------------
    # UI layout
    # ------------------------------------------------------------------
    def _build_ui(self):
        self.grid_rowconfigure(2, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self._build_header()
        self._build_navbar()
        self._build_workspace()
        self._build_footer()

    def _build_header(self):
        header = ctk.CTkFrame(self, fg_color=PALETTE["navy"], corner_radius=0, height=74)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_propagate(False)
        header.grid_columnconfigure(1, weight=1)

        brand = ctk.CTkFrame(header, fg_color="transparent")
        brand.grid(row=0, column=0, padx=24, pady=12, sticky="w")

        badge = ctk.CTkFrame(brand, fg_color=PALETTE["indigo"], corner_radius=12, width=42, height=42)
        badge.pack(side="left", padx=(0, 14))
        badge.pack_propagate(False)
        ctk.CTkLabel(
            badge, text="◈", font=ctk.CTkFont(size=21, weight="bold"),
            text_color="#FFFFFF"
        ).place(relx=0.5, rely=0.5, anchor="center")

        title_stack = ctk.CTkFrame(brand, fg_color="transparent")
        title_stack.pack(side="left")
        ctk.CTkLabel(
            title_stack, text="TextSnap",
            font=ctk.CTkFont(size=22, weight="bold"), text_color="#FFFFFF"
        ).pack(anchor="w")
        ctk.CTkLabel(
            title_stack, text="Captures text from images instantly",
            font=ctk.CTkFont(size=12), text_color="#CBD5E1"
        ).pack(anchor="w")

        self.status_pill = ctk.CTkFrame(
            header, fg_color=PALETTE["navy_soft"], border_width=1,
            border_color=PALETTE["indigo"], corner_radius=18
        )
        self.status_pill.grid(row=0, column=2, padx=24, pady=18, sticky="e")
        self.status_label = ctk.CTkLabel(
            self.status_pill, text="●  Ready", text_color=PALETTE["emerald_soft"],
            font=ctk.CTkFont(size=12, weight="bold")
        )
        self.status_label.pack(padx=14, pady=6)

    def _build_navbar(self):
        """Top horizontal navbar containing workflow actions, preprocessing mode, and exporting options."""
        navbar = ctk.CTkFrame(
            self, fg_color=PALETTE["card"], corner_radius=14,
            border_width=1, border_color=PALETTE["border"]
        )
        navbar.grid(row=1, column=0, sticky="ew", padx=18, pady=(14, 0))
        navbar.grid_columnconfigure(6, weight=1)

        self.select_btn = self._button(
            navbar, "＋  Select Image", self.select_image, variant="primary", height=36
        )
        self.select_btn.grid(row=0, column=0, padx=(14, 8), pady=10)

        self.extract_btn = self._button(
            navbar, "✦  Extract Text", self.extract_text, variant="emerald", height=36
        )
        self.extract_btn.grid(row=0, column=1, padx=(0, 8), pady=10)

        self._button(navbar, "Clear", self.clear_all, variant="ghost", height=36, width=72).grid(
            row=0, column=2, padx=(0, 12), pady=10
        )

        self._v_sep(navbar, col=3)

        ctk.CTkLabel(
            navbar, text="PREPROCESSING", text_color=PALETTE["muted"],
            font=ctk.CTkFont(size=10, weight="bold")
        ).grid(row=0, column=4, padx=(0, 8), pady=10)

        self.preprocess_var = tk.StringVar(value="Enhanced (recommended)")
        self.preprocess_menu = ctk.CTkOptionMenu(
            navbar, variable=self.preprocess_var, values=PREPROCESS_MODES,
            width=184, height=34, corner_radius=8,
            fg_color=PALETTE["well"], button_color=PALETTE["indigo"],
            button_hover_color=PALETTE["indigo_dark"], text_color=PALETTE["ink"],
            dropdown_fg_color=PALETTE["card"], dropdown_hover_color=PALETTE["indigo_soft"],
            dropdown_text_color=PALETTE["ink"], command=self.update_preview
        )
        self.preprocess_menu.grid(row=0, column=5, padx=(0, 12), pady=10)

        # Spacer in column 6 pushes exporting options to the right
        self._v_sep(navbar, col=7)

        ctk.CTkLabel(
            navbar, text="EXPORT", text_color=PALETTE["muted"],
            font=ctk.CTkFont(size=10, weight="bold")
        ).grid(row=0, column=8, padx=(0, 8), pady=10)

        self.copy_btn = self._button(
            navbar, "Copy Text", self.copy_text, variant="secondary", height=34, width=92
        )
        self.copy_btn.grid(row=0, column=9, padx=(0, 8), pady=10)

        self._button(
            navbar, "Save .TXT", self.save_txt, variant="secondary", height=34, width=90
        ).grid(row=0, column=10, padx=(0, 8), pady=10)

        self._button(
            navbar, "Save .DOCX", self.save_docx, variant="indigo_soft", height=34, width=100
        ).grid(row=0, column=11, padx=(0, 14), pady=10)

    def _build_workspace(self):
        panels = ctk.CTkFrame(self, fg_color="transparent")
        panels.grid(row=2, column=0, sticky="nsew", padx=18, pady=12)
        panels.grid_rowconfigure(0, weight=1)
        panels.grid_columnconfigure((0, 1), weight=1, uniform="panels")

        self._build_preview_card(panels)
        self._build_text_card(panels)

    def _build_preview_card(self, parent):
        self.preview_card = ctk.CTkFrame(
            parent, fg_color=PALETTE["card"], corner_radius=16,
            border_width=1, border_color=PALETTE["border"]
        )
        self.preview_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        head = ctk.CTkFrame(self.preview_card, fg_color="transparent")
        head.pack(fill="x", padx=18, pady=(14, 10))
        ctk.CTkLabel(
            head, text="Image Preview", font=ctk.CTkFont(size=16, weight="bold"),
            text_color=PALETTE["ink"]
        ).pack(side="left")

        info_pill = ctk.CTkFrame(
            head, fg_color=PALETTE["well"], corner_radius=12,
            border_width=1, border_color=PALETTE["border"]
        )
        info_pill.pack(side="right")
        self.image_info = ctk.CTkLabel(
            info_pill, text="No image selected", text_color=PALETTE["muted"],
            font=ctk.CTkFont(size=11)
        )
        self.image_info.pack(padx=10, pady=3)

        self.preview_frame = ctk.CTkFrame(
            self.preview_card, fg_color=PALETTE["well"], corner_radius=12,
            border_width=1, border_color=PALETTE["border"]
        )
        self.preview_frame.pack(fill="both", expand=True, padx=16, pady=(0, 14))
        self.preview_label = ctk.CTkLabel(self.preview_frame, text="", text_color=PALETTE["muted"])
        self.preview_label.pack(fill="both", expand=True, padx=10, pady=10)

    def _build_text_card(self, parent):
        self.text_card = ctk.CTkFrame(
            parent, fg_color=PALETTE["card"], corner_radius=16,
            border_width=1, border_color=PALETTE["border"]
        )
        self.text_card.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

        head = ctk.CTkFrame(self.text_card, fg_color="transparent")
        head.pack(fill="x", padx=18, pady=(14, 10))
        ctk.CTkLabel(
            head, text="Extracted Text", font=ctk.CTkFont(size=16, weight="bold"),
            text_color=PALETTE["ink"]
        ).pack(side="left")

        count_pill = ctk.CTkFrame(
            head, fg_color=PALETTE["well"], corner_radius=12,
            border_width=1, border_color=PALETTE["border"]
        )
        count_pill.pack(side="right")
        self.char_count = ctk.CTkLabel(
            count_pill, text="0 words  •  0 chars", text_color=PALETTE["muted"],
            font=ctk.CTkFont(size=11)
        )
        self.char_count.pack(padx=10, pady=3)

        self.text_area = ctk.CTkTextbox(
            self.text_card, corner_radius=12, border_width=1,
            border_color=PALETTE["border"], fg_color=PALETTE["well"],
            text_color=PALETTE["ink"], font=ctk.CTkFont(size=13), wrap="word"
        )
        self.text_area.pack(fill="both", expand=True, padx=16, pady=(0, 14))
        self.text_area.bind("<KeyRelease>", self._update_char_count)

    def _build_footer(self):
        """Compact bottom progress bar."""
        footer = ctk.CTkFrame(
            self, fg_color=PALETTE["card"], corner_radius=12,
            border_width=1, border_color=PALETTE["border"]
        )
        footer.grid(row=3, column=0, sticky="ew", padx=18, pady=(0, 16))
        footer.grid_columnconfigure(0, weight=1)

        self.progress = ctk.CTkProgressBar(
            footer, height=8, corner_radius=4,
            fg_color=PALETTE["indigo_soft"], progress_color=PALETTE["indigo"]
        )
        self.progress.grid(row=0, column=0, sticky="ew", padx=(16, 14), pady=12)
        self.progress.set(0)

        self.progress_label = ctk.CTkLabel(
            footer, text="Ready to extract", text_color=PALETTE["muted"],
            font=ctk.CTkFont(size=11, weight="bold")
        )
        self.progress_label.grid(row=0, column=1, padx=(0, 16))

    # ------------------------------------------------------------------
    # UI helpers
    # ------------------------------------------------------------------
    def _v_sep(self, parent, col: int):
        ctk.CTkFrame(parent, fg_color=PALETTE["border"], width=1, height=24).grid(
            row=0, column=col, padx=(0, 12), pady=10
        )

    def _button(self, parent, text: str, command, variant: str = "secondary",
                height: int = 36, width: int | None = None):
        styles = {
            "primary": (PALETTE["indigo"], PALETTE["indigo_dark"], "#FFFFFF", 0, PALETTE["indigo"], "bold"),
            "emerald": (PALETTE["emerald"], PALETTE["emerald_dark"], "#FFFFFF", 0, PALETTE["emerald"], "bold"),
            "indigo_soft": (PALETTE["indigo_soft"], "#C7D2FE", PALETTE["indigo_dark"], 1, "#A5B4FC", "bold"),
            "secondary": (PALETTE["card"], PALETTE["well"], PALETTE["ink"], 1, PALETTE["border"], "bold"),
            "ghost": (PALETTE["well"], "#E2E8F0", PALETTE["muted"], 1, PALETTE["border"], "normal"),
        }
        fg, hover, txt, bw, bc, weight = styles[variant]
        kwargs = {
            "text": text,
            "command": command,
            "height": height,
            "corner_radius": 9,
            "fg_color": fg,
            "hover_color": hover,
            "text_color": txt,
            "border_width": bw,
            "border_color": bc,
            "font": ctk.CTkFont(size=12, weight=weight),
        }
        if width is not None:
            kwargs["width"] = width
        return ctk.CTkButton(parent, **kwargs)

    def _set_status(self, text: str, color: str):
        self.status_label.configure(text=text, text_color=color)

    # ------------------------------------------------------------------
    # Image preview & preprocessing
    # ------------------------------------------------------------------
    def _show_empty_preview(self):
        self._cancel_job("preview_reveal")
        # CTkLabel.configure(image=None) leaves the underlying tk.Label image set; clear it explicitly.
        if hasattr(self.preview_label, "_label"):
            self.preview_label._label.configure(image="")
        self.preview_label.configure(
            image=None,
            text="▧\n\nSelect an image to preview\nSupported: PNG, JPG, BMP, GIF, TIFF, WEBP",
            font=ctk.CTkFont(size=14), text_color=PALETTE["muted"], compound="top"
        )

    def select_image(self):
        path = filedialog.askopenfilename(
            title="Select an image",
            filetypes=[
                ("Image files", "*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp"),
                ("All files", "*.*"),
            ]
        )
        if not path:
            return
        try:
            with Image.open(path) as image:
                image.seek(0)
                self.original_image = image.convert("RGB")
            self.image_path = path
            w, h = self.original_image.size
            self.image_info.configure(text=f"{os.path.basename(path)}  •  {w}×{h}")
            self.update_preview()
            self._set_status("●  Image loaded", PALETTE["emerald_soft"])
            self.progress_label.configure(text="Image ready for extraction")
            self._flash_card_border(self.preview_card, PALETTE["indigo"])
        except Exception as exc:
            messagebox.showerror("Could not open image", str(exc))

    def _preprocess(self, image: Image.Image, mode: str | None = None) -> Image.Image:
        mode = mode or self.preprocess_var.get()
        if mode == "Original":
            return image.copy()

        rgb = image.convert("RGB")
        if cv2 is not None and np is not None:
            return self._preprocess_cv(rgb, mode)
        return self._preprocess_pil(rgb, mode)

    def _preprocess_pil(self, rgb: Image.Image, mode: str) -> Image.Image:
        gray = ImageOps.grayscale(rgb)
        if mode == "Grayscale":
            return gray
        if sum(gray.getdata()) / max(1, gray.width * gray.height) < 110:
            gray = ImageOps.invert(gray)
        if mode == "Black & white":
            gray = ImageOps.autocontrast(gray)
            gray = ImageEnhance.Contrast(gray).enhance(1.6)
            return gray.point(lambda p: 255 if p > 150 else 0)
        # Enhanced / Handwriting fallback without erasing thin strokes
        enhanced = ImageOps.autocontrast(gray, cutoff=1)
        enhanced = ImageEnhance.Contrast(enhanced).enhance(1.5)
        return ImageEnhance.Sharpness(enhanced).enhance(1.4)

    def _preprocess_cv(self, rgb: Image.Image, mode: str) -> Image.Image:
        arr = np.array(rgb)
        if mode == "Grayscale":
            return Image.fromarray(cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY))

        # Preserve colored ink (e.g. blue/red pen) alongside luminance
        lum = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
        if float(np.mean(lum)) < 110.0:
            arr = 255 - arr
            lum = 255 - lum

        min_ch = np.min(arr, axis=2)
        ink_gray = cv2.addWeighted(lum, 0.55, min_ch, 0.45, 0)
        clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8)).apply(ink_gray)

        if mode == "Black & white":
            blur = cv2.GaussianBlur(clahe, (3, 3), 0)
            binary = cv2.adaptiveThreshold(
                blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 11
            )
            return Image.fromarray(binary)

        if mode == "Handwriting / Scene":
            # Keep thin cursive and pen strokes continuous without median erasure
            kernel = np.ones((2, 2), np.uint8)
            thickened = cv2.erode(clahe, kernel, iterations=1)
            blended = cv2.addWeighted(clahe, 0.65, thickened, 0.35, 0)
            return Image.fromarray(blended)

        # Enhanced (recommended): local contrast + gentle sharpening, safe for thin strokes
        blurred = cv2.GaussianBlur(clahe, (0, 0), 1.0)
        sharpened = cv2.addWeighted(clahe, 1.35, blurred, -0.35, 0)
        return Image.fromarray(sharpened)

    def _upscale_for_ocr(self, image: Image.Image, target_min_width: int = 1200) -> Image.Image:
        w, h = image.size
        if w >= target_min_width or w == 0 or h == 0:
            return image
        scale = min(2.5, target_min_width / w)
        new_size = (round(w * scale), round(h * scale))
        return image.resize(new_size, Image.Resampling.BICUBIC)

    def update_preview(self, *_):
        if self.original_image is None:
            return
        try:
            self._cancel_job("preview_reveal")
            self.processed_image = self._preprocess(self.original_image)
            preview = self.processed_image.copy()
            preview.thumbnail((540, 480), Image.Resampling.LANCZOS)
            target_rgb = preview.convert("RGB")
            backdrop = Image.new("RGB", target_rgb.size, _hex_to_rgb(PALETTE["well"]))

            steps = 6

            def reveal(idx: int):
                t = idx / steps
                eased = 1 - (1 - t) ** 2
                blended = target_rgb if idx == steps else Image.blend(backdrop, target_rgb, eased)
                photo = ctk.CTkImage(light_image=blended, dark_image=blended, size=blended.size)
                self.preview_label.configure(image=photo, text="")
                self.preview_photo = photo
                if idx < steps:
                    self._schedule_job("preview_reveal", 22, lambda: reveal(idx + 1))

            reveal(1)
        except Exception as exc:
            messagebox.showerror("Preview error", str(exc))

    # ------------------------------------------------------------------
    # OCR execution
    # ------------------------------------------------------------------
    def extract_text(self):
        if self.original_image is None:
            messagebox.showinfo("Select an image", "Please select an image before extracting text.")
            return
        if self.busy:
            return

        self.busy = True
        image_snapshot = self.original_image.copy()
        mode_snapshot = self.preprocess_var.get()
        self._animate_progress_to(0.2)
        self.progress_label.configure(text="Preparing image…")
        self._start_processing_pulse()
        while not self._ocr_queue.empty():
            try:
                self._ocr_queue.get_nowait()
            except queue.Empty:
                break
        threading.Thread(
            target=self._run_ocr,
            args=(image_snapshot, mode_snapshot),
            daemon=True,
        ).start()
        self._schedule_job("ocr_poll", 30, self._poll_ocr_queue)

    def _poll_ocr_queue(self):
        """Drain worker-thread OCR events on the main UI thread."""
        finished = False
        while True:
            try:
                kind, payload = self._ocr_queue.get_nowait()
            except queue.Empty:
                break
            if kind == "stage":
                msg, prog = payload
                self._on_ocr_stage(msg, prog)
            elif kind == "done":
                self._ocr_success(payload)
                finished = True
            elif kind == "error":
                self._ocr_error(payload)
                finished = True
        if not finished and self.busy:
            self._schedule_job("ocr_poll", 30, self._poll_ocr_queue)

    def _get_easyocr_reader(self):
        if easyocr is None:
            return None
        with self._easyocr_lock:
            if self._easyocr_reader is None:
                with warnings.catch_warnings():
                    warnings.filterwarnings("ignore", message=".*pin_memory.*")
                    self._easyocr_reader = easyocr.Reader(["en"], gpu=False, verbose=False)
            return self._easyocr_reader

    @staticmethod
    def _tesseract_with_score(image: Image.Image, psm: int) -> tuple[str, float, int]:
        """Run Tesseract with layout data and return (text, mean_conf, valid_words)."""
        data = pytesseract.image_to_data(
            image, lang="eng", config=f"--oem 3 --psm {psm}",
            output_type=pytesseract.Output.DICT
        )
        lines: dict[tuple[int, int, int], list[str]] = {}
        confs: list[float] = []
        valid_words = 0

        for idx, raw_word in enumerate(data.get("text", [])):
            word = (raw_word or "").strip()
            if not word:
                continue
            try:
                conf = float(data["conf"][idx])
            except (ValueError, TypeError):
                conf = -1.0
            if conf < 0:
                continue

            key = (
                int(data["block_num"][idx]),
                int(data["par_num"][idx]),
                int(data["line_num"][idx]),
            )
            lines.setdefault(key, []).append(word)
            confs.append(conf)
            alnum_len = sum(ch.isalnum() for ch in word)
            if alnum_len >= 2 or (alnum_len == 1 and word.lower() in ("a", "i")):
                valid_words += 1

        text = "\n".join(" ".join(words) for words in lines.values()).strip()
        mean_conf = sum(confs) / len(confs) if confs else 0.0
        return text, mean_conf, valid_words

    @staticmethod
    def _group_easyocr_lines(detections: list) -> tuple[str, float, int]:
        """Sort EasyOCR detections top-to-bottom and cluster them into readable lines."""
        items = []
        for bbox, text, conf in detections:
            cleaned = (text or "").strip()
            if not cleaned or conf < 0.08:
                continue
            ys = [pt[1] for pt in bbox]
            xs = [pt[0] for pt in bbox]
            y_center = sum(ys) / 4.0
            height = max(ys) - min(ys)
            x_left = min(xs)
            items.append((y_center, x_left, height, cleaned, float(conf)))

        if not items:
            return "", 0.0, 0

        items.sort(key=lambda item: item[0])
        line_groups: list[list[tuple]] = []
        for item in items:
            placed = False
            for group in line_groups:
                avg_y = sum(g[0] for g in group) / len(group)
                avg_h = sum(g[2] for g in group) / len(group)
                if abs(item[0] - avg_y) <= max(avg_h, item[2], 12.0) * 0.55:
                    group.append(item)
                    placed = True
                    break
            if not placed:
                line_groups.append([item])

        lines_out = []
        confs = []
        valid_words = 0
        for group in line_groups:
            group.sort(key=lambda item: item[1])
            line_text = " ".join(item[3] for item in group)
            lines_out.append(line_text)
            for item in group:
                confs.append(item[4] * 100.0)
                for token in item[3].split():
                    if sum(ch.isalnum() for ch in token) >= 2:
                        valid_words += 1

        mean_conf = sum(confs) / len(confs) if confs else 0.0
        return "\n".join(lines_out).strip(), mean_conf, valid_words

    def _run_ocr(self, source_image: Image.Image | None = None, mode: str | None = None):
        try:
            source_image = source_image or self.original_image
            mode = mode or self.preprocess_var.get()
            processed = self._preprocess(source_image, mode=mode)
            ocr_primary = self._upscale_for_ocr(processed)

            tess_attempts = [(ocr_primary, 3), (ocr_primary, 6)]
            if mode != "Black & white" and cv2 is not None and np is not None:
                arr = np.array(ocr_primary.convert("L"))
                if float(np.mean(arr)) < 110.0:
                    arr = 255 - arr
                _, otsu = cv2.threshold(arr, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
                tess_attempts.append((Image.fromarray(otsu), 6))
            tess_attempts.append((ocr_primary, 11))

            self._ocr_queue.put(("stage", ("Running Tesseract OCR…", 0.55)))

            best_tess = ("", 0.0, 0)  # (text, mean_conf, valid_words)
            tesseract_missing = False

            if mode != "Handwriting / Scene":
                try:
                    for cand, psm in tess_attempts:
                        text, conf, words = self._tesseract_with_score(cand, psm)
                        score = (words * 1.5) + conf if text else 0.0
                        best_score = (best_tess[2] * 1.5) + best_tess[1] if best_tess[0] else 0.0
                        if score > best_score:
                            best_tess = (text, conf, words)
                        if best_tess[2] >= 3 and best_tess[1] >= 75.0:
                            break
                except pytesseract.TesseractNotFoundError:
                    tesseract_missing = True

            # Use EasyOCR fallback for handwriting, colored ink, sparse scenes, or missing Tesseract
            needs_neural = (
                mode == "Handwriting / Scene"
                or tesseract_missing
                or not best_tess[0]
                or best_tess[1] < 68.0
                or best_tess[2] < 3
            )

            final_text = best_tess[0]
            if needs_neural and easyocr is not None:
                self._ocr_queue.put(("stage", ("Analyzing handwriting / complex text…", 0.78)))
                reader = self._get_easyocr_reader()
                rgb_input = self._upscale_for_ocr(source_image.convert("RGB"), target_min_width=800)
                if np is not None:
                    arr_rgb = np.array(rgb_input)
                    if float(np.mean(arr_rgb)) < 110.0:
                        arr_rgb = 255 - arr_rgb
                    with warnings.catch_warnings():
                        warnings.filterwarnings("ignore", message=".*pin_memory.*")
                        detections = reader.readtext(arr_rgb, detail=1)
                else:
                    detections = []
                easy_text, easy_conf, easy_words = self._group_easyocr_lines(detections)
                if easy_text:
                    if not best_tess[0] or tesseract_missing or mode == "Handwriting / Scene":
                        final_text = easy_text
                    elif easy_words > best_tess[2] or (best_tess[1] < 65.0 and easy_conf >= best_tess[1] * 0.6):
                        final_text = easy_text

            if tesseract_missing and not final_text:
                raise pytesseract.TesseractNotFoundError()

            self._ocr_queue.put(("done", final_text))
        except pytesseract.TesseractNotFoundError:
            self._ocr_queue.put((
                "error",
                "Tesseract OCR was not found.\n\nInstall Tesseract for Windows and ensure it is on PATH, "
                "or configure pytesseract.pytesseract.tesseract_cmd in app.py."
            ))
        except Exception as exc:
            self._ocr_queue.put(("error", str(exc)))

    def _on_ocr_stage(self, message: str = "Running OCR…", progress: float = 0.65):
        if self.busy:
            self._animate_progress_to(progress)
            self.progress_label.configure(text=message)

    def _ocr_success(self, result: str):
        cleaned = result.strip()
        self.text_area.delete("1.0", "end")
        self.text_area.insert("1.0", cleaned)
        self.busy = False
        self._stop_processing_pulse()
        self._animate_progress_to(1.0)
        self.progress_label.configure(text="Extraction complete")
        self._set_status("✓  Text extracted", PALETTE["emerald_soft"])
        self._flash_card_border(self.text_card, PALETTE["emerald"])
        self._animate_char_count(len(cleaned), len(cleaned.split()) if cleaned else 0)

    def _ocr_error(self, error: str):
        self.busy = False
        self._stop_processing_pulse()
        self._animate_progress_to(0.0)
        self.progress_label.configure(text="Extraction failed")
        self._set_status("✕  Error", "#FCA5A5")
        self._flash_card_border(self.text_card, PALETTE["error"])
        messagebox.showerror("OCR could not run", error)

    # ------------------------------------------------------------------
    # Text stats & export
    # ------------------------------------------------------------------
    def _update_char_count(self, *_):
        self._cancel_job("count_anim")
        content = self.text_area.get("1.0", "end-1c")
        chars = len(content)
        words = len(content.split()) if content.strip() else 0
        self.char_count.configure(text=f"{words:,} words  •  {chars:,} chars")

    def _get_text(self) -> str:
        return self.text_area.get("1.0", "end-1c").strip()

    def copy_text(self):
        text = self._get_text()
        if not text:
            messagebox.showinfo("Nothing to copy", "Extract or enter some text first.")
            return
        self.clipboard_clear()
        self.clipboard_append(text)
        self.copy_btn.configure(
            text="✓ Copied", fg_color=PALETTE["emerald"],
            hover_color=PALETTE["emerald_dark"], text_color="#FFFFFF",
            border_color=PALETTE["emerald"]
        )
        self._schedule_job(
            "copy_reset", 1400,
            lambda: self.copy_btn.configure(
                text="Copy Text", fg_color=PALETTE["card"],
                hover_color=PALETTE["well"], text_color=PALETTE["ink"],
                border_color=PALETTE["border"]
            )
        )

    def save_txt(self):
        text = self._get_text()
        if not text:
            messagebox.showinfo("Nothing to save", "Extract or enter some text first.")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".txt",
            filetypes=[("Text file", "*.txt")],
            initialfile="ocr_output.txt"
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as file:
                file.write(text)
            self._set_status("✓  TXT saved", PALETTE["emerald_soft"])
            self._flash_card_border(self.text_card, PALETTE["emerald"])
            messagebox.showinfo("Saved", f"Text file saved successfully:\n{path}")
        except Exception as exc:
            messagebox.showerror("Save failed", str(exc))

    def save_docx(self):
        text = self._get_text()
        if not text:
            messagebox.showinfo("Nothing to save", "Extract or enter some text first.")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".docx",
            filetypes=[("Word document", "*.docx")],
            initialfile="ocr_output.docx"
        )
        if not path:
            return
        try:
            document = Document()
            section = document.sections[0]
            section.top_margin = Inches(0.75)
            section.bottom_margin = Inches(0.75)
            title = document.add_heading("TextSnap — Extracted Text", level=1)
            title.style.font.name = "Calibri"
            for paragraph_text in text.splitlines():
                paragraph = document.add_paragraph(paragraph_text)
                paragraph.style.font.name = "Calibri"
                paragraph.style.font.size = Pt(11)
            document.save(path)
            self._set_status("✓  DOCX saved", PALETTE["emerald_soft"])
            self._flash_card_border(self.text_card, PALETTE["indigo"])
            messagebox.showinfo("Saved", f"Word document saved successfully:\n{path}")
        except Exception as exc:
            messagebox.showerror("Save failed", str(exc))

    def clear_all(self):
        self._cancel_job("preview_reveal")
        self._cancel_job("count_anim")
        self.original_image = None
        self.processed_image = None
        self.image_path = None
        self.image_info.configure(text="No image selected")
        self._show_empty_preview()
        self.preview_photo = None
        self.text_area.delete("1.0", "end")
        self._update_char_count()
        self._animate_progress_to(0.0)
        self.progress_label.configure(text="Ready to extract")
        self._set_status("●  Ready", PALETTE["emerald_soft"])
        self._flash_card_border(self.preview_card, PALETTE["indigo"])


if __name__ == "__main__":
    app = TextSnap()
    app.mainloop()
