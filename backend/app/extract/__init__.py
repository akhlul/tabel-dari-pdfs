"""Table extraction engines (all built on pdfspine; no PyMuPDF).

Engines
-------
auto     ruled tables from `lines`, then borderless `stream` tables for the rest
lines    pdfspine `find_tables(strategy="lines")` structure + de-duplicated words
stream   borderless tables from word geometry only
text     pdfspine `find_tables(strategy="text")` (raw, for comparison)
tatr     pdfspine `find_tables(strategy="vision", backend="tatr")` - optional, later
"""

from __future__ import annotations

import importlib.util
import os
import re
import time
from dataclasses import dataclass
from typing import Callable

import pdfspine

from .language import (drop_english_header_cells, drop_english_lines, drop_english_part, mark_english_words,
                       output_text, tidy)
from .lines import ruled_tables
from .quality import (
    clean_grid_merges,
    has_leader,
    is_value,
    looks_like_ocr_table,
    looks_like_table,
    prose_like,
    remove_thousands_separators,
)
from .stream import NOTE, TITLE, _lines, stream_tables
from .types import Rect, Table
from .words import Word, ocr_page, ocr_words, page_words, text_layer_usable


@dataclass
class Engine:
    id: str
    label: str
    description: str
    run: Callable[[object, list[Word], Rect | None], list[Table]]
    available: bool = True
    note: str = ""


def _overlap(a: Rect, b: Rect) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    area = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])) or 1.0
    return w * h / area


def _run_lines(page, words, clip):
    return [t for t in ruled_tables(page, words, clip) if looks_like_table(t.rows)]


def _run_stream(page, words, clip):
    return [t for t in stream_tables(words, clip) if clip or (looks_like_table(t.rows) and not prose_like(t.rows))]


def _run_text(page, words, clip):
    out = ruled_tables(page, words, clip, strategy="text")
    for t in out:
        t.engine = "text"
    return [t for t in out if clip or looks_like_table(t.rows)]


def _under_segmented(t: Table) -> bool:
    """A ruled frame around an open body: one cell swallowed many numbers."""
    return any(sum(1 for tok in c.split() if is_value(tok)) >= 4 for r in t.rows for c in r)


def _resegment(t: Table, words) -> Table:
    inner = stream_tables(words, t.bbox)
    if inner and len(inner[0].rows) > len(t.rows):
        inner[0].engine = "lines+stream"
        inner[0].bbox = t.bbox
        return inner[0]
    return t


CHAPTER = re.compile(r"\b(?:BAB|CHAPTER)\b")


def _banner(t: Table) -> bool:
    """A framed chapter opener or heading box ("BAB 9 | TRANSPORTASI DAN KOMUNIKASI"): words, no values."""
    values = sum(1 for r in t.rows for c in r if is_value(c))
    return values < 2 and (len(t.rows) <= 3 or any(CHAPTER.search(c) for r in t.rows for c in r))


def _run_auto(page, words, clip):
    ruled = [t for t in ruled_tables(page, words, clip) if looks_like_table(t.rows) and len(t.rows) >= 3]
    if not clip:
        ruled = [t for t in ruled if not _banner(t)]
    ruled = [_resegment(t, words) if _under_segmented(t) else t for t in ruled]
    if clip:
        if ruled:
            return ruled
        return stream_tables(words, clip)
    streams = [t for t in stream_tables(words, None, exclude=[t.bbox for t in ruled])
               if looks_like_table(t.rows) and not prose_like(t.rows)]
    streams = [s for s in streams if not any(_overlap(s.bbox, r.bbox) > 0.3 for r in ruled)]
    return ruled + streams


def _run_tatr(page, words, clip):
    kw = {"strategy": "vision", "backend": "tatr"}
    if clip:
        kw["clip"] = clip
    out = []
    for t in page.find_tables(**kw).tables:
        rows = [[c or "" for c in r] for r in t.extract()]
        out.append(Table(rows=rows, bbox=tuple(float(v) for v in t.bbox), engine="tatr"))
    return out


# pdfspine[tatr] pulls torch + transformers; models are fetched separately (see README)
_tatr_ok = all(importlib.util.find_spec(m) is not None for m in ("torch", "transformers"))

