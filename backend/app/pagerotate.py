"""Page rotation for pages whose table is printed sideways or upside down.

Most BPS pages hold upright text, but a wide table is sometimes typeset turned by 90° on a portrait page
(the "Proyeksi Penduduk" books), and a scan may lie on its side. The text says which way it runs:

    dir (1, 0)   upright               dir (-1, 0)  upside down            dir (0, -1) / (0, 1)  sideways

A page whose text mostly runs up or down is turned so it reads normally (90° / 270°), one that runs
backwards by 180°. The result is stored per document in `documents.page_rotations` (computed once, then
cached); a person can override a page (`page_rotation_overrides`) when the detection is wrong.

The stored rotation is what the viewer displays, what extraction reads (boxes are mapped back to the page
as stored) and what the table snapshot renders, so all three agree.
"""

from __future__ import annotations

import json

import pdfspine

from . import db
from .config import DOCS_DIR

# enough text to call a page sideways (a stray rotated footer or watermark is not)
ROTATED_MIN_CHARS = 200
# ... and clearly more than the upright text on the page
ROTATED_DOMINANCE = 3


def _pdf_path(document_id: str):
    return DOCS_DIR / document_id / "source.pdf"


def detect(path) -> list[int]:
    """Rotation (0, 90, 180, 270, clockwise) needed per page to read it upright."""
    pdf = pdfspine.open(str(path))
    rotations: list[int] = []
    for page in pdf:
        upright = upside_down = upwards = downwards = 0
        for block in page.get_text("rawdict").get("blocks", []):
            for line in block.get("lines", []):
                dx, dy = line.get("dir", (1.0, 0.0))
                chars = sum(len(span.get("chars", [])) for span in line.get("spans", []))
                if abs(dy) <= 0.05:
                    if dx > 0:
                        upright += chars
                    elif dx < 0:
                        upside_down += chars
                elif abs(dx) <= 0.05:
                    if dy < 0:
                        upwards += chars  # reads bottom-to-top: turn the page 90° clockwise
                    else:
                        downwards += chars
        sideways = upwards + downwards
        horizontal = upright + upside_down
        if sideways >= ROTATED_MIN_CHARS and sideways > ROTATED_DOMINANCE * horizontal:
            rotations.append(90 if upwards >= downwards else 270)
        elif upside_down >= ROTATED_MIN_CHARS and upside_down > ROTATED_DOMINANCE * upright:
            rotations.append(180)
        else:
            rotations.append(0)
    return rotations


def _detected(document: dict) -> list[int]:
    """The detected rotations of a document, computed once and kept in its row."""
    try:
        cached = json.loads(document.get("page_rotations") or "[]")
    except ValueError:
        cached = []
    if len(cached) == document["page_count"]:
        return [int(r) % 360 for r in cached]
    try:
        rotations = detect(_pdf_path(document["id"]))
    except Exception:  # an unreadable PDF has no rotation to apply; extraction reports the real error
        rotations = [0] * document["page_count"]
    with db.db() as con:
        con.execute("UPDATE documents SET page_rotations=? WHERE id=?", (json.dumps(rotations), document["id"]))
    return rotations


def effective_rotations(document: dict) -> list[int]:
    """Per page: the rotation set by hand, else the detected one (0 when nothing is needed)."""
    detected = _detected(document)
    try:
        overrides = json.loads(document.get("page_rotation_overrides") or "{}")
    except ValueError:
        overrides = {}
    return [int(overrides.get(str(page + 1), detected[page])) % 360 for page in range(document["page_count"])]


def rotation_of(document: dict, page: int) -> int:
    """The rotation of one page (1-based)."""
    return effective_rotations(document)[page - 1]


def rotation_for(document_id: str, page: int) -> int:
    """The rotation of one page of a document (0 when unknown)."""
    with db.db() as con:
        row = db.row(con.execute("SELECT * FROM documents WHERE id=?", (document_id,)).fetchone())
    if not row or not 1 <= page <= row["page_count"]:
        return 0
    return rotation_of(row, page)


def set_override(document_id: str, page: int, rotation: int | None) -> list[int]:
    """Turn one page by hand (`rotation` in 0/90/180/270), or go back to the detected rotation (None)."""
    with db.db() as con:
        row = db.row(con.execute("SELECT * FROM documents WHERE id=?", (document_id,)).fetchone())
    if not row:
        raise KeyError(document_id)
    if not 1 <= page <= row["page_count"]:
        raise ValueError(f"Page {page} is not in this document")
    if rotation is not None and rotation not in (0, 90, 180, 270):
        raise ValueError("A rotation is 0, 90, 180 or 270")
    try:
        overrides = json.loads(row.get("page_rotation_overrides") or "{}")
    except ValueError:
        overrides = {}
    if rotation is None:
        overrides.pop(str(page), None)
    else:
        overrides[str(page)] = rotation
    with db.db() as con:
        con.execute("UPDATE documents SET page_rotation_overrides=? WHERE id=?", (json.dumps(overrides), document_id))
    return effective_rotations({**row, "page_rotation_overrides": json.dumps(overrides)})
