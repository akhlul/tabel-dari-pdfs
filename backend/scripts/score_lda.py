"""Score extraction engines against data/work/gt.json (hand-checked Lampung Dalam Angka pages).

    cd backend && uv run python scripts/score_lda.py [--engines auto,tatr,onnx,image] [--verbose] [--only 2010]

The editions must be in the library (import them from the BPS catalog); a page's document is found by the last word
of its title (the edition year). Ground truth: scripts/groundtruth/lampung-dalam-angka.json.
Engines besides the app's own: tatr / onnx (pdfspine vision backends, need pdfspine[tatr] / pdfspine[onnx] and their
models; ONNX models are read from DATA_DIR/models/onnx) and image (pdfspine find_image_tables, OCR grid).
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pdfspine  # noqa: E402

from app.config import DATA_DIR  # noqa: E402
from app.extract import ENGINES, extract_page  # noqa: E402

D = DATA_DIR
os.environ.setdefault("PDFSPINE_ONNX_MODELS", str(D / "models" / "onnx"))


def norm(s: str | None) -> str:
    s = (s or "").replace("\u00a0", " ").replace("\u202f", " ").replace("…", "...")
    s = re.sub(r"[\u2212\u2013\u2014]", "-", s)
    s = re.sub(r"\.\s\.\s\.", "...", s)
    s = re.sub(r"\s+", " ", s).strip()
    # numbers are compared without thousands separators (the app writes 4000 for "4 000" and "4.000")
    if re.fullmatch(r"-?\d{1,3}(?:[ .]\d{3})+(?:,\d+)?", s):
        s = re.sub(r"[ .](?=\d{3})", "", s)
    return s


NUM = re.compile(r"^(?:-?\d+(?:[ .]\d{3})*(?:,\d+)?|-|\.\.\.|x)$")


def is_num(s: str) -> bool:
    return bool(NUM.match(norm(s)))


def letters(s: str) -> str:
    return re.sub(r"[^a-z]", "", unicodedata.normalize("NFKD", (s or "").lower()))


def label_key(label: str) -> str:
    """first letters of the Indonesian part of a row label ("Pembunuhan / Murder" -> "pembunuhan")"""
    return letters(re.sub(r"^\s*(?:[A-Z]|\d+)\.\s*", "", re.split(r"\s*/\s*", label)[0]))[:12]


def ext_tatr(page, backend):
    tf = page.find_tables(strategy="vision", backend=backend)
    return [{"rows": [[c or "" for c in r] for r in t.extract()], "title": "", "bbox": tuple(t.bbox)} for t in tf.tables]


def ext_image(page):
    out = []
    for t in page.find_image_tables():
        grid = {}
        for c in t.cells:
            grid[(c.row, c.col)] = c.text or ""
        nr = max((k[0] for k in grid), default=-1) + 1
        nc = max((k[1] for k in grid), default=-1) + 1
        out.append({"rows": [[grid.get((i, j), "") for j in range(nc)] for i in range(nr)], "title": "", "bbox": tuple(t.bbox)})
    return out


def run(engine, doc, pno):
    t0 = time.perf_counter()
    err = None
    try:
        if engine in ("tatr", "onnx") and engine not in ENGINES:
            tabs = ext_tatr(doc[pno - 1], engine)
        elif engine == "image":
            tabs = ext_image(doc[pno - 1])
        else:
            res = extract_page(doc, pno, engine)
            err = res.get("error")
            tabs = [{"rows": t.rows, "title": t.title, "bbox": t.bbox} for t in res["tables"]]
    except Exception as e:  # noqa: BLE001
        err, tabs = f"{type(e).__name__}: {e}", []
    return tabs, time.perf_counter() - t0, err


def score_table(gt, tabs):
    cands = []
    for t in tabs:
        rr = [[norm(c) for c in r] for r in t["rows"]]
        for i, r in enumerate(rr):
            near = " ".join(x for k in (i - 1, i, i + 1) if 0 <= k < len(rr) for x in rr[k] if not is_num(x))
            cands.append(([c for c in r if is_num(c)], letters(near), " ".join(r)))
    used, ok, missed = set(), 0, []
    for gr in gt["rows"]:
        want = [norm(v) for v in gr[1:] if is_num(v)]
        key = label_key(gr[0])
        lab_nums = set(re.findall(r"\d+", gr[0]))
        hit = -1
        for i, (got, near, _) in enumerate(cands):
            if i in used:
                continue
            g = list(got)
            while g and len(g) > len(want) and (g[0] in lab_nums or re.fullmatch(r"\d{1,2}\.?", g[0])):
                g = g[1:]
            if g == want and key in near:
                hit = i
                break
        if hit >= 0:
            used.add(hit)
            ok += 1
        else:
            missed.append(gr[0][:22])
    pool = {}
    for t in tabs:
        for r in t["rows"]:
            for c in r:
                c = norm(c)
                if is_num(c):
                    pool[c] = pool.get(c, 0) + 1
    vals = vals_ok = 0
    for gr in gt["rows"]:
        for v in gr[1:]:
            v = norm(v)
            if is_num(v) and v not in ("-", "..."):
                vals += 1
                if pool.get(v, 0) > 0:
                    vals_ok += 1
                    pool[v] -= 1
    text = letters(" ".join(c for t in tabs for r in t["rows"] for c in r))
    labels_ok = sum(1 for gr in gt["rows"] if label_key(gr[0]) in text)
    title_ok = any(gt["title"] in (t["title"] or "") for t in tabs)
    return dict(rows_ok=ok, rows=len(gt["rows"]), vals_ok=vals_ok, vals=vals, labels_ok=labels_ok, title_ok=int(title_ok)), missed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engines", default="auto")
    ap.add_argument("--gt", default=str(Path(__file__).resolve().parent / "groundtruth" / "lampung-dalam-angka.json"))
    ap.add_argument("--only", default="")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    engines = a.engines.split(",")
    con = sqlite3.connect(D / "library.db")
    docs = {}
    for did, title in con.execute("select id, title from documents"):
        docs[title.split()[-1]] = glob.glob(str(D / "docs" / did / "*.pdf"))[0]
    gt = json.load(open(a.gt))["pages"]
    tot = {e: dict(rows_ok=0, rows=0, vals_ok=0, vals=0, labels_ok=0, titles=0, title_ok=0, fp=0, s=0.0, err=0) for e in engines}
    lines = []
    for p in gt:
        if a.only and a.only not in p["doc"]:
            continue
        doc = pdfspine.open(docs[p["doc"]])
        row = f"{p['doc']:>9} p{p['page']:<4} {p.get('kind', 'text'):5}"
        for e in engines:
            tabs, s, err = run(e, doc, p["page"])
            acc = tot[e]
            acc["s"] += s
            if err:
                acc["err"] += 1
                if a.verbose:
                    print(f"  ERR {e} {p['doc']} p{p['page']}: {err}", file=sys.stderr)
            if not p["tables"]:
                acc["fp"] += len(tabs)
                row += f" | {e}: {'ok' if not tabs else 'FP%d' % len(tabs):>9}"
                continue
            # tables of one GT page are scored together
            for g in p["tables"]:
                r, missed = score_table(g, tabs)
                for k, v in r.items():
                    acc[k] += v
                acc["titles"] += 1
                row += f" | {e}: {r['rows_ok']:>2}/{r['rows']:<2}{'T' if r['title_ok'] else ' '}{s:5.1f}s"
                if a.verbose and missed:
                    print(f"  {e} {p['doc']} p{p['page']}: missed {'; '.join(missed)}", file=sys.stderr)
        lines.append(row)
    print("\n".join(lines))
    pct = lambda x, y: f"{100 * x / y:5.1f}%" if y else "  -  "  # noqa: E731
    print()
    print("engine".ljust(10) + "rows exact  values   labels  titles  false-pos  errors  time")
    for e in engines:
        c = tot[e]
        print(f"{e:10}{pct(c['rows_ok'], c['rows']):>10} {pct(c['vals_ok'], c['vals']):>8} {pct(c['labels_ok'], c['rows']):>8}"
              f" {c['title_ok']:>3}/{c['titles']:<3} {c['fp']:>8} {c['err']:>7} {c['s']:6.1f}s")


if __name__ == "__main__":
    main()