ENGINES: dict[str, Engine] = {
    e.id: e
    for e in [
        Engine("auto", "Automatic", "Ruled tables first, then tables without grid lines", _run_auto),
        Engine("lines", "Ruled Tables", "Tables drawn with grid lines", _run_lines),
        Engine("stream", "Borderless Tables", "Columns found from text alignment, for tables without grid lines", _run_stream),
        Engine("text", "Text Layout (Raw)", "pdfspine text strategy without clean-up, for comparison", _run_text),
        Engine(
            "tatr",
            "Table Transformer (AI)",
            "Vision model that recognises table structure from the page image",
            _run_tatr,
            available=_tatr_ok,
            note="" if _tatr_ok else 'Not installed. Run uv add "pdfspine[tatr]" in backend/ to enable it',
        ),
    ]
}


# a caption line starts with the keyword, optionally after "Lanjutan" / "Continued" (continuation pages)
CAPTION = re.compile(r"^(?:(?:Lanjutan|LANJUTAN|Sambungan|SAMBUNGAN|Continued|CONTINUED)\b[^\d]{0,40}?)?"
                     r"(?:Tabel|TABEL|Table|TABLE|Lampiran|LAMPIRAN|Appendix)\b")
CAPTION_NO = re.compile(r"^(?:\d+(?:\.\d+)*\.?|[IVX]+\.?|[A-Z]\.?)$")


def _caption_block(t: Table, words: list[Word]) -> str:
    """Multi-line caption right above the table. Handles the BPS layout where the label sits in its own
    column, left of the title text ("Tabel"/"Table" stacked over "1.1.1"; Indonesian + English lines):

        Tabel   1.1.1   Luas Daerah ... Menurut Kabupaten/Kota
        Table           di Provinsi Lampung, 2025
                        Total Area ... in Lampung Province, 2025
    """
    x0, y0, x1, _ = t.bbox
    near = [w for w in words if y0 - 140 <= w.cy < y0 and w.x1 > x0 - 40 and w.x0 < x1 + 40]
    lines = _lines(near)
    if not lines or y0 - lines[-1].y1 > 60:
        return ""
    # the contiguous block of lines ending at the table; its topmost caption line starts the caption
    start = None
    for k in range(len(lines) - 1, -1, -1):
        ln = lines[k]
        if k < len(lines) - 1:
            lh = max(ln.y1 - ln.y0, 8.0)
            if lines[k + 1].y0 - ln.y1 > 2.2 * lh:
                break
        if CAPTION.match(ln.text):
            start = k
    if start is None:
        return ""
    head = lines[start]
    cap = lines[start:]
    first = head.segs[0].text
    if len(head.segs) >= 2 and len(first) <= 40 and not re.search(r"\d", first.split()[-1]) \
            and head.segs[1].x0 - head.segs[0].x1 > 6:
        # label column: everything left of the title text column
        text_x = min((s.x0 for ln in cap for s in ln.segs if s.x0 >= head.segs[1].x0 - 3), default=head.segs[1].x0)
        text_x = min(text_x, head.segs[1].x0)
        # the label is centred on the title: title lines may start above it
        pre = []
        k = start - 1
        while k >= 0 and len(pre) < 3:
            ln = lines[k]
            if ln.numeric or ln.x0 < text_x - 30 or (lines[k + 1].y0 - ln.y1) > 0.8 * max(ln.y1 - ln.y0, 8.0) \
                    or not re.search(r"[A-Za-z]", ln.text):  # a page number above the caption
                break
            pre.insert(0, ln)
            k -= 1
        # by word, not by run: "4.5.1 Number of ..." starts in the label column and runs on into the title
        label = [w for ln in cap for s in ln.segs for w in s.words if w.x1 < text_x - 2]
        no = next((w.text for w in sorted(label, key=lambda w: (w.cy, w.x0)) if CAPTION_NO.match(w.text)), "")
        body = [ln.output_text for ln in pre] + [
            output_text([w for s in ln.segs for w in s.words if w.x0 >= text_x - 3]) for ln in cap]
        if not no:
            # the number set inside the title lines ("... Jenis : 4.1.7", "1.1.4 Kabupaten/Kota ...")
            for i, b in enumerate(body[: len(pre) + 2]):
                m = INNER_NO.search(b)
                if m:
                    no, body[i] = m.group(1), (b[: m.start()] + " " + b[m.end():]).strip()
                    break
        if not no:
            return ""
        return _tidy_caption(f"{first} {no} {' '.join(b for b in drop_english_lines(body) if b)}")[:300]
    parts = [head.output_text]
    for ln in cap[1:]:
        segs = ln.segs
        if len(segs) >= 2 and LABEL_ONLY.match(segs[0].text):
            segs = segs[1:]  # the English label under "Tabel : 5.5.6." ("Table") in its own column
        elif len(segs) == 1 and LABEL_ONLY.match(segs[0].text):
            continue
        parts.append(" ".join(s.output_text for s in segs))
    text = drop_english_part(tidy(" ".join(parts)))  # "Lanjutan Tabel/Continued 4.2.1" -> "Lanjutan Tabel 4.2.1"
    # needs a number after the keyword ("Tabel 4.", "Tabel : 5.5.6.", "Lampiran 1.10"), not "... tabel di bawah ini:"
    if not CAPTION_NUMBERED.search(text):
        # a label centred on a title that starts above it, read as one line: "Tabel Lampung, 2015 4.2.5"
        kw = re.match(r"^(Tabel|TABEL|Table|TABLE)\b", head.text)
        m = INNER_NO.search(head.text)
        if not kw or not m:
            return ""
        pre = []
        k = start - 1
        while k >= 0 and len(pre) < 3:
            ln = lines[k]
            if ln.numeric or ln.x0 < head.x0 + 15 or (lines[k + 1].y0 - ln.y1) > 0.8 * max(ln.y1 - ln.y0, 8.0):
                break
            pre.insert(0, ln.output_text)
            k -= 1
        rest = (head.text[kw.end(): m.start()] + " " + head.text[m.end():]).strip()
        return _tidy_caption(" ".join([kw.group(1), m.group(1)] + drop_english_lines(pre + [rest] + parts[1:])))[:300]
    return _tidy_caption(" ".join([parts[0]] + drop_english_lines(parts[1:])))[:300]


