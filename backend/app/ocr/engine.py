"""OCR: PDF/image -> text + confidence.

Strategy: PDFs with a real text layer are read directly (confidence 100). Everything else is rasterised and
OCR'd with Tesseract on several preprocessed variants; the variant with the best score wins. The score is the
mean word confidence, which also drives the human-review decision.
"""
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import pymupdf
import pytesseract

from app.config import settings

pytesseract.pytesseract.tesseract_cmd = settings.tesseract_cmd


@dataclass
class OcrResult:
    text: str
    confidence: float          # 0-100, mean word confidence
    method: str                # text_layer | tesseract:<variant>
    pages: int


def _rotate(img, angle):
    h, w = img.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(img, M, (w, h), flags=cv2.INTER_LINEAR, borderValue=255)


def _flatten_lighting(gray):
    bg = cv2.medianBlur(gray, 51)
    return cv2.divide(gray, bg, scale=255)


def _estimate_skew(binary):
    """Angle (degrees) that makes text rows sharpest, searched on a small copy."""
    small = cv2.resize(255 - binary, None, fx=0.4, fy=0.4, interpolation=cv2.INTER_AREA)
    angles = np.arange(-6, 6.1, 0.5)
    scores = [np.var(_rotate(small, a).sum(axis=1)) for a in angles]
    return float(angles[int(np.argmax(scores))])


def variants(img_bgr):
    """Yield (name, image) preprocessing variants."""
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY) if img_bgr.ndim == 3 else img_bgr
    yield "raw", gray
    flat = _flatten_lighting(gray)
    _, otsu = cv2.threshold(flat, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    yield "flat", flat
    ang = _estimate_skew(otsu)
    yield "flat_deskew", _rotate(flat, ang)
    yield "binary_deskew", _rotate(otsu, ang)


def _tesseract(img, psm=6):
    cfg = f"--psm {psm}"
    data = pytesseract.image_to_data(img, lang=settings.ocr_lang, config=cfg, output_type=pytesseract.Output.DICT)
    words, confs, lines = [], [], {}
    for i, w in enumerate(data["text"]):
        w = w.strip()
        c = float(data["conf"][i])
        if not w or c < 0:
            continue
        words.append(w)
        confs.append(c)
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        lines.setdefault(key, []).append(w)
    text = "\n".join(" ".join(ws) for _, ws in sorted(lines.items()))
    conf = float(np.mean(confs)) if confs else 0.0
    # tiny outputs are untrustworthy even when "confident"
    if len(words) < 15:
        conf *= len(words) / 15
    return text, conf


def _page_lines(page, tol=3.0):
    """Rebuild visual lines from word boxes so table rows stay on one line (like OCR output)."""
    words = sorted(page.get_text("words"), key=lambda w: ((w[1] + w[3]) / 2, w[0]))
    lines, cur, cur_y = [], [], None
    for w in words:
        yc = (w[1] + w[3]) / 2
        if cur and abs(yc - cur_y) > tol:
            lines.append(cur)
            cur = []
        if not cur:
            cur_y = yc
        cur.append(w)
    if cur:
        lines.append(cur)
    return "\n".join(" ".join(w[4] for w in sorted(l, key=lambda w: w[0])) for l in lines)


def _load_images(path: Path, dpi=200):
    if path.suffix.lower() == ".pdf":
        doc = pymupdf.open(path)
        text_layer = "\n".join(_page_lines(p) for p in doc).strip()
        imgs = []
        for page in doc:
            pix = page.get_pixmap(dpi=dpi)
            arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
            imgs.append(cv2.cvtColor(arr, cv2.COLOR_RGB2BGR) if pix.n >= 3 else cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR))
        return text_layer, imgs
    img = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"cannot read image {path}")
    return "", [img]


def ocr_file(path, force_ocr: bool = False) -> OcrResult:
    path = Path(path)
    layer, imgs = _load_images(path)
    if layer and len(layer) > 40 and not force_ocr:
        return OcrResult(layer, 100.0, "text_layer", len(imgs))
    texts, confs, methods = [], [], []
    for img in imgs:
        best = ("", -1.0, "")
        for name, v in variants(img):
            t, c = _tesseract(v)
            if c > best[1]:
                best = (t, c, name)
            if c >= 90:          # good enough, skip remaining variants (saves time)
                break
        texts.append(best[0])
        confs.append(best[1])
        methods.append(best[2])
    return OcrResult("\n\n".join(texts), float(np.mean(confs)), "tesseract:" + ",".join(methods), len(imgs))


def _tesseract_ok() -> bool:
    try:
        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False
