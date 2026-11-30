"""Word index built from pdfspine `rawdict` characters.

Two clean-ups the raw text layer needs for BPS documents:

* **Fake bold / shadow text** – many BPS PDFs draw the same glyph twice, offset by
  ~0.5 pt. A naive extractor reads "66..334422" instead of "6.342". We drop a glyph
  when the same character was already placed within `DUP_TOL` points.
* **Rotated text / watermarks** – only horizontal, left-to-right lines are kept.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

DUP_TOL = 1.2  # points: glyph shadows are usually offset by 0.3-0.6 pt


@dataclass(slots=True)
class Word:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    size: float
    ocr: bool = False  # read by OCR: the box is approximate, neighbouring columns may be glued together
    font: str = ""  # font name in the PDF ("" for OCR): tells the English text from the Indonesian (language.py)
    english: bool = False  # set in an English font (language.mark_english_words): left out of the output text

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def h(self) -> float:
        return self.y1 - self.y0


class _GlyphGrid:
    """Spatial hash used to detect duplicated glyphs."""

    def __init__(self) -> None:
        self.cells: dict[tuple[str, int, int], list[tuple[float, float]]] = {}

    def seen(self, c: str, x: float, y: float) -> bool:
        gx, gy = int(x // DUP_TOL), int(y // DUP_TOL)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for px, py in self.cells.get((c, gx + dx, gy + dy), ()):
                    if abs(px - x) <= DUP_TOL and abs(py - y) <= DUP_TOL:
                        return True
        self.cells.setdefault((c, gx, gy), []).append((x, y))
        return False


def page_words(page) -> list[Word]:
    """Horizontal words of a pdfspine page, shadows removed, reading order."""
    raw = page.get_text("rawdict")
    grid = _GlyphGrid()
    # (baseline, x0, y0, x1, y1, char, size, font); spaces are kept as word separators
    glyphs: list[tuple[float, float, float, float, float, str, float, str]] = []
    for block in raw.get("blocks", []):
        for line in block.get("lines", []):
            dx, dy = line.get("dir", (1.0, 0.0))
            if abs(dy) > 0.05 or dx <= 0:
                continue
            for span in line.get("spans", []):
                size = float(span.get("size") or 10.0)
                # italic is part of the font's identity: English is often the italic of the same face
                italic = bool(int(span.get("flags") or 0) & 2) or bool(re.search(r"Italic|Oblique|It$", str(span.get("font") or "")))
                font = str(span.get("font") or "") + (" (italic)" if italic else "")
                for ch in span.get("chars", []):
                    c = ch.get("c")
                    if not c:
                        continue
                    x0, y0, x1, y1 = ch["bbox"]
                    ox, oy = ch.get("origin", (x0, y1))
                    if not c.isspace() and grid.seen(c, ox, oy):
                        continue
                    glyphs.append((oy, x0, y0, x1, y1, c, size, font))
    return _glyph_words(glyphs)


def _glyph_words(glyphs: list) -> list[Word]:
    """Group glyphs by baseline, then split into words on spaces and gaps."""
    glyphs.sort(key=lambda g: (g[0], g[1]))
    rows: list[list] = []
    for g in glyphs:
        if rows and abs(rows[-1][0][0] - g[0]) <= max(0.8, 0.2 * g[6]):
            rows[-1].append(g)
        else:
            rows.append([g])
    words: list[Word] = []
    for row in rows:
        row.sort(key=lambda g: g[1])
        cur: list = []

        def emit(glyphs: list) -> None:
            words.append(Word(min(g[1] for g in glyphs), min(g[2] for g in glyphs), max(g[3] for g in glyphs),
                              max(g[4] for g in glyphs), "".join(g[5] for g in glyphs), glyphs[0][6],
                              font=Counter(g[7] for g in glyphs).most_common(1)[0][0]))  # most of its letters

        def flush() -> None:
            if not cur:
                return
            # "Tabel/Continued" set in two fonts (Indonesian / English): two words, split after the slash
            slash = next((k for k, g in enumerate(cur) if g[5] == "/"), -1)
            left, right = cur[: slash + 1], cur[slash + 1 :]
            if 0 < slash and right and Counter(g[7] for g in left).most_common(1)[0][0] != \
                    Counter(g[7] for g in right).most_common(1)[0][0]:
                emit(left)
                emit(right)
            else:
                emit(cur)
            cur.clear()

        for g in row:
            if g[5].isspace():
                flush()
                continue
            if cur and g[1] - cur[-1][3] > max(1.0, 0.25 * g[6]):
                flush()
            cur.append(g)
        flush()
    words.sort(key=lambda w: (round(w.cy, 0), w.x0))
    return words


OCR_DPI = 300
# OCR confuses letters and digits inside numbers: "1O" -> "10", "I9" -> "19", "0.,49" -> "0,49"
_OCR_NUMLIKE = re.compile(r"^[\dOoIl|.,()\-–]+$")
_OCR_FIX = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1", "|": "1"})
_CJK = re.compile(r"[\u2e80-\u9fff\uac00-\ud7af]")  # the multilingual model sometimes answers in CJK glyphs
_SEPARATORS = ":;|!•·'\"`~_"  # typewriter column separators (":") and specks
# fragments of the diagonal watermark "http://lampung.bps.go.id" printed over every page
_WATERMARK = re.compile(r"https?|ttps?[:/]|\bbps\b|\.bps|bps\.|go\.id|/lamp", re.I)


def _ocr_token(t: str) -> str:
    t = unicodedata.normalize("NFKC", t).replace("。", ".").strip()
    t = _CJK.sub("", t)
    if _WATERMARK.search(t):
        return ""
    t = t.strip(_SEPARATORS)  # "1.:" -> "1.", ":" -> ""
    t = re.sub(r"^([Tt][Aa][Bb][Ee])[1I|]\b", lambda m: m.group(1) + ("L" if m.group(1).isupper() else "l"), t)  # "Tabe1"
    if _OCR_NUMLIKE.match(t) and sum(c.isdigit() for c in t) >= max(1, len(t) // 2):
        t = t.translate(_OCR_FIX)
        t = re.sub(r"(?<=\d)[.,]{2,}(?=\d)", ",", t)
    return t


def sideways(page) -> bool:
    """A scan turned 90 degrees (wide tables in the 1970s editions): its text lines run up the page, so a
    low-resolution render has many ink/no-ink changes across its columns and few across its rows."""
    import pdfspine

    try:
        pix = page.get_pixmap(matrix=pdfspine.Matrix(0.4, 0.4), alpha=False, colorspace=pdfspine.csGRAY)
    except Exception:
        return False
    w, h, s = pix.width, pix.height, pix.samples
    rows = [0] * h
    cols = [0] * w
    for y in range(h):
        line = s[y * w:(y + 1) * w]
        for x, v in enumerate(line):
            if v < 110:
                rows[y] += 1
                cols[x] += 1
    if sum(rows) < 150:
        return False

    def changes(v: list[int]) -> int:
        top = max(v) or 1
        on = [c > 0.04 * top for c in v]
        return sum(1 for a, b in zip(on, on[1:]) if a != b)

    r, c = changes(rows), changes(cols)
    return c >= 15 and c > 1.8 * r


def ocr_page(page, dpi: int = OCR_DPI):
    """OCR words of a page, turned upright first when the scan lies sideways. Returns (words, back) where
    `back` maps a rect in the words' frame to the page (None when the page was read as it is)."""
    try:
        scan = page.get_text_layer_profile().get("image_coverage", 0) > 0.5
    except Exception:
        scan = False
    if not scan or not sideways(page):  # only scans lie sideways; charts and outlined text do not
        return ocr_words(page, dpi), None
    best = None
    for turn in (90, 270):  # the printed table may be turned either way; keep the reading with more numbers
        words, back = ocr_words(page, dpi, turn)
        nums = sum(1 for w in words if any(c.isdigit() for c in w.text) and not re.search(r"[A-Za-z]{2}", w.text))
        if best is None or nums > best[0]:
            best = (nums, words, back)
        if nums >= 15:
            break
    return best[1], best[2]


