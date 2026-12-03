"""Import the BPS publications listed in a markdown file (tables of `| Year | Title | Source | Size | [pdf](url) |`).

The download links in such a list expire ("Invalid Token"), so every row is matched by title (and BPS Pusat /
Lampung) to a publication in the BPS Web API, and the PDF is fetched through the app's import queue: the same
download, storage and table search as the "Import from BPS" page. Documents already in the library are skipped.

Run it with OCR=fail so that a scan fails instead of being read by OCR (see README, "OCR"):

    OCR=fail uv run python scripts/import_md.py ~/path/bps_publications_download.md [--cache ids.json] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import bps, db, imports  # noqa: E402

DOMAINS = {"Pusat": "0000", "Lampung": "1800"}
ROW = re.compile(r"\|\s*(\d{4})\s*\|(.*)\|\s*(Pusat|Lampung)\s*\|\s*([\d.,]+ \w+)\s*\|\s*\[pdf\]\((\S+)\)\s*\|")


def norm(s: str) -> str:
    return re.sub(r"\W+", "", s.lower())


def parse(md: str) -> list[dict]:
    out = []
    for line in md.splitlines():
        if m := ROW.match(line):
            out.append({"year": int(m[1]), "title": m[2].strip(), "domain": DOMAINS[m[3]], "size": m[4]})
    return out


def search(domain: str, keyword: str, year: int | None, page: int) -> dict:
    for wait in (2, 5, 15, 30, 60, 120):  # the BPS API answers 429 when asked too fast
        try:
            r = bps.search("publication", domain=domain, keyword=keyword, year=year, page=page)
            time.sleep(0.4)
            return r
        except bps.BpsError as e:
            if "429" not in str(e) and "unreachable" not in str(e):
                raise
            time.sleep(wait)
    raise RuntimeError("BPS API keeps refusing")


def find(item: dict) -> dict | None:
    """The API publication with this exact title (ignoring case and punctuation)."""
    want, words = norm(item["title"]), item["title"].split()
    seen: set = set()
    for kw, yr in ((item["title"], item["year"]), (item["title"], None), (" ".join(words[:5]), item["year"]),
                   (" ".join(words[:5]), None), (" ".join(words[:3]), item["year"])):
        if (kw, yr) in seen:
            continue
        seen.add((kw, yr))
        page = 1
        while page <= 3:
            r = search(item["domain"], kw, yr, page)
            for x in r["items"]:
                if norm(x["title"]) == want:
                    return x
            if page >= r["pages"]:
                break
            page += 1
    return None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("md", type=Path)
    ap.add_argument("--cache", type=Path, help="JSON file: BPS ids found so far (read and written)")
    ap.add_argument("--dry-run", action="store_true", help="only resolve ids and say what would be imported")
    ap.add_argument("--engine", default="auto")
    args = ap.parse_args()

    items = parse(args.md.read_text())
    cache: dict[str, dict | None] = json.loads(args.cache.read_text()) if args.cache and args.cache.exists() else {}
    print(f"{len(items)} rows in {args.md.name}")
    for k, it in enumerate(items, 1):
        key = f"{it['domain']}|{norm(it['title'])}"
        if cache.get(key):
            continue
        x = find(it)
        cache[key] = x and {"id": x["id"], "title": x["title"], "size": x["size"], "cover": x["cover"]}
        print(f"[{k}/{len(items)}] {'ok  ' if x else 'MISS'} {it['domain']} {it['title'][:70]}", flush=True)
        if args.cache:
            args.cache.write_text(json.dumps(cache, ensure_ascii=False))

    todo, missed = [], []
    for it in items:
        hit = cache.get(f"{it['domain']}|{norm(it['title'])}")
        if not hit:
            missed.append(it)
        else:
            todo.append({"kind": "publication", "id": hit["id"], "domain": it["domain"], "lang": "ind",
                         "title": hit["title"], "cover": hit["cover"], "size": hit["size"], "extract": True,
                         "engine": args.engine})
    print(f"matched {len(todo)}, not found at BPS {len(missed)}")
    for it in missed:
        print("  not found:", it["domain"], it["year"], it["title"])
    if args.dry_run:
        return

    db.init()
    added = imports.enqueue(todo, by=None)
    have = sum(1 for a in added if a.get("existing"))
    waiting = [a["import"]["id"] for a in added if not a.get("existing")]
    print(f"already in the library: {have}; queued: {len(waiting)}")
    imports.start()
    last = None
    while True:
        with db.db() as con:
            rows = db.rows(con.execute(
                f"SELECT id, status, title, error FROM imports WHERE id IN ({','.join('?' * len(waiting))})",
                waiting)) if waiting else []
        counts: dict[str, int] = {}
        for r in rows:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        if counts != last:
            print(time.strftime("%H:%M:%S"), counts, flush=True)
            last = counts
        if not any(r["status"] in imports.ACTIVE for r in rows):
            break
        time.sleep(5)
    for r in rows:
        if r["status"] != "done":
            print(f"  {r['status']}: {r['title'][:70]} -- {r['error']}")


if __name__ == "__main__":
    main()
