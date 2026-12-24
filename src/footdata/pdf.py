"""Words with their positions from a PDF's text layer (optional extra ``footdata[pdf]``).

The only module that imports pypdfium2 (PDFium, the PDF engine of Chrome). Pages are read
as characters with boxes; footdata groups them into words itself, so the parsers built on
top (e.g. ``fifa_report``) depend only on :class:`Word`.

Coordinates are PDF points with the origin at the top-left of the page (``top`` grows
downwards), like most layout tools.
"""

from __future__ import annotations

import ctypes
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from footdata.errors import FootdataError

INSTALL_HINT = "Reading PDF reports needs the optional extra: pip install 'footdata[pdf]'"


@dataclass(frozen=True)
class Word:
    page: int  # 1-based
    x0: float
    x1: float
    top: float
    bottom: float
    text: str
    size: float

    @property
    def xc(self) -> float:
        return (self.x0 + self.x1) / 2


def _pdfium() -> tuple[Any, Any]:
    try:
        import pypdfium2
        import pypdfium2.raw
    except ImportError as exc:
        raise FootdataError(INSTALL_HINT) from exc
    return pypdfium2, pypdfium2.raw


def page_count(path: Path) -> int:
    pdfium, _ = _pdfium()
    pdf = pdfium.PdfDocument(str(path))
    try:
        return len(pdf)
    finally:
        pdf.close()


def words(path: Path, pages: Iterable[int] | None = None) -> list[Word]:
    """Every word of ``path`` (or of the 1-based ``pages``), in reading order per page."""
    pdfium, raw = _pdfium()
    pdf = pdfium.PdfDocument(str(path))
    try:
        numbers = range(1, len(pdf) + 1) if pages is None else list(pages)
        out: list[Word] = []
        for number in numbers:
            page = pdf[number - 1]
            text_page = page.get_textpage()
            out.extend(_page_words(number, page.get_height(), text_page, raw))
            text_page.close()
            page.close()
        return out
    finally:
        pdf.close()


def _page_words(number: int, height: float, text_page: Any, raw: Any) -> Iterator[Word]:
    x = ctypes.c_double()
    y = ctypes.c_double()
    loose = raw.FS_RECTF()
    stream: list[_Char | None] = []  # None = a break (whitespace or an unmapped glyph)
    generated: list[bool] = []
    for i in range(text_page.count_chars()):
        text = chr(raw.FPDFText_GetUnicode(text_page.raw, i))
        if text == "\x02":  # PDFium's code for a hyphen at a line break ("ATTIAT-/ALLAH")
            text = "-"
        if not text.strip() or text in "\x00\ufffd":
            stream.append(None)
            generated.append(bool(raw.FPDFText_IsGenerated(text_page.raw, i)))
            continue
        size = float(raw.FPDFText_GetFontSize(text_page.raw, i))
        left, bottom, right, top = text_page.get_charbox(i)
        raw.FPDFText_GetCharOrigin(text_page.raw, i, ctypes.byref(x), ctypes.byref(y))
        raw.FPDFText_GetLooseCharBox(text_page.raw, i, ctypes.byref(loose))
        stream.append(
            (text, left, right, height - top, height - bottom, size, height - y.value)
            + (loose.left, loose.right)
        )
        generated.append(False)
    chars: list[_Char] = []
    i = 0
    while i < len(stream):
        ch = stream[i]
        if ch is not None:
            chars.append(ch)
            i += 1
            continue
        j = i
        while j < len(stream) and stream[j] is None:
            j += 1
        nxt = stream[j] if j < len(stream) else None
        soft = all(generated[i:j])
        if chars and not (soft and nxt is not None and _touch(chars[-1], nxt)):
            # a break: place it just after the previous character, where it was typed
            prev = chars[-1]
            chars.append((" ", prev[2], prev[2], *prev[3:7], prev[8], prev[8]))
        i = j
    yield from _group(number, chars)


def _touch(prev: _Char, nxt: _Char) -> bool:
    """PDFium guesses spaces and line breaks from glyph positions: letter-spaced text gets
    one after every letter, narrow-set numbers get one inside ("2 2" for 22). A guessed
    break between glyphs on one baseline that almost touch is not a word break."""
    return abs(nxt[6] - prev[6]) < 0.5 and _tight(prev, nxt)


def _tight(prev: _Char, nxt: _Char) -> bool:
    """Glyphs set as one word: the gap between their advance boxes (PDFium's loose boxes)
    is under a tenth of the font size. Measured in the WC 2022 reports: letters, tracked
    or kerned, -0.06 to 0.07; words >= 0.11; the digits of a narrow-set shirt number up to
    0.12 (numbers in separate cells are far apart)."""
    size = max(prev[5], nxt[5])
    digits = prev[0].isdigit() and nxt[0].isdigit()
    return -0.25 * size <= nxt[7] - prev[8] <= (0.2 if digits else 0.1) * size


_Char = tuple[str, float, float, float, float, float, float, float, float]
# text, x0, x1, top, bottom, size, baseline, advance-box x0, advance-box x1


def _group(number: int, chars: list[_Char]) -> Iterator[Word]:
    """Join characters into words: lines by baseline, then left to right. Neighbours on
    the page join if they follow each other in the content stream with no break between
    and their advance boxes almost touch (:func:`_tight`). Glyphs drawn apart in the
    stream never join: a shirt number is drawn apart from the name it touches
    ("20MAC ALLISTER")."""
    seq = [(ch, k) for k, ch in enumerate(chars) if ch[0] != " "]
    lines: list[list[tuple[_Char, int]]] = []
    for item in sorted(seq, key=lambda c: (c[0][6], c[0][1])):
        ch = item[0]
        if lines and abs(ch[6] - lines[-1][0][0][6]) < max(ch[5], lines[-1][0][0][5]) * 0.3:
            lines[-1].append(item)
        else:
            lines.append([item])
    for line in lines:
        current: list[_Char] = []
        last = -2
        for ch, k in sorted(line, key=lambda c: c[0][1]):
            if current and (k != last + 1 or not _tight(current[-1], ch)):
                yield from _word(number, current)
            current.append(ch)
            last = k
        yield from _word(number, current)


def _word(number: int, current: list[_Char]) -> Iterator[Word]:
    if current:
        yield Word(
            page=number,
            x0=min(c[1] for c in current),
            x1=max(c[2] for c in current),
            top=min(c[3] for c in current),
            bottom=max(c[4] for c in current),
            text="".join(c[0] for c in current),
            size=max(c[5] for c in current),
        )
        current.clear()
