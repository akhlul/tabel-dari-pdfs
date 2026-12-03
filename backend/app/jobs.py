"""Background extraction jobs (thread pool, progress persisted in SQLite)."""

from __future__ import annotations

import re
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import db
from .config import JOB_WORKERS, JOBS_PER_USER, OCR_FAIL_RATIO
from .documents import open_pdf, pdf_path
from .extract import ENGINES, OCR_MODE, Table, extract_page
from .extract.quality import COL_NO, is_value
from .extract.words import page_words, text_layer_usable
from .pagerotate import effective_rotations

_pool = ThreadPoolExecutor(max_workers=JOB_WORKERS, thread_name_prefix="extract")
_cancel: set[str] = set()
_lock = threading.Lock()
YEAR = re.compile(r"^(?:19|20)\d\d\**$")


class JobConflict(Exception):
    """A job is already queued / running on this document (`job`), or the user has too many jobs."""

    def __init__(self, message: str, job: dict | None = None):
        super().__init__(message)
        self.job = job


def active_job(con, doc_id: str) -> dict | None:
    return db.row(con.execute(f"SELECT * FROM jobs WHERE document_id=? AND {db.ACTIVE_JOB}", (doc_id,)).fetchone())


def guess_header_rows(rows: list[list[str]]) -> int:
    for i, r in enumerate(rows[:8]):
        cells = [c for c in r if c]
        if len(cells) >= 2 and sum(1 for c in cells if COL_NO.match(c)) >= len(cells) - 1:
            return i + 1  # BPS "(1) (2) (3)" numbering row closes the header
        values = [c for c in cells[1:] if is_value(c)]
        if values and not all(YEAR.match(c) or COL_NO.match(c) for c in values):
            return i  # first row carrying real numbers starts the body
    return 1 if len(rows) > 1 else 0


def _overlaps(a, b) -> bool:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return False
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])) or 1
    return w * h / small > 0.5


def save_tables(con, doc_id: str, page: int, tables: list[Table], *, job_id: str | None, origin: str,
                replace: bool, by: str | None = None) -> list[str]:
    now = time.time()
    kept = db.rows(con.execute(
        "SELECT id,bbox,edited,origin,status,deleted FROM tables WHERE document_id=? AND page=?", (doc_id, page)))
    touched = lambda k: k["edited"] or k["origin"] != "job" or k["status"] != "none" or k["deleted"]  # noqa: E731
    if replace:
        con.execute("DELETE FROM tables WHERE document_id=? AND page=? AND edited=0 AND origin='job' "
                    "AND status='none' AND deleted=0", (doc_id, page))
        kept = [k for k in kept if touched(k)]
    # tables the user edited, flagged or deleted are decisions: never re-create a table on top of them
    protected = [k["bbox"] for k in kept if touched(k)]
    start = len(kept)
    ids = []
    for i, t in enumerate(tables):
        if origin == "job" and any(_overlaps(t.bbox, b) for b in protected):
            continue
        tid = db.new_id()
        bbox = db.dumps(list(t.bbox))
        con.execute(
            "INSERT INTO tables (id,document_id,job_id,page,idx,bbox,original_bbox,engine,origin,title,notes,header_rows,"
            "rows,original_rows,merges,original_merges,edited,created_at,updated_at,created_by,updated_by) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?,?,?)",
            (tid, doc_id, job_id, page, start + i, bbox, bbox, t.engine, origin, t.title, t.notes,
             guess_header_rows(t.rows), db.dumps(t.rows), db.dumps(t.rows), db.dumps(t.merges), db.dumps(t.merges),
             now, now, by, by),
        )
        ids.append(tid)
    return ids


