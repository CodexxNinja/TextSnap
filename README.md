<div align="center">

# ◈ TextSnap

**Offline Image-to-Text Desktop Studio**  
Turn screenshots, scans, and photos into clean, editable text — privately and locally.

[![Python](https://img.shields.io/badge/Python-3.10%2B-4F46E5?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/downloads/)
[![CustomTkinter](https://img.shields.io/badge/UI-CustomTkinter-1E293B?style=for-the-badge)](https://github.com/TomSchimansky/CustomTkinter)
[![Tesseract](https://img.shields.io/badge/Engine-Tesseract_OCR-059669?style=for-the-badge)](https://github.com/tesseract-ocr/tesseract)
[![Privacy](https://img.shields.io/badge/Mode-100%25_Offline-334155?style=for-the-badge)](#privacy--accuracy-notes)

</div>

---

## Overview

**TextSnap** is a lightweight, offline Windows desktop application built with Python and CustomTkinter that extracts editable text from printed documents, screenshots, dark-mode captures, colored-ink notes, and handwritten text. It pairs a high-contrast **Midnight Navy, Indigo & Emerald** workspace with adaptive image preprocessing, a hybrid Tesseract + EasyOCR pipeline, smooth UI animations, and one-click exports to Clipboard, `.txt`, and `.docx`.

### Highlights

- **100% Private & Local** — No cloud APIs, telemetry, or external uploads; all processing stays on your machine.
- **Hybrid Multi-Type OCR** — Automatically pairs multi-PSM Tesseract (`PSM 3 / 6 / 11`) with neural EasyOCR fallback for handwriting, colored ink, and complex scenes.
- **Dark-Mode & Colored-Ink Aware** — Automatically inverts dark backgrounds and preserves blue/colored pen strokes via CLAHE local contrast.
- **Top Horizontal Navbar** — Workflow controls, preprocessing selection, and export buttons in one unified bar.
- **Responsive Background OCR** — Runs preprocessing and OCR off the UI thread so animations and controls stay fluid.
- **Smooth Visual Feedback** — Window fade-in, preview crossfade reveal, eased progress bar, pulsing status pill, border glow highlights, and animated word/character counters.
- **Instant Editing & Export** — Edit extracted text directly in the right pane, copy to clipboard, or export to `.txt` / formatted `.docx`.

---

## Processing Pipeline

```mermaid
flowchart LR
    A["Image File<br/>(PNG, JPG, BMP, GIF, TIFF, WEBP)"] --> B["Pillow Loader<br/>RGB Normalization"]
    B --> C{"Preprocessing Mode"}
    C -->|Original / Grayscale| D["Raw RGB / Luminance"]
    C -->|Enhanced| E["Auto-Invert + Ink-Preserve<br/>+ CLAHE + Sharpen"]
    C -->|Black & White| F["Auto-Invert + CLAHE<br/>+ Adaptive Threshold"]
    C -->|Handwriting / Scene| G["CLAHE + Stroke Preserve"]
    D & E & F & G --> H["Tesseract Multi-PSM<br/>(PSM 3, 6, 11 + Otsu)"]
    H -->|Low Confidence / Empty| I["Neural EasyOCR Fallback<br/>(Line-Grouped)"]
    H -->|Confident Match| J["Editable Text Pane<br/>(Live Word & Char Count)"]
    I --> J
    J --> K["Export<br/>Clipboard • .TXT • .DOCX"]
```

---

## Preprocessing Modes

Choose the mode from the **PREPROCESSING** dropdown in the top navbar based on your source image:

| Mode | Pipeline | Best For |
| :--- | :--- | :--- |
| **Original** | Unmodified RGB copy | Clean digital screenshots with crisp typography |
| **Grayscale** | Color-to-gray luminance conversion | Colored backgrounds or subtle gradients |
| **Enhanced (recommended)** | Auto-invert dark backgrounds → Color-ink preservation → CLAHE local contrast → Unsharp mask | Scanned pages, dark-mode screenshots, colored pen, and photos |
| **Black & white** | Auto-invert dark backgrounds → CLAHE → Gaussian adaptive thresholding | High-contrast documents, receipts, and uneven lighting |
| **Handwriting / Scene** | Color-ink preservation → CLAHE → Gentle stroke reinforcement + neural EasyOCR | Handwritten notes, cursive text, signs, and stylized fonts |

---

## Tech Stack & Supported Formats

| Component | Details |
| :--- | :--- |
| **Platform** | Windows 10 / 11 (Python `3.10+`) |
| **GUI Framework** | `customtkinter >= 5.2.2` |
| **Image Processing** | `Pillow >= 10.0.0`, `opencv-python >= 4.8.0` |
| **OCR Engines** | Tesseract OCR (`pytesseract >= 0.3.10`) + Neural Fallback (`easyocr >= 1.7.0`) |
| **Document Export** | `python-docx >= 1.1.0` |
| **Supported Inputs** | `.png`, `.jpg`, `.jpeg`, `.bmp`, `.gif`, `.tif`, `.tiff`, `.webp` |
| **Export Formats** | Clipboard (`Copy Text`), Plain Text (`.txt`), Microsoft Word (`.docx`) |

---

## Quick Start (Windows)

### 1. Prerequisites

1. **Python 3.10+** — Download from [python.org](https://www.python.org/downloads/) and check **Add Python to PATH** during installation.
2. **Tesseract OCR** — Install the Windows binary from [UB-Mannheim Tesseract Wiki](https://github.com/UB-Mannheim/tesseract/wiki) (default path: `C:\Program Files\Tesseract-OCR\tesseract.exe`).

### 2. Installation

Open a terminal in the project root folder and run:

```bat
py -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
```

### 3. Launch

```bat
python app.py
```

---

## How to Use

1. **Select an Image** — Click **＋ Select Image** in the top navbar to open a supported image file.
2. **Choose Preprocessing** — Pick a mode from **PREPROCESSING** (defaults to **Enhanced (recommended)**) and verify the live preview on the left.
3. **Extract Text** — Click **✦ Extract Text** to run Tesseract OCR in the background.
4. **Review & Edit** — Refine the extracted text directly in the **Extracted Text** panel on the right; the word and character counter updates live.
5. **Export** — Use the **EXPORT** buttons in the top navbar:
   - **Copy Text** — Copies the current text to your system clipboard.
   - **Save .TXT** — Saves UTF-8 plain text (`ocr_output.txt`).
   - **Save .DOCX** — Saves a formatted Word document (`ocr_output.docx`) with Calibri styling and `0.75"` top/bottom margins.
6. **Reset** — Click **Clear** to reset the image preview, text area, and progress bar.

---

## Troubleshooting

### Tesseract Not Found

If **TextSnap** reports that Tesseract OCR was not found:

1. Verify `tesseract.exe` is installed (typically `C:\Program Files\Tesseract-OCR\tesseract.exe`).
2. Either add its folder to your Windows system `PATH`, **or** uncomment and update line 55 in [`app.py`](app.py):

```python
pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
```

---

## Project Structure

```text
.
├── app.py               # TextSnap GUI, preprocessing pipeline, OCR worker, and exporters
├── requirements.txt     # Python dependencies
├── README.md            # Project documentation
└── .gitignore           # Git ignore rules
```

---

## Privacy & Accuracy Notes

- **Zero Network Calls** — Images and extracted text never leave your device.
- **Input Quality Matters** — Recognition accuracy depends on image resolution, lighting, skew, and font clarity.
- **Printed Text Focus** — Tesseract is optimized for clear printed text (`eng` default); handwritten text recognition is limited.
