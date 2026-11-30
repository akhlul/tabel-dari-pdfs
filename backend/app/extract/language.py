"""Indonesian only: BPS tables are bilingual ("Jumlah / Total", "Kabupaten/Kota  Regency/Municipality", an
English line under each title). The English part is dropped at extraction.

* Born-digital pages set the English text in its own font (usually italic). A font whose words are mostly
  common English words, on a page that also has a mostly-Indonesian font, is an English font. Its words are
  still used to find tables and captions (the layout stays the same), but are left out of the cell, title and
  note text, so English header lines, label lines ("Lampung Barat Regency") and note lines ("Source: ...")
  disappear. Words with digits are always kept.
* Scans (OCR) have no fonts. There the English part of "Indonesian / English" is removed when it reads as
  English, and caption / note lines that read as English are left out.

TABLE_TEXT_LANGUAGE=both keeps the English text.
"""

from __future__ import annotations

import os
import re
from collections import defaultdict

from .words import Word

KEEP_ENGLISH_TEXT = os.getenv("TABLE_TEXT_LANGUAGE", "indonesian").strip().lower() == "both"

# words only one of the two languages uses (not "per", "regional", "april", "september", "november", "unit",
# which Indonesian writes the same way)
ENGLISH_MARKERS = frozenset("""
of and by in the to for at on from with total number regency regencies municipality municipalities city cities
province provinces year years month months source sources note notes type types kind area production price prices
value values people persons population male female sex age group groups village villages district districts
subdistrict school schools students teachers january february march may june july august october december other
others average rate percent units according table tables figure figures continued harvested planted land rice
workers employment growth domestic gross state realization export exports import imports country countries
destination tons thousand thousands million billion hectare hectares
""".split())
INDONESIAN_MARKERS = frozenset("""
dan di menurut dengan dari untuk pada yang jumlah kabupaten kota provinsi propinsi tahun bulan sumber catatan
keterangan jenis luas produksi harga nilai penduduk laki perempuan kelamin umur kelompok desa kecamatan sekolah murid
guru januari februari pebruari maret mei juni juli agustus oktober nopember desember lainnya rata persen banyaknya
tabel lanjutan sambungan bersambung panen tanam lahan padi tenaga kerja pertumbuhan realisasi
""".split())

_WORD = re.compile(r"[A-Za-z]+")
TABLE_NUMBER = re.compile(r"^\d+(?:\.\d+)+\.?$")  # 4.5.1


def _language_votes(text: str) -> tuple[int, int]:
    """(English marker words, Indonesian marker words) in `text`."""
    words = [w.lower() for w in _WORD.findall(text)]
    return sum(w in ENGLISH_MARKERS for w in words), sum(w in INDONESIAN_MARKERS for w in words)


def _reads_as_english(text: str) -> bool:
    english, indonesian = _language_votes(text)
    return english >= 1 and indonesian == 0


def english_fonts(words: list[Word]) -> set[str]:
    """Fonts of the page that carry the English text (empty when the page is not bilingual by font)."""
    votes: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for w in words:
        if w.font:
            english, indonesian = _language_votes(w.text)
            votes[w.font][0] += english
            votes[w.font][1] += indonesian
    # an italic font needs less evidence: BPS sets the English translation in italics
    english = {f for f, (en, idn) in votes.items()
               if (en >= 2 and en > 2 * idn) or (f.endswith("(italic)") and en >= 1 and idn == 0)}
    indonesian = {f for f, (en, idn) in votes.items() if idn >= 2 and idn > 2 * en}
    return english if indonesian else set()


def mark_english_words(words: list[Word]) -> None:
    """Mark the words set in an English font (words with digits or Indonesian words never are)."""
    if KEEP_ENGLISH_TEXT:
        return
    fonts = english_fonts(words)
    for w in words:
        # an Indonesian word ("Lanjutan", "Tabel/Continued") is never English, even in the English font
        w.english = w.font in fonts and not any(ch.isdigit() for ch in w.text) and _language_votes(w.text)[1] == 0


_SLASH_PAIR = re.compile(r"\s*/\s*")


ENGLISH_PART_MAX_WORDS = 6  # "Number of Births by Regency" yes; a whole sentence is not a label's translation


