"""Borderless ("stream") tables reconstructed from word positions.

BPS publications often rule only the header and leave the body open, so the
`lines` strategy finds a one-row table. This engine works from text alone:

1. words -> visual lines -> segments (runs of words separated by a column gap)
2. numeric lines (>= 2 segments, at least one number) seed table blocks
3. column bands = union of segment x-ranges over the numeric lines
4. header lines above the block are attached while they stay inside the columns
5. every segment is assigned to the band it overlaps most
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .language import output_text
from .quality import clean_grid_merges, is_num, is_value
from .types import Rect, Table
from .words import Word, join_words

TITLE = re.compile(r"^(?:(?:lanjutan|sambungan|continued)\s+)?(tabel|table|gambar|grafik|figure|lampiran)\b", re.I)
FOOTER = re.compile(r"^(sumber|source|catatan|note|keterangan|\*|bersambung|to be continued)", re.I)
# running page header / footer: "140 Lampung Dalam Angka 1998", "Lampung Province in Figures 2016 | 180"
RUNNING = re.compile(r"dalam\s*angka|in\s*figures", re.I)
COL_ANCHOR = re.compile(r"^\((\d{1,2})\)$")  # one cell of the column-number row: (1) (2) (3) ...
ROW_NO = re.compile(r"^(?:\d{1,2}|[lI]{1,2}|[lI]\d|\d[lI])\s?\.\s?[A-Za-z]")  # "12. Malwaris", OCR "ll. Ahli Waris"
PERIOD = re.compile(r"^\d{4}(?:[/-]\d{2,4})?\**$")  # header years: 2023, 2022/2023
DOT_THOUSANDS = re.compile(r"^-?\d{1,3}(?:\.\d{3})+(?:,\d+)?$")
# note lines under a table: also footnote markers ("¹Q-to-Q", "1) ...", "a) ...")
NOTE = re.compile(r"^(sumber|source|catatan|notes?|keterangan|ket\.|\*|[¹²³⁴⁵⁶⁷⁸⁹]|\d\)|[a-z]\))", re.I)
HEADERISH = re.compile(r"^(?:\(\d{1,2}\)|(?:19|20)\d\d\**)$")  # column numbers, years


@dataclass
class Seg:
    x0: float
    x1: float
    words: list[Word]

    @property
    def text(self) -> str:
        return join_words(self.words)

    @property
    def output_text(self) -> str:
        """caption / note text as written out: without the words marked English"""
        return output_text(self.words)


@dataclass
class Line:
    y0: float
    y1: float
    segs: list[Seg]
    size: float

    @property
    def x0(self) -> float:
        return self.segs[0].x0

    @property
    def x1(self) -> float:
        return self.segs[-1].x1

    @property
    def numeric(self) -> bool:
        """A body row: >= 2 segments with a real value (years / "(1) (2)" are header material)."""
        nums = [s for s in self.segs if is_num(s.text)]
        return len(self.segs) >= 2 and any(is_value(s.text) and not HEADERISH.match(s.text) for s in nums)

    @property
    def body(self) -> bool:
        """A body row, also when it holds only "no data" marks ("Kota Metro  -  -  -  -"): such rows
        continue a table but never start one."""
        if self.numeric:
            return True
        marks = [w for s in self.segs for w in s.words if is_num(w.text) and not HEADERISH.match(w.text)]
        return len(marks) >= 2 and len(self.segs) >= 2

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def text(self) -> str:
        return " ".join(s.text for s in self.segs)

    @property
    def output_text(self) -> str:
        """the text as written out: without the words marked English"""
        return " ".join(t for t in (s.output_text for s in self.segs) if t)


def _lines(words: list[Word]) -> list[Line]:
    ws = sorted(words, key=lambda w: (w.cy, w.x0))
    groups: list[list[Word]] = []
    for w in ws:
        if groups:
            g = groups[-1]
            gy = sum(x.cy for x in g) / len(g)
            if abs(gy - w.cy) <= 0.45 * min(w.h, g[0].h):
                g.append(w)
                continue
        groups.append([w])
    out: list[Line] = []
    for g in groups:
        g.sort(key=lambda w: w.x0)
        size = sorted(w.size for w in g)[len(g) // 2]
        gap = max(7.0, 0.9 * size)
        segs: list[Seg] = []
        for w in g:
            if segs and w.x0 - segs[-1].x1 <= gap:
                segs[-1].words.append(w)
                segs[-1].x1 = max(segs[-1].x1, w.x1)
            else:
                segs.append(Seg(w.x0, w.x1, [w]))
        out.append(Line(min(w.y0 for w in g), max(w.y1 for w in g), segs, size))
    return out


def _bands(lines: list[Line]) -> list[tuple[float, float]]:
    iv = sorted((s.x0, s.x1) for ln in lines for s in ln.segs)
    bands: list[list[float]] = []
    for a, b in iv:
        if bands and a <= bands[-1][1] + 1.5:
            bands[-1][1] = max(bands[-1][1], b)
        else:
            bands.append([a, b])
    return [(a, b) for a, b in bands]


def _assign(seg: Seg, bands: list[tuple[float, float]]) -> int:
    best, best_ov = 0, -1e9
    for i, (a, b) in enumerate(bands):
        ov = min(seg.x1, b) - max(seg.x0, a)
        if ov > best_ov:
            best, best_ov = i, ov
    if best_ov <= 0:  # no overlap: nearest band by center distance
        cx = (seg.x0 + seg.x1) / 2
        best = min(range(len(bands)), key=lambda i: abs((bands[i][0] + bands[i][1]) / 2 - cx))
    return best


def _blocks(lines: list[Line]) -> list[tuple[int, int]]:
    """Index ranges [start, end] of lines forming table bodies."""
    blocks: list[tuple[int, int]] = []
    i, n = 0, len(lines)
    while i < n:
        if not lines[i].numeric:
            i += 1
            continue
        start = end = i
        j = i + 1
        gap_lines = 0
        while j < n:
            ln, prev = lines[j], lines[j - 1]
            lh = min(max(prev.y1 - prev.y0, ln.y1 - ln.y0, 10.0), 24.0)
            if FOOTER.match(ln.text) or TITLE.match(ln.text) or _running(ln):
                break
            gap = ln.y0 - prev.y1
            if gap > 2.6 * lh:
                # a ruled-off total block ("Jumlah / Total" + year rows) still belongs to the table when
                # body rows follow right after the gap
                if gap > 6 * lh or not any(lines[k].numeric for k in range(j, min(n, j + 3))):
                    break
            if ln.body:
                end = j
                gap_lines = 0
            elif ROW_NO.match(ln.text) and len(ln.text) < 60:
                pass  # a numbered row whose cells are empty (or whose "-" marks OCR did not see)
            else:
                gap_lines += 1
                if gap_lines > 3:
                    break
            j += 1
        nums = sum(1 for k in range(start, end + 1) if lines[k].numeric)
        if nums >= 2 or (nums == 1 and _has_header_above(lines, start)):
            blocks.append((start, end))
        i = end + 1
    return blocks


def _running(ln: Line) -> bool:
    """Running page header / footer line ("140  Lampung Dalam Angka 1998"): never part of a table."""
    return bool(RUNNING.search(ln.text)) and sum(1 for s in ln.segs if is_value(s.text)) <= 2 and len(ln.text) < 80


def _has_header_above(lines: list[Line], start: int) -> bool:
    """A "(1) (2) (3)" numbering row or a year header just above: a one-row table is still a table."""
    for k in range(start - 1, max(-1, start - 4), -1):
        segs = lines[k].segs
        if len(segs) >= 3 and sum(1 for s in segs if HEADERISH.match(s.text)) >= len(segs) - 1:
            return lines[start].y0 - lines[k].y1 < 40
    return False


def _caption_end(lines: list[Line], start: int, floor: int) -> int:
    """Index of the last caption line ("Tabel 2.1" + centered continuation lines) above `start`, else floor."""
    for k in range(start - 1, max(floor, start - 16), -1):
        if TITLE.match(lines[k].text):
            while k - 1 > floor and TITLE.match(lines[k - 1].text) and lines[k].y0 - lines[k - 1].y1 < 6:
                k -= 1  # "Tabel : 5.5.6. ..." above "Table  Kapal dan ...": the caption starts at the first
            head = lines[k]
            label = len(head.segs) >= 2 and len(head.segs[0].text) <= 20
            text_x0 = head.segs[1].x0 if label else head.segs[0].x0
            end = k
            starts = [text_x0]  # left edges of the caption text lines so far
            while end + 1 < start:
                nxt, prev = lines[end + 1], lines[end]
                lh = max(prev.y1 - prev.y0, 8.0)
                segs = nxt.segs[1:] if len(nxt.segs) >= 2 and CAPTION_LABEL.match(nxt.segs[0].text) else nxt.segs
                tight = nxt.y0 - prev.y1 < 0.8 * lh  # caption lines are set solid
                aligned = any(abs(segs[0].x0 - x) < 15 for x in starts) or abs(nxt.cx - head.cx) < 45 \
                    or (end > k and abs(nxt.cx - prev.cx) < 30)  # centred under the line above
                starts.append(segs[0].x0)
                # one run of text; a few runs only when centred under the caption and narrower ("( DALAM HA )")
                shape = len(segs) == 1 or (len(segs) <= 3 and min(abs(nxt.cx - head.cx), abs(nxt.cx - prev.cx)) < 45
                                            and nxt.x1 - nxt.x0 < 0.8 * (head.x1 - head.x0))
                if tight and shape and not nxt.numeric and aligned:
                    end += 1
                else:
                    break
            return end
    return floor


CAPTION_LABEL = re.compile(r"^(?:Tabel|TABEL|Table|TABLE)\s*[:.]?$")


def _header_start(lines: list[Line], start: int, x0: float, x1: float, floor: int,
                  anchors: list[float] | None = None) -> int:
    k = start
    width = x1 - x0
    floor = _caption_end(lines, start, floor)
    while k - 1 > floor and start - (k - 1) <= 16:  # bilingual headers run to 14 lines
        ln, below = lines[k - 1], lines[k]
        lh = max(below.y1 - below.y0, 10.0)
        if below.y0 - ln.y1 > 2.2 * lh:
            break
        t = ln.text
        if TITLE.match(t) or FOOTER.match(t) or _running(ln):
            break
        if ln.x0 < x0 - 15 or ln.x1 > x1 + 30:  # header text is often wider than right-aligned numbers
            break
        if len(ln.segs) == 1 and (ln.x1 - ln.x0) > 0.6 * width and len(t) > 40:
            # a sentence or caption, not a header cell; but closely set header cells (typewriter, OCR)
            # also form one run: words under three or more of the numbered columns are a header
            ocr_run = anchors and all(w.ocr for w in ln.segs[0].words)
            spread = {sum(1 for a in anchors if w.cx > a) for w in ln.segs[0].words} if ocr_run else set()
            periods = all(re.fullmatch(r"[\d/\-–*]+", w.text) for w in ln.segs[0].words)  # "2008/2009 2009/2010 ..."
            if len(spread) < 3 and not periods:
                break
        k -= 1
    return k


def stream_tables(words: list[Word], clip: Rect | None = None, exclude: list[Rect] | None = None) -> list[Table]:
    if exclude:
        words = [w for w in words if not any(r[0] - 2 <= w.cx <= r[2] + 2 and r[1] - 2 <= w.cy <= r[3] + 2 for r in exclude)]
    if clip:
        x0, y0, x1, y1 = clip
        words = [w for w in words if x0 <= w.cx <= x1 and y0 <= w.cy <= y1]
    lines = _lines(words)
    if not lines:
        return []

    if clip:  # user drew the region: treat everything inside as one table
        blocks = [(0, len(lines) - 1)]
    else:
        blocks = _blocks(lines)

    out: list[Table] = []
    floor = -1
    for start, end in blocks:
        body = lines[start : end + 1]
        num_lines = [ln for ln in body if ln.numeric] or [ln for ln in body if len(ln.segs) >= 2] or body
        bx0 = min(ln.x0 for ln in num_lines)
        bx1 = max(ln.x1 for ln in num_lines)
        hs = start if clip else _header_start(lines, start, bx0, bx1, floor)
        floor_prev, floor = floor, end
        bands = _bands(num_lines)
        top = hs
        while not clip and top - 1 > floor_prev and lines[hs].y0 - lines[top - 1].y1 < 90 \
                and not TITLE.match(lines[top - 1].text) and not lines[top - 1].numeric:
            top -= 1  # the "(1) (2) ..." row can sit a few lines above the first body row
        anchors, arow = _anchors(lines[top : end + 1])
        use_anchors = len(anchors) >= 3 and len(anchors) >= len(bands)
        if use_anchors and not clip:
            # the header is above the column-number row (which may lie above the rows found so far)
            # the table is as wide as its column-number row (columns of "-" only may have no OCR'd marks)
            arl = lines[top + arow]
            hs = min(hs, top + arow, _header_start(lines, top + arow, min(bx0, arl.x0), max(bx1, arl.x1),
                                                   floor_prev, anchors))
        if len(bands) < 2 and not clip and not use_anchors:
            continue
        # thousands grouped by a space ("4 571") unless the table writes them with a dot ("4.571")
        group = not any(DOT_THOUSANDS.match(w.text) for ln in body for s in ln.segs for w in s.words)
        cuts = _cuts(anchors, lines[hs : end + 1], group) if use_anchors else []
        rows: list[list[str]] = []
        kinds: list[bool] = []
        for ln in lines[hs : end + 1]:
            if use_anchors:
                row = _assign_anchored(ln, anchors, cuts, group)
            else:
                row = [[] for _ in bands]
                for s in ln.segs:
                    row[_assign(s, bands)].extend(s.words)
            rows.append([output_text(c) for c in row])
            kinds.append(ln.numeric)
        rows = _merge_wrapped(rows, kinds)
        rows = _fold_label_columns(rows)
        if any(w.ocr for ln in body for s in ln.segs for w in s.words):
            rows = _clear_ocr_noise(rows)
        # the header (lines above the "(1) (2) ..." row, or above the first body row) laid out like the PDF:
        # one cell per header text, merged over the columns and rows it covers
        header_end = top + arow if arow >= 0 and hs <= top + arow <= start else start
        merges: list[list[int]] = []
        if header_end > hs:
            column_cuts = cuts if use_anchors else [(a[1] + b[0]) / 2 for a, b in zip(bands, bands[1:])]
            column_centres = anchors if use_anchors else [(a + b) / 2 for a, b in bands]
            table_x0 = min(ln.x0 for ln in lines[hs : end + 1])
            table_x1 = max(ln.x1 for ln in lines[hs : end + 1])
            header_rows, merges = _header_layout(lines[hs:header_end], column_cuts, column_centres, table_x0, table_x1)
            rows[: header_end - hs] = header_rows
        grid, merges = clean_grid_merges(rows, merges)
        if not grid:
            continue
        sel = lines[hs : end + 1]
        bbox = (
            min(ln.x0 for ln in sel),
            min(ln.y0 for ln in sel),
            max(ln.x1 for ln in sel),
            max(ln.y1 for ln in sel),
        )
        # the caption above is read by extract._caption_block, the same way for every engine
        out.append(Table(rows=grid, bbox=bbox, engine="stream", merges=merges))
    return out


# ---------------------------------------------------------------- header layout (merged header cells)

@dataclass
class _HeaderBlock:
    """One header cell of the PDF: text runs stacked on the same centre ("Motor / Tempel / Out Board Motor")."""
    words: list[Word]
    first_line: int
    last_line: int
    x0: float
    x1: float
    y0: float
    y1: float
    first_column: int = 0  # columns its text covers
    last_column: int = 0

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    def add(self, piece: list[Word], line: int) -> None:
        self.words += piece
        self.last_line = line
        self.x0 = min(self.x0, piece[0].x0)
        self.x1 = max(self.x1, piece[-1].x1)
        self.y1 = max(self.y1, max(w.y1 for w in piece))


def _header_pieces(ln: Line) -> list[list[Word]]:
    """Header text runs of one line, split where the white space is wider than a word space: "Jukung" and
    "Perahu Papan" are two cells even when set 7 pt apart."""
    pieces: list[list[Word]] = []
    for s in ln.segs:
        current = [s.words[0]]
        for a, b in zip(s.words, s.words[1:]):
            if b.x0 - a.x1 > 0.55 * max(a.size, 6.0):
                pieces.append(current)
                current = []
            current.append(b)
        pieces.append(current)
    return pieces


def _header_blocks(header_lines: list[Line]) -> list[_HeaderBlock]:
    blocks: list[_HeaderBlock] = []
    for i, ln in enumerate(header_lines):
        line_height = max(ln.y1 - ln.y0, 6.0)
        pieces = _header_pieces(ln)
        for piece in pieces:
            x0, x1 = piece[0].x0, piece[-1].x1
            cx = (x0 + x1) / 2
            best = None
            for b in blocks:
                if b.last_line >= i or ln.y0 - b.y1 > 1.3 * line_height:
                    continue
                # several cells of this line under the block: they are its sub-headers, not more of its lines
                if sum(1 for p in pieces if p[0].x0 < b.x1 and p[-1].x1 > b.x0) > 1:
                    continue
                centred = abs(cx - b.cx) <= max(4.0, 0.1 * min(x1 - x0, b.x1 - b.x0))
                left_aligned = abs(x0 - b.x0) <= 3.0 and abs(x1 - b.x1) <= 0.5 * max(x1 - x0, b.x1 - b.x0)
                if (centred or left_aligned) and (best is None or b.y1 > best.y1):
                    best = b
            if best:
                best.add(piece, i)
            else:
                blocks.append(_HeaderBlock(list(piece), i, i, x0, x1, min(w.y0 for w in piece), max(w.y1 for w in piece)))
    return blocks


def _header_layout(header_lines: list[Line], column_cuts: list[float], column_centres: list[float], table_x0: float,
                   table_x1: float) -> tuple[list[list[str]], list[list[int]]]:
    """Rows of the header (one per line) and their merges [row, col, row_span, col_span], like the PDF:

    * text stacked on one centre is one cell ("Kabupaten / Kota", "Direktorat Reserse Kriminal");
    * a cell spans the columns its text covers, and further sub-columns while it stays centred over them
      ("Perahu tanpa Motor" over (2)-(5)), when every added column has a header cell below it;
    * a cell grows upwards into empty cells, and downwards to the bottom when nothing is below it."""
    column_count = len(column_cuts) + 1
    edges = [table_x0, *column_cuts, table_x1]

    def column(x: float) -> int:
        return sum(1 for c in column_cuts if x > c)

    blocks = [b for b in _header_blocks(header_lines) if output_text(b.words)]
    for b in blocks:
        # the columns whose centre lies under the text (the boundaries suit right-aligned numbers, not text)
        under = [k for k, c in enumerate(column_centres) if b.x0 - 1 <= c <= b.x1 + 1]
        if under:
            b.first_column, b.last_column = under[0], under[-1]
        else:
            b.first_column = b.last_column = min(max(column(b.cx), 0), column_count - 1)

    def overlaps_vertically(a: _HeaderBlock, b: _HeaderBlock) -> bool:
        return a.y0 < b.y1 - 1 and b.y0 < a.y1 - 1

    def free_sub_column(b: _HeaderBlock, k: int) -> bool:
        """column k holds no other header cell beside b, and has one under it"""
        beside = any(o is not b and o.first_column <= k <= o.last_column and overlaps_vertically(o, b) for o in blocks)
        under = any(o.first_column <= k <= o.last_column and o.y0 >= b.y1 - 1 for o in blocks)
        return not beside and under

    occupied = [[False] * column_count for _ in header_lines]
    rows = [[""] * column_count for _ in header_lines]
    merges: list[list[int]] = []
    for b in sorted(blocks, key=lambda b: (b.first_line, b.first_column)):
        left, right = b.first_column, b.last_column
        while left > 0 and free_sub_column(b, left - 1):
            left -= 1
        while right < column_count - 1 and free_sub_column(b, right + 1):
            right += 1
        # the widest span the text is centred over (a quarter column of slack)
        best = (b.first_column, b.last_column)
        for a in range(left, b.first_column + 1):
            for z in range(b.last_column, right + 1):
                mean_width = (edges[z + 1] - edges[a]) / (z - a + 1)
                if abs((edges[a] + edges[z + 1]) / 2 - b.cx) <= 0.25 * mean_width and z - a > best[1] - best[0]:
                    best = (a, z)
        a, z = best
        top, bottom = b.first_line, b.last_line
        if any(occupied[r][k] for r in range(top, bottom + 1) for k in range(a, z + 1)):
            a = z = min(max(column(b.cx), 0), column_count - 1)  # clashes with a cell placed before: no merge
            if any(occupied[r][a] for r in range(top, bottom + 1)):
                continue
        columns = range(a, z + 1)
        while top > 0 and not any(occupied[top - 1][k] for k in columns):
            top -= 1  # up to the cell above it (cells above were placed first), or to the top
        if not any(o.first_line > b.last_line and o.first_column <= z and o.last_column >= a for o in blocks):
            while bottom < len(header_lines) - 1 and not any(occupied[bottom + 1][k] for k in columns):
                bottom += 1  # nothing below it: it fills the header to the bottom
        for r in range(top, bottom + 1):
            for k in columns:
                occupied[r][k] = True
        rows[top][a] = output_text(b.words)
        if bottom > top or z > a:
            merges.append([top, a, bottom - top + 1, z - a + 1])
    return rows, merges


def _anchors(lines: list[Line]) -> tuple[list[float], int]:
    """Column centres from the BPS column-number row "(1) (2) (3) ...", the most reliable column
    guide: crowded tables leave less white space between columns than inside a number ("1 590  2 726"),
    and OCR glues neighbouring columns together. Returns (centres, index of that row); ([], -1) when
    the block has no such row."""
    best: list[tuple[float, int]] = []
    at = -1
    ocr = False
    for i, ln in enumerate(lines):
        words = _join_spaced_numbers([w for s in ln.segs for w in s.words])
        xs: list[tuple[float, int]] = []
        for w in words:
            parts = re.findall(r"\((\d{1,2})\)", w.text)
            if not parts and w.ocr:
                # OCR lost a bracket: "(6" / "6)", or read "(" as "1": "16)"
                m = re.fullmatch(r"\((\d{1,2})|1?(\d)\)|(\d{1,2})\)", w.text)
                parts = [next(g for g in m.groups() if g)] if m else []
            if not parts or re.sub(r"[\s()\d]", "", w.text):
                continue
            step = (w.x1 - w.x0) / len(parts)  # "(2)(3)" printed without a space
            xs += [(w.x0 + step * (k + 0.5), int(p)) for k, p in enumerate(parts)]
        if len(xs) >= 3 and len(xs) >= 0.7 * len(words) and len(xs) > len(best):
            best, at = sorted(xs), i
            ocr = any(w.ocr for w in words)
        elif ln.numeric:
            break  # the body begins: the column-number row is above it
    if not best:
        return [], -1
    # printed numbering is trusted as it is (a continued table may number its columns (1) (4) (5));
    # only OCR'd numbering gets missing numbers filled in
    return (_fill_anchors(best) if ocr else [x for x, _ in best]), at


def _join_spaced_numbers(words: list[Word]) -> list[Word]:
    """"( 2 )" set with spaces arrives as three words: join them into one "(2)"."""
    out: list[Word] = []
    i = 0
    while i < len(words):
        for n in (3, 2):
            part = words[i : i + n]
            if len(part) == n and re.fullmatch(r"\(\s*\d{1,2}\s*\)", "".join(w.text for w in part)) \
                    and all(b.x0 - a.x1 < 1.5 * a.size for a, b in zip(part, part[1:])):
                out.append(Word(part[0].x0, min(w.y0 for w in part), part[-1].x1, max(w.y1 for w in part),
                                "".join(w.text for w in part), part[0].size, part[0].ocr))
                i += n
                break
        else:
            out.append(words[i])
            i += 1
    return out


def _fill_anchors(found: list[tuple[float, int]]) -> list[float]:
    """Put back column numbers OCR missed: "(1) (17) (3) (4)" -> the run 3, 4, ... tells where (2) is.
    Only runs of consecutive numbers are trusted; a gap inside the run is filled by even spacing."""
    if len(found) < 3:
        return [x for x, _ in found]
    xs = [x for x, _ in found]
    nos = [n for _, n in found]
    # the longest run of strictly increasing numbers that matches the order on the page
    k = len(nos) - 1
    while k > 0 and nos[k - 1] < nos[k] and nos[k] - nos[k - 1] <= 3:
        k -= 1
    run = list(zip(xs[k:], nos[k:]))
    if len(run) < 3:
        return xs
    steps = [(x2 - x1) / (n2 - n1) for (x1, n1), (x2, n2) in zip(run, run[1:])]
    step = sorted(steps)[len(steps) // 2]
    out = [x for x, _ in run]
    filled = []
    for (x1, n1), (x2, n2) in zip(run, run[1:]):
        filled += [x1 + (x2 - x1) * (m - n1) / (n2 - n1) for m in range(n1 + 1, n2)]
    out += filled
    # columns before the run: numbers read in order are kept as printed (a continued table may go
    # (1) (2) (6) (7) (8)); when one is garbled ("(17)" for "(1)"), the missing ones are added next to the
    # run, one step apart
    want = run[0][1] - 1
    before = list(zip(xs[:k], nos[:k]))
    if all(a[1] < b[1] for a, b in zip(before, before[1:])) and all(n < run[0][1] for _, n in before):
        return sorted(set(round(x, 2) for x in out + [x for x, _ in before]))
    before_x = [x for x, _ in before][-want:] if want > 0 else []
    missing = want - len(before_x)
    left_limit = before_x[-1] if before_x else -1e9
    out += before_x + [x for x in (run[0][0] - step * m for m in range(1, missing + 1)) if x > left_limit + 0.5 * step]
    return sorted(set(round(x, 2) for x in out))


def _cuts(anchors: list[float], lines: list[Line], group: bool) -> list[float]:
    """Column boundaries between neighbouring anchors: the white gap between the numbers of the two
    columns that lies nearest to the midpoint (numbers are right-aligned, so a narrow "-" sits far from
    its column centre)."""
    spans = []
    for ln in lines:
        if not ln.body:
            continue
        nums = [w for s in ln.segs for w in s.words if is_num(w.text)]
        for g in (_number_groups(nums) if group else [[w] for w in nums]):
            spans.append((g[0].x0, g[-1].x1))
    cuts = []
    for a, b in zip(anchors, anchors[1:]):
        mid = (a + b) / 2
        steps = max(2, int((b - a) * 2))
        xs = [a + (b - a) * (k + 0.5) / steps for k in range(steps)]
        # how many numbers cover each x between the two anchors: the cut goes where (almost) none do, so a
        # single OCR token glued over two columns does not hide the gap
        cover = [sum(1 for x0, x1 in spans if x0 <= x <= x1) for x in xs]
        low = min(cover)
        runs, cur = [], []
        for x, c in zip(xs, cover):
            if c == low:
                cur.append(x)
            elif cur:
                runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        best = min(runs, key=lambda r: (0 if r[0] <= mid <= r[-1] else min(abs(r[0] - mid), abs(r[-1] - mid)), -len(r)))
        cuts.append((best[0] + best[-1]) / 2)
    return cuts


THOUSANDS_TAIL = re.compile(r"^\d{3}(?:[.,]\d+)?\**$")
LEAD = re.compile(r"^[-−–]?\d{1,3}$")


def _split_glued(w: Word, cuts: list[float]) -> list[Word]:
    """An OCR token that runs over a column cut ("3362" = "336" | "2 317") is split at the character
    nearest to the cut (OCR characters are spread evenly over the box)."""
    inside = [c for c in cuts if w.x0 + 2 < c < w.x1 - 2]
    if not inside or not re.fullmatch(r"\d{4,}", w.text):  # only runs of digits too long for one group
        return [w]
    step = (w.x1 - w.x0) / len(w.text)
    out, start = [], 0
    for c in inside:
        k = round((c - w.x0) / step)
        if start < k < len(w.text):
            out.append(Word(w.x0 + start * step, w.y0, w.x0 + k * step, w.y1, w.text[start:k], w.size, True))
            start = k
    out.append(Word(w.x0 + start * step, w.y0, w.x1, w.y1, w.text[start:], w.size, True))
    return [x for x in out if x.text.strip()]


def _number_groups(words: list[Word]) -> list[list[Word]]:
    """Words of a line run grouped into numbers: "4" + "571" is one number when the 3-digit group follows
    within about one character width (space as thousands separator)."""
    words = sorted(words, key=lambda w: w.x0)
    widths = sorted((w.x1 - w.x0) / len(w.text) for w in words if len(w.text) >= 3 and w.text.isdigit())
    cw = widths[len(widths) // 2] if widths else 0.55 * (words[0].size if words else 8)
    groups: list[list[Word]] = []
    for w in words:
        if groups and THOUSANDS_TAIL.match(w.text) and LEAD.match(groups[-1][0].text):
            g = groups[-1]
            prev = g[-1]
            gap = w.x0 - prev.x1
            if len(g) == 1:
                ok = -1 <= gap <= (1.1 if THOUSANDS_TAIL.match(prev.text) else 1.6) * cw
            else:  # a further group ("1 502 800") follows as tightly as the first one
                first = g[1].x0 - g[0].x1
                ok = len(prev.text) >= 3 and -1 <= gap <= 1.1 * max(first, 0) + 0.5
            if ok:
                g.append(w)
                continue
        groups.append([w])
    return groups


def _assign_anchored(ln: Line, anchors: list[float], cuts: list[float], group: bool) -> list[list[Word]]:
    """Cells of one line, using the column-number row as column guide. Numbers go to the column under
    which they sit, number by number (so "1 590 2 726" becomes "1 590" | "2 726"); labels keep their
    words together in the column where they start. `group`: thousands may be separated by a space."""

    def col(x: float) -> int:
        return sum(1 for c in cuts if x > c)

    row: list[list[Word]] = [[] for _ in anchors]
    line_nums: list[Word] = []  # numbers after the labels, grouped over the whole line (not per segment)
    for s in ln.segs:
        words = [p for w in s.words for p in (_split_glued(w, cuts) if w.ocr else [w])]
        last_text = max((k for k, w in enumerate(words) if not is_num(w.text)), default=-1)
        text, nums = words[: last_text + 1], words[last_text + 1 :]
        if text:
            cols = {col(w.cx) for w in text}
            start = col(text[0].cx)
            if len(cols) == 1:
                row[cols.pop()].extend(text)
            elif start > 0 and all(len(w.text) <= 6 or PERIOD.match(w.text) for w in text) and \
                    all(b.x0 - a.x1 > 0.45 * a.size for a, b in zip(text, text[1:])):
                for w in text:  # separate short header cells set close together: "JTP PTP", "2022 2023"
                    row[col(w.cx)].append(w)
            else:
                # a label, or a header spanning several columns ("J. Insang" over (2) and (3)): it goes
                # to the column where it starts
                row[start].extend(text)
        line_nums += nums
    for g in (_number_groups(line_nums) if group else [[w] for w in line_nums]):
        # right-aligned numbers: the group's right part decides the column
        row[col((g[0].cx + g[-1].x1) / 2 if len(g) > 1 else g[0].cx)].extend(g)
    return row


NOISE = re.compile(r"^[A-Za-z]{1,4}[.,]?$")


def _clear_ocr_noise(rows: list[list[str]]) -> list[list[str]]:
    """In a column of numbers, a cell of one to four letters ("N", "rttp") is OCR reading a "-" mark or the
    watermark, never a value: it is cleared rather than kept as data."""
    if not rows:
        return rows
    width = max(len(r) for r in rows)
    for j in range(1, width):
        cells = [r[j] for r in rows if j < len(r) and r[j]]
        if len(cells) < 3 or sum(1 for c in cells if is_num(c)) < 0.6 * len(cells):
            continue
        for r in rows:
            if j < len(r) and NOISE.match(r[j]):
                r[j] = ""
    return rows


def _fold_label_columns(rows: list[list[str]]) -> list[list[str]]:
    """A centred / indented label ("Jumlah/Total", "Kabupaten/Kota" in the header) gets a band of its own
    between the label column and the numbers. Move such text-only stragglers back into the label column
    when that cell is free there."""
    if not rows:
        return rows
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    for j in range(1, width):
        cells = [i for i, r in enumerate(rows) if r[j]]
        if not cells or len(cells) > max(3, len(rows) // 4):
            continue
        # numbers keep their column; a "(1)" column number moves along with its label column
        if any(is_num(rows[i][j]) and not COL_NO_RE.match(rows[i][j]) for i in cells):
            continue
        if any(rows[i][j - 1] for i in cells):
            continue
        left = [r[j - 1] for r in rows if r[j - 1]]
        if not left or sum(1 for c in left if is_num(c)) > len(left) // 3:
            continue  # the column on the left holds numbers: not a label column
        for i in cells:
            rows[i][j - 1], rows[i][j] = rows[i][j], ""
    return rows


COL_NO_RE = re.compile(r"^\(\d{1,2}\)$")


def _merge_wrapped(rows: list[list[str]], numeric: list[bool]) -> list[list[str]]:
    """Fold label-only continuation lines ("dan Daur Ulang") into the row above."""
    out: list[list[str]] = []
    kinds: list[bool] = []
    for row, num in zip(rows, numeric):
        only_label = bool(row[0]) and not any(row[1:])
        if out and only_label and not num and kinds[-1] and row[0][:1].islower():
            out[-1][0] = (out[-1][0] + " " + row[0]).strip()
            continue
        out.append(list(row))
        kinds.append(num)
    return out
