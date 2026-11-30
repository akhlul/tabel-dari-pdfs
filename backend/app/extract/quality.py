"""Grid clean-up and table checks that need no ground truth."""

from __future__ import annotations

import re

# BPS number formats: 1.298 · 12,80 · -0,32 · 1300 · 5,29% · "–"/"-"/"..." (no data)
# thousands may also be grouped by a space: 5 474 · 130 032 (older BPS publications)
NUM = re.compile(r"^[(\[]?[-+−–]?\d+(?:[.,]\d+|[ \u00a0\u202f]\d{3}(?!\d))*%?[)\]]?\*{0,3}$")
DASH = re.compile(r"^[-–—−]+$|^\.{2,3}$|^x$|^NA$", re.I)
COL_NO = re.compile(r"^\(\d{1,2}\)$")  # BPS column numbering row: (1) (2) (3)


def norm(s: str | None) -> str:
    if not s:
        return ""
    s = s.replace("\u00a0", " ").replace("\u2212", "-")
    return re.sub(r"\s+", " ", s).strip()


def is_num(s: str) -> bool:
    s = norm(s)
    return bool(s) and (bool(NUM.match(s)) or bool(DASH.match(s)))


def is_value(s: str) -> bool:
    """A real number (not a dash placeholder)."""
    return bool(NUM.match(norm(s)))


Merge = list[int]  # [row, col, row_span, col_span] of the origin (top-left) cell


def clean_grid(rows: list[list[str]]) -> list[list[str]]:
    return clean_grid_merges(rows, [])[0]


def clean_grid_merges(rows: list[list[str]], merges: list[Merge]) -> tuple[list[list[str]], list[Merge]]:
    """Normalise text, drop empty rows/columns and remap merged-cell spans onto the kept grid."""
    rows = [[norm(c) for c in r] for r in rows]
    if not rows:
        return [], []
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    keep_r = [i for i, r in enumerate(rows) if any(r)]
    keep_c = [j for j in range(width) if any(r[j] for r in rows)]
    if not keep_r:
        return [], []
    return [[rows[i][j] for j in keep_c] for i in keep_r], remap_merges(merges, keep_r, keep_c)


def remap_merges(merges: list[Merge], keep_r: list[int], keep_c: list[int]) -> list[Merge]:
    rpos = {i: n for n, i in enumerate(keep_r)}
    cpos = {j: n for n, j in enumerate(keep_c)}
    out: list[Merge] = []
    taken: set[tuple[int, int]] = set()
    for r, c, rs, cs in merges:
        rr = [rpos[i] for i in range(r, r + rs) if i in rpos]
        cc = [cpos[j] for j in range(c, c + cs) if j in cpos]
        if not rr or not cc:
            continue
        m = [rr[0], cc[0], rr[-1] - rr[0] + 1, cc[-1] - cc[0] + 1]
        cells = {(a, b) for a in range(m[0], m[0] + m[2]) for b in range(m[1], m[1] + m[3])}
        if (m[2] > 1 or m[3] > 1) and not cells & taken:
            out.append(m)
            taken |= cells
    return out


def filled(rows: list[list[str]]) -> int:
    return sum(1 for r in rows for c in r if c)


def numeric_rows(rows: list[list[str]]) -> int:
    return sum(1 for r in rows if sum(1 for c in r if is_num(c)) >= 1 and any(is_value(c) for c in r))


FOOTNOTE_NO = re.compile(r"^\d{1,2}\)$")  # "1)" list / footnote markers are not values
LEADER = re.compile(r"\.{5,}|(?:\. ){4,}\.|\u2026{2,}")  # dot leaders of a table of contents


def has_leader(s: str) -> bool:
    return bool(LEADER.search(s))