def ocr_words(page, dpi: int = OCR_DPI, turn: int = 0):
    """Words of a page without a usable text layer (scans, text converted to outlines), read by pdfspine's
    built-in PaddleOCR. OCR boxes are padded, so the font size is estimated from the box height.
    With `turn`, the page is read rotated by that many degrees and (words, matrix back to the page) is returned."""
    if turn:
        before = page.rotation
        page.set_rotation((before + turn) % 360)
        try:
            back = page.derotation_matrix
            words = ocr_words(page, dpi)
        finally:
            page.set_rotation(before)
        return words, back
    tp = page.get_textpage_ocr(dpi=dpi, full=True)
    out: list[Word] = []
    for x0, y0, x1, y1, text, *_ in tp.extractWORDS():
        raw = unicodedata.normalize("NFKC", text)
        # "3.:Maret" (number, separator, label read as one token): split it where the separators are
        pieces = [(m.start(), m.group()) for m in re.finditer(r"[^:;]+", raw)] if re.search(r"[\w.)][:;]+\w", raw) else [(0, raw)]
        step = (x1 - x0) / max(1, len(raw))
        for start, piece in pieces:
            t = _ocr_token(piece)
            if t:
                a = x0 + step * start
                out.append(Word(a, y0, min(x1, a + step * len(piece)), y1, t, 0.5 * (y1 - y0), True))
    out.sort(key=lambda w: (round(w.cy, 0), w.x0))
    return out


def text_layer_usable(page, words: list[Word]) -> bool:
    """False for a scan or a page whose text was converted to outlines: almost no text, but the page is
    covered by an image or by many drawn shapes. Such pages need OCR."""
    chars = sum(len(w.text) for w in words if not w.text.lower().startswith(("http", "www")))
    if chars >= 40:
        return True
    try:
        prof = page.get_text_layer_profile()
    except Exception:
        return True
    return not (prof.get("image_coverage", 0) > 0.5 or prof.get("drawing_count", 0) > 150)


def words_in(words: list[Word], rect: tuple[float, float, float, float], pad: float = 0.0) -> list[Word]:
    x0, y0, x1, y1 = rect
    return [w for w in words if x0 - pad <= w.cx <= x1 + pad and y0 - pad <= w.cy <= y1 + pad]


def join_words(words: list[Word]) -> str:
    """Join words into cell text: visual lines top-to-bottom, words left-to-right."""
    if not words:
        return ""
    ws = sorted(words, key=lambda w: (w.cy, w.x0))
    lines: list[list[Word]] = []
    for w in ws:
        if lines and abs(lines[-1][0].cy - w.cy) <= max(2.0, 0.4 * w.h):
            lines[-1].append(w)
        else:
            lines.append([w])
    parts = [" ".join(x.text for x in sorted(ln, key=lambda w: w.x0)) for ln in lines]
    text = " ".join(parts)
    # re-join words hyphenated across lines: "Peri- kanan" -> "Perikanan"
    return _dehyphen(text)


def _dehyphen(s: str) -> str:
    import re

    return re.sub(r"(\w)- (\w)", lambda m: m.group(1) + m.group(2) if m.group(2).islower() else m.group(0), s)