def drop_english_part(text: str) -> str:
    """'Jumlah/Total' -> 'Jumlah'; 'Bulan / Month' -> 'Bulan'; 'Kabupaten/Kota' stays. For text without font
    information (scans): the part after a slash goes when it reads as English and is short; it ends at a colon
    ('Sumber/Source: Badan Pusat Statistik' -> 'Sumber: Badan Pusat Statistik'). Numbers in it stay, unless they
    repeat the Indonesian ('Tabel 7.5 / Continued Table 7.5' -> 'Tabel 7.5')."""
    if KEEP_ENGLISH_TEXT or "/" not in text:
        return text
    parts = _SLASH_PAIR.split(text)
    kept = [parts[0]]
    removed = False
    for part in parts[1:]:
        english, colon, rest = part.partition(":")
        if _reads_as_english(english) and len(_WORD.findall(english)) <= ENGLISH_PART_MAX_WORDS:
            removed = True
            known = {k.strip(".:") for k in " ".join(kept).split()}
            numbers = [t for t in english.split() if any(ch.isdigit() for ch in t) and t.strip(".:") not in known]
            tail = " ".join(numbers) + (f"{colon}{rest}" if colon else "")
            kept[-1] = f"{kept[-1]} {tail}".rstrip() if numbers else kept[-1] + tail
        else:
            kept.append(part)
    if not removed:
        return text
    return tidy("/".join(kept))


def drop_english_header_cells(rows: list[list[str]]) -> list[list[str]]:
    """Header cells (rows above the first row with a value) that read as English ('Country of Destination'),
    for pages where English and Indonesian share one font."""
    if KEEP_ENGLISH_TEXT:
        return rows
    from .quality import is_value

    first_body = next((i for i, r in enumerate(rows) if any(is_value(c) for c in r[1:])), len(rows))
    return [[(_indonesian_header(c) if i < first_body else c) for c in r] for i, r in enumerate(rows)]


def _indonesian_header(cell: str) -> str:
    """'Country of Destination' -> ''; 'Bulan Month' / 'Jumlah Total' / 'Kabupaten/Kota Regency' -> the
    Indonesian words before the first English word (two lines of a header cell read as one)."""
    if _reads_as_english(cell):
        return ""
    words = cell.split()
    for k, word in enumerate(words[1:], start=1):
        if any(w.lower() in ENGLISH_MARKERS for w in _WORD.findall(word)):
            head, tail = " ".join(words[:k]), " ".join(words[k:])
            if _language_votes(tail)[1] == 0 and _language_votes(head)[0] == 0:
                numbers = " ".join(t for t in words[k:] if any(ch.isdigit() for ch in t) and t not in words[:k])
                return f"{head} {numbers}".strip()
            break
    return cell


def drop_english_lines(lines: list[str]) -> list[str]:
    """Caption or note lines without the ones that read as English ('Number of Crimes, Reported ...')."""
    if KEEP_ENGLISH_TEXT:
        return lines
    return [ln for ln in lines if not _reads_as_english(ln)]


def output_text(words: list[Word]) -> str:
    """Caption or note text of some words without the English ones; a run whose only non-English words are
    numbers ("Province, 2015", "Continued Table 4.1.36") goes entirely, the numbers repeat the Indonesian."""
    from .words import join_words

    kept = [w for w in words if not w.english]
    if len(kept) < len(words) and not any(ch.isalpha() for w in kept for ch in w.text):
        # only a table number survives ("Table 4.5.1 Number of Hajj Pilgrims ..." -> "4.5.1")
        return " ".join(w.text for w in kept if TABLE_NUMBER.match(w.text))
    # "Tabel 7.5 / Continued Table 7.5": a number right after English words that repeats one already kept
    ordered = sorted(words, key=lambda w: (round(w.cy), w.x0))
    seen_numbers: set[str] = set()
    after_english = False
    dropped: set[int] = set()
    for w in ordered:
        number = w.text.strip(".:/")
        if w.english:
            after_english = True
        elif any(ch.isdigit() for ch in number) and not any(ch.isalpha() for ch in number):
            if after_english and number in seen_numbers:
                dropped.add(id(w))
            seen_numbers.add(number)
        elif any(ch.isalpha() for ch in w.text):
            after_english = False
    return tidy(join_words([w for w in kept if id(w) not in dropped]))


def tidy(text: str) -> str:
    """Slashes and spaces left behind after English words were removed."""
    text = re.sub(r"\s*/\s*(?=$|[)\]:,])", "", text)  # a slash left at the end
    text = re.sub(r"(?<=[A-Za-z])\s*/\s*(?=\d)", " ", text)  # "Tabel/ 4.2.1" -> "Tabel 4.2.1"
    text = re.sub(r"^\s*/\s*", "", text)  # a slash left at the start
    return re.sub(r"\s{2,}", " ", text).strip()