def looks_like_table(rows: list[list[str]]) -> bool:
    """Reject frames around paragraphs, chart bars, single-cell boxes."""
    if len(rows) < 2:
        return False
    ncols = max(len(r) for r in rows)
    if ncols < 2:
        return False
    cells = [c for r in rows for c in r if c]
    if len(cells) < 4:
        return False
    if max(len(c) for c in cells) > 400:
        return False  # a cell holding a whole paragraph: page frame
    leaders = sum(1 for r in rows if any(has_leader(c) for c in r))
    if leaders and (leaders >= max(2, len(rows) // 3) or len(rows) <= 6):
        return False  # table of contents / list of tables (also small fragments of one)
    fill_ratio = len(cells) / (len(rows) * ncols)
    if fill_ratio < 0.3:
        return False
    # charts / infographics give sparse, staggered rows; real tables have full body rows
    need = max(2, int(0.6 * ncols + 0.999))
    full = sum(1 for r in rows if sum(1 for c in r if c) >= need)
    return full >= 2


def looks_like_ocr_table(rows: list[list[str]]) -> bool:
    """OCR misses many "-" marks, so a scanned table can be sparse: accept it when it has a label column,
    at least two well-filled rows and a fair number of values."""
    texts = [c for r in rows for c in r if c and not is_num(c)]
    if max(len(r) for r in rows) <= 3 and texts and sum(len(c.split()) for c in texts) / len(texts) >= 4:
        return False  # a list of sentences with page numbers (contents, list of tables)
    if looks_like_table(rows):
        return True
    if len(rows) < 4 or max(len(r) for r in rows) < 3:
        return False
    ncols = max(len(r) for r in rows)
    # labels may sit in the second column, after a "No." column
    labels = sum(1 for r in rows if any(re.search(r"[A-Za-z]{2}", c) for c in r[:2]))
    full = sum(1 for r in rows if sum(1 for c in r if c) >= max(3, int(0.3 * ncols)))
    values = sum(1 for r in rows for c in r[1:] if is_value(c))
    return labels >= 0.6 * len(rows) and full >= 2 and values >= 8


def prose_like(rows: list[list[str]]) -> bool:
    """Borderless "table" that is really two-column prose (Indonesian | English paragraphs): no numbers,
    cells are sentence fragments. Only meaningful without grid lines; ruled text tables are kept."""
    cells = [c for r in rows for c in r if c]
    if not cells:
        return True
    values = sum(1 for c in cells if is_value(c) and not FOOTNOTE_NO.match(c))
    return values < 2 and sum(len(c.split()) for c in cells) / len(cells) >= 2.5


def score(rows: list[list[str]]) -> float:
    """Rough usefulness: filled cells weighted by numeric content."""
    if not rows:
        return 0.0
    cells = [c for r in rows for c in r if c]
    nums = sum(1 for c in cells if is_num(c))
    return len(cells) + 2 * nums


# ---------------------------------------------------------------- decimal separator detection

_TOKEN = re.compile(r"^\d+(?:[.,]\d+)+$")  # digits with at least one separator; plain integers say nothing
_WRAP = re.compile(r"^[(\[]?[-+\u2212\u2013]?|%?[)\]]?\*{0,3}$")


def _vote(cell: str) -> tuple[str, bool] | None:
    """What one cell says about the decimal separator: (',' or '.', strong?) or None (no evidence).

    strong: 10.498,2 / 1,234.5 (both present: the last one is the decimal) · 1.234.567 (repeated:
            thousands) · 25,9 / 405.5 / 0,125 / 1234.567 (one separator not followed by a 3-digit group)
    weak:   1.234 / 1,234 (one separator + exactly 3 digits: most likely a thousands separator)"""
    t = _WRAP.sub("", (cell or "").strip().replace("\u00a0", "").replace("\u202f", "").replace(" ", ""))
    if not _TOKEN.match(t):
        return None
    seps = [ch for ch in t if ch in ".,"]
    groups = re.split(r"[.,]", t)
    if len(set(seps)) == 2:
        dec = seps[-1]
        if seps.count(dec) != 1 or t.rfind(dec) < max(t.rfind(","), t.rfind(".")):
            return None  # 1,2.3,4: not a number
        thousands = groups[1:-1]
        if len(groups[0]) > 3 or any(len(g) != 3 for g in thousands):
            return None
        return dec, True
    s = seps[0]
    other = "," if s == "." else "."
    if len(seps) > 1:  # same separator repeated: thousands grouping (if the groups fit)
        if len(groups[0]) > 3 or any(len(g) != 3 for g in groups[1:]):
            return None  # 1.2.3 (a date or a code)
        return other, True
    head, tail = groups
    if len(tail) != 3 or len(head) > 3 or head == "0":
        return s, True
    return other, False


def detect_decimal(rows: list[list[str]], header_rows: int = 0, default: str = ",") -> dict:
    """Guess the decimal separator of a table from its body cells.

    Every number with a separator votes. Strong votes decide; weak ones (1.234: ambiguous) only break
    a tie; with no evidence at all the default (Indonesian / BPS: ',') is kept."""
    body = rows[header_rows:] or rows
    strong = {",": 0, ".": 0}
    weak = {",": 0, ".": 0}
    for r in body:
        for c in r:
            v = _vote(c)
            if v:
                (strong if v[1] else weak)[v[0]] += 1
    if strong[","] != strong["."]:
        dec = "," if strong[","] > strong["."] else "."
        sure = True
    elif weak[","] != weak["."]:
        dec = "," if weak[","] > weak["."] else "."
        sure = False
    else:
        dec, sure = default, False
    return {"decimal": dec, "sure": sure, "strong": strong, "weak": weak}


SPACE_THOUSANDS = re.compile(r"^(-?)(\d{1,3}(?: \d{3})+)((?:,\d+)?)$")  # 4 000 · 1 502 800,00 · -12 345
LETTER_SPACED = re.compile(r"^\d(?: \d){2,}$")  # a year set letter-spaced: 2 0 1 0
DOT_THOUSANDS = re.compile(r"^(-?)(\d{1,3}(?:\.\d{3})+)((?:,\d+)?)$")  # 4.000 · 1.234.567,8
COMMA_THOUSANDS = re.compile(r"^(-?)(\d{1,3}(?:,\d{3})+)((?:\.\d+)?)$")  # 4,000 · 1,234.5 (English style)


def remove_thousands_separators(rows: list[list[str]], header_rows: int = 0) -> list[list[str]]:
    """Numbers without a thousands separator: 4 000 / 4.000 -> 4000, 1 502 800,00 -> 1502800,00; the decimal
    mark stays. Dots or commas are only removed when the table's decimal mark is known (detect_decimal), and
    only from correctly grouped numbers, so two values glued into one cell ("0 0 21 21") stay visible."""
    votes = detect_decimal(rows, header_rows)
    # all evidence counts here: one odd "1.7283" must not outvote thirty "32.300"
    comma = 3 * votes["strong"][","] + votes["weak"][","]
    dot = 3 * votes["strong"]["."] + votes["weak"]["."]
    grouped_with = DOT_THOUSANDS if comma > dot else COMMA_THOUSANDS if dot > comma else None

    def plain(cell: str) -> str:
        cell = norm(cell)
        m = SPACE_THOUSANDS.match(cell)
        if m:
            return m.group(1) + m.group(2).replace(" ", "") + m.group(3)
        if LETTER_SPACED.match(cell):
            return cell.replace(" ", "")
        m = grouped_with.match(cell) if grouped_with else None
        if m:
            return m.group(1) + re.sub(r"[.,]", "", m.group(2)) + m.group(3)
        return cell

    return [[plain(c) for c in r] for r in rows]