INNER_NO = re.compile(r"(?:^|\s):?\s*(\d+(?:\.\d+){1,4})\.?(?=\s|$)")
LABEL_ONLY = re.compile(r"^(?:Tabel|TABEL|Table|TABLE)\s*[:.]?$")
CAPTION_NUMBERED = re.compile(r"\b(?:Tabel|TABEL|Table|TABLE|Lampiran|LAMPIRAN|Appendix)\s*[.:]?\s*(?:\d|[IVXivx]+\b|[A-Z]\b)")


def _tidy_caption(text: str) -> str:
    """'Tabel : 5.5.6. Banyaknya' -> 'Tabel 5.5.6 Banyaknya'; 'Lanjutan Tabel. 4.1.36.' -> 'Lanjutan Tabel 4.1.36'."""
    text = re.sub(r"\b(Tabel|TABEL|Table|TABLE|Lampiran|LAMPIRAN)\s*[.:]\s*(?=[\dIVX])", r"\1 ", text)
    text = re.sub(r"(\d(?:\.\d+)+)\.(?=\s|$)", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def _title_for(t: Table, words: list[Word]) -> str:
    """Caption text ("Tabel 3.1 ...") above the table."""
    if t.title:
        return t.title
    cap = _caption_block(t, words)
    if cap:
        return cap
    above = [w for w in words if t.bbox[1] - 60 <= w.cy < t.bbox[1] and w.x1 > t.bbox[0] - 20 and w.x0 < t.bbox[2] + 20]
    if not above:
        return ""
    lines = _lines(above)
    text = " ".join(ln.output_text for ln in lines)
    # caption = capitalised keyword + number ("Tabel 4.", "Lampiran 1.10"); not "... tabel di bawah ini:"
    m = re.search(r"\b(?:Tabel|TABEL|Table|TABLE|Lampiran|LAMPIRAN|Appendix)\s*[.:]?\s*(?:\d|[IVX]+\b|[A-Z]\b)[\w.]*.*", text)
    return _tidy_caption(m.group(0) if m else "")[:300]


def _finish_cells(t: Table) -> None:
    """Indonesian only and numbers without thousands separators; rows and columns left empty are dropped."""
    t.title = drop_english_part(t.title)
    rows = drop_english_header_cells([[drop_english_part(c) for c in r] for r in t.rows])
    rows, t.merges = clean_grid_merges(remove_thousands_separators(rows), t.merges)
    t.rows = rows


def _vector_label(page, t: Table, words: list[Word]) -> bool:
    """A title block right above the table whose "Tabel 5.1.14" label is drawn as small vector shapes
    left of (or above) the text instead of being text."""
    x0, y0, x1, _ = t.bbox
    above = [w for w in words if y0 - 90 <= w.cy < y0 and w.x1 > x0 - 40 and w.x0 < x1 + 40]
    if len(above) < 4:
        return False
    try:
        drawings = page.get_drawings()
    except Exception:
        return False
    shapes = 0
    for d in drawings:
        r = d.get("rect")
        if r is None or d.get("type") != "f" or not (y0 - 90 <= r[1] <= y0) or r[0] < x0 - 60:
            continue
        if not (1 < r[2] - r[0] < 40 and 1 < r[3] - r[1] < 25):
            continue  # glyph-sized shapes only (no rules, no bands)
        cy = (r[1] + r[3]) / 2
        # text continues to the right of the shape on the same line, and the shape covers no text
        right = any(abs(w.cy - cy) < 15 and w.x0 >= r[2] - 1 for w in above)
        covers = any(w.x0 < r[2] and w.x1 > r[0] and w.y0 < r[3] and w.y1 > r[1] for w in above)
        if right and not covers:
            shapes += 1
    return shapes >= 3


def _notes_for(t: Table, words: list[Word]) -> str:
    """'Sumber : ...' / 'Catatan: ...' / footnote lines printed right under the table."""
    x0, _, x1, y1 = t.bbox
    below = [w for w in words if y1 - 2 < w.cy < y1 + 160 and w.x1 > x0 - 40 and w.x0 < x1 + 40]
    lines = _lines(below)
    out: list[str] = []
    prev_y1 = y1
    for i, ln in enumerate(lines):
        lh = max(ln.y1 - ln.y0, 8.0)
        gap = ln.y0 - prev_y1
        if not out:
            if gap > 3 * lh or i > 1:
                break
            if not NOTE.match(ln.text):
                continue  # one stray line (e.g. a total row label) may sit between table and note
        elif gap > 1.6 * lh:
            break
        elif not NOTE.match(ln.text) and gap > 0.9 * lh:
            break  # next paragraph of body text
        out.append(ln.output_text)
        prev_y1 = ln.y1
        if len(out) >= 10:
            break
    return "\n".join(drop_english_part(ln) for ln in drop_english_lines(out))[:2000]


def _is_toc(words: list[Word]) -> bool:
    """Table of contents / list of tables: many lines ending in dot leaders + page numbers, or (OCR, which
    rarely sees the leaders) a page headed "DAFTAR TABEL" / "DAFTAR ISI" / "DAFTAR GAMBAR"."""
    lines = {round(w.cy / 4) for w in words if has_leader(w.text)}
    if len(lines) >= 4:
        return True
    if words and words[0].ocr:
        if len({round(w.cy / 6) for w in words if re.search(r"\.{3,}|…", w.text)}) >= 4:
            return True  # OCR keeps only a few dots of a leader
        top = sorted(words, key=lambda w: (w.cy, w.x0))[:40]
        text = " ".join(w.text for w in top).upper()
        return bool(re.search(r"DAFTAR\s+(?:TABEL|ISI|GAMBAR|LAMPIRAN)|TABLE OF CONTENTS|LIST OF TABLES", text))
    return False


def _is_graphic(page) -> bool:
    """Infographic page (chapter openers): the artwork is cut into hundreds of image tiles, and the
    numbers printed over it line up like a borderless table. Real table pages have a handful at most."""
    try:
        return len(page.get_images()) >= GRAPHIC_IMAGES
    except Exception:
        return False


GRAPHIC_IMAGES = 50


# auto: OCR pages without a usable text layer; off: never OCR; fail: never OCR, and a document that needs it
# (more than OCR_FAIL_RATIO of its pages have no text layer) fails the job (see jobs.py)
OCR_MODE = os.getenv("OCR", "auto").strip().lower()


def extract_page(doc, page_no: int, engine_id: str = "auto", clip: Rect | None = None,
                 rotation: int = 0) -> dict:
    """Run one engine on one page (1-based). Returns {tables, ms, error?, ocr?}.
    Pages without a usable text layer (scans, text converted to outlines) are read with OCR first.
    `rotation` (0/90/180/270) is the page's display rotation (pagerotate): the page is read upright and the
    table boxes are mapped back to the page as stored, so they fit the PDF as the viewer shows it."""
    engine = ENGINES[engine_id]
    t0 = time.perf_counter()
    try:
        page = doc[page_no - 1]
        turned = None  # matrix from the upright frame back to the page as stored
        if rotation:
            page.set_rotation((page.rotation + rotation) % 360)
            turned = page.derotation_matrix
            if clip:
                r = pdfspine.Rect(*clip) * ~turned
                clip = (r.x0, r.y0, r.x1, r.y1)
        words = page_words(page)
        mark_english_words(words)
        ocr = False
        back = turned  # matrix from the frame the words are in, back to the page
        if OCR_MODE == "fail" and engine_id in ("auto", "lines", "stream") and not text_layer_usable(page, words):
            return {"tables": [], "ms": round((time.perf_counter() - t0) * 1000), "needs_ocr": True,
                    "error": "needs OCR (no text layer)"}
        if OCR_MODE == "auto" and engine_id in ("auto", "lines", "stream") and not text_layer_usable(page, words):
            if engine_id == "lines":
                words = ocr_words(page)
            elif turned is None:
                words, back = ocr_page(page)
            else:  # a scan already turned upright by its rotation: no second guess
                words = ocr_words(page)
            ocr = True
        if back is not None and clip:
            # a region drawn on the page, in the turned frame the words are in
            r = pdfspine.Rect(*clip) * ~back
            clip = (r.x0, r.y0, r.x1, r.y1)
        if ocr and engine_id != "lines":
            # OCR boxes are approximate and the rules of these pages are often colour bands: columns
            # come from the text alignment and the "(1) (2) ..." row, not from the drawn grid
            tables = stream_tables(words, clip) if clip else [
                t for t in stream_tables(words, None) if looks_like_ocr_table(t.rows) and not prose_like(t.rows)]
        else:
            tables = engine.run(page, words, clip)
        if ocr:
            for t in tables:
                t.engine = "ocr+" + t.engine
        if clip is None:  # whole-page runs only: a drawn area is always extracted
            if _is_toc(words):
                tables = []
            elif any(t.engine.endswith("stream") for t in tables) and _is_graphic(page):
                tables = [t for t in tables if not t.engine.endswith("stream")]
        page_ocr: list[Word] | None = words if ocr else None
        for t in tables:
            t.title = _title_for(t, words)
            if not t.title and not ocr and OCR_MODE == "auto" and clip is None and _vector_label(page, t, words):
                # "Tabel / Table 5.1.14" drawn as curves (2012-2013 editions): read the caption with OCR
                if page_ocr is None:
                    page_ocr = ocr_words(page)
                t.title = _caption_block(t, page_ocr)
            t.notes = _notes_for(t, words)
            _finish_cells(t)
        if turned is not None:  # the page was read upright: boxes back to the page as stored
            for t in tables:
                r = pdfspine.Rect(*t.bbox) * turned
                t.bbox = (r.x0, r.y0, r.x1, r.y1)
                t.engine += "+rotated"
        elif back is not None:  # a sideways scan read by OCR: boxes back onto the page as stored
            for t in tables:
                r = pdfspine.Rect(*t.bbox) * back
                t.bbox = (r.x0, r.y0, r.x1, r.y1)
                t.engine += "+turned"
        tables.sort(key=lambda t: (t.bbox[1], t.bbox[0]))
        out = {"tables": tables, "ms": round((time.perf_counter() - t0) * 1000)}
        if ocr:
            out["ocr"] = True
        return out
    except Exception as e:  # engine errors are data, not crashes
        return {"tables": [], "ms": round((time.perf_counter() - t0) * 1000), "error": f"{type(e).__name__}: {e}"}


def list_engines() -> list[dict]:
    return [
        {"id": e.id, "label": e.label, "description": e.description, "available": e.available, "note": e.note}
        for e in ENGINES.values()
    ]


__all__ = ["ENGINES", "Table", "extract_page", "list_engines", "TITLE"]