def create_job(doc: dict, engine: str, pages: list[int] | None, replace: bool = True,
               by: str | None = None, limit: bool = True, skip_ocr: bool = False) -> dict:
    """Queue an extraction job. Raises JobConflict when one is already active on the document (two jobs on one
    document would overwrite each other's tables), or when `by` already has JOBS_PER_USER jobs waiting / running.
    skip_ocr: only search the pages that have a text layer; the others are skipped (with a warning), not OCR'd."""
    if engine not in ENGINES or not ENGINES[engine].available:
        raise ValueError(f"Engine not available: {engine}")
    if pages:
        pages = sorted({p for p in pages if 1 <= p <= doc["page_count"]})
        if not pages:
            raise ValueError("No valid pages selected")
    job_id = db.new_id()
    total = len(pages) if pages else doc["page_count"]
    with db.db() as con, db.tx(con):
        if (running := active_job(con, doc["id"])):
            raise JobConflict("Tables are already being found in this document. Wait until that finishes, "
                              "or cancel it first.", running)
        if limit and by and JOBS_PER_USER and con.execute(f"SELECT COUNT(*) FROM jobs WHERE created_by=? AND {db.ACTIVE_JOB}",
                                                (by,)).fetchone()[0] >= JOBS_PER_USER:
            raise JobConflict(f"You already have {JOBS_PER_USER} documents being processed. "
                              "Wait until one finishes.")
        try:
            con.execute(
                "INSERT INTO jobs (id,document_id,engine,pages,status,total,created_at,created_by,skip_ocr) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (job_id, doc["id"], engine, db.dumps(pages) if pages else None, "queued", total, time.time(), by,
                 int(skip_ocr)),
            )
        except sqlite3.IntegrityError as e:  # jobs_one_active: another request was faster
            raise JobConflict("Tables are already being found in this document.", active_job(con, doc["id"])) from e
        job = db.row(con.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
    _pool.submit(_run, job_id, doc["id"], engine, pages or list(range(1, doc["page_count"] + 1)), replace, by,
                 skip_ocr)
    return job  # type: ignore[return-value]


def cancel(job_id: str) -> None:
    with _lock:
        _cancel.add(job_id)


def _no_text_pages(pdf, pages: list[int]) -> list[int]:
    """The pages without a usable text layer (scans, text converted to outlines): they need OCR."""
    bad = []
    for p in pages:
        try:
            page = pdf[p - 1]
            if not text_layer_usable(page, page_words(page)):
                bad.append(p)
        except Exception:  # noqa: BLE001  an unreadable page is the extraction's problem, not a reason to skip it
            continue
    return bad


def _page_list(pages: list[int]) -> str:
    return "p" + ", ".join(map(str, pages[:8])) + (" ..." if len(pages) > 8 else "")


def _needs_ocr(bad: list[int], pages: list[int]) -> str | None:
    """OCR=fail: an error message when more than OCR_FAIL_RATIO of the pages have no usable text layer,
    checked before any table is saved. A cover or a photo page is fine."""
    if len(bad) <= OCR_FAIL_RATIO * len(pages):
        return None
    return f"Needs OCR: {len(bad)} of {len(pages)} pages have no text layer ({_page_list(bad)})"


def _run(job_id: str, doc_id: str, engine: str, pages: list[int], replace: bool, by: str | None = None,
         skip_ocr: bool = False) -> None:
    with db.db() as con:
        con.execute("UPDATE jobs SET status='running', started_at=? WHERE id=?", (time.time(), job_id))
        try:
            pdf = open_pdf(pdf_path(doc_id))
            rotations = effective_rotations(db.row(con.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()))
            found = 0
            errors: list[str] = []
            warning = None
            if skip_ocr or OCR_MODE == "fail":
                bad = _no_text_pages(pdf, pages)
                if skip_ocr:
                    if bad:
                        warning = (f"Warning: {len(bad)} of {len(pages)} pages were skipped, they need OCR "
                                   f"({_page_list(bad)}). Tables on them were not found.")
                        skipped = set(bad)
                        pages = [p for p in pages if p not in skipped]
                        con.execute("UPDATE jobs SET total=? WHERE id=?", (len(pages), job_id))
                elif (msg := _needs_ocr(bad, pages)):
                    con.execute("UPDATE jobs SET status='error', error=?, finished_at=? WHERE id=?",
                                (msg, time.time(), job_id))
                    return
            for n, page in enumerate(pages, 1):
                with _lock:
                    if job_id in _cancel:
                        _cancel.discard(job_id)
                        con.execute("UPDATE jobs SET status='cancelled', finished_at=? WHERE id=?", (time.time(), job_id))
                        return
                res = extract_page(pdf, page, engine, rotation=rotations[page - 1])
                if res.get("error"):
                    errors.append(f"p{page}: {res['error']}")
                with db.tx(con):
                    ids = save_tables(con, doc_id, page, res["tables"], job_id=job_id, origin="job", replace=replace,
                                      by=by)
                    found += len(ids)
                    con.execute("UPDATE jobs SET done=?, found=? WHERE id=?", (n, found, job_id))
            con.execute(
                "UPDATE jobs SET status='done', finished_at=?, error=? WHERE id=?",
                (time.time(), "; ".join(([warning] if warning else []) + errors[:5]) or None, job_id),
            )
            con.execute("UPDATE documents SET updated_at=? WHERE id=?", (time.time(), doc_id))
        except Exception as e:
            if con.in_transaction:
                con.execute("ROLLBACK")
            con.execute(
                "UPDATE jobs SET status='error', error=?, finished_at=? WHERE id=?",
                (f"{type(e).__name__}: {e}", time.time(), job_id),
            )
        finally:
            with _lock:  # a cancel that arrived after the last page
                _cancel.discard(job_id)
            _finish_import(con, job_id)


def _finish_import(con, job_id: str) -> None:
    """An import re-linked to this job (retried from the queue, e.g. "Scan Text Pages Only") is not watched by the
    import worker: give it the job's outcome."""
    j = db.row(con.execute("SELECT status, error FROM jobs WHERE id=?", (job_id,)).fetchone())
    if not j or j["status"] in ("queued", "running"):
        return
    st = j["status"] if j["status"] in ("done", "cancelled") else "error"
    err = f"Finding tables failed: {j['error']}" if st == "error" else None
    con.execute("UPDATE imports SET status=?, error=?, finished_at=? WHERE job_id=? AND status='extracting'",
                (st, err, time.time(), job_id))
