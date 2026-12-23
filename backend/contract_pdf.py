"""The PDFs: the contract, the terms, the withdrawal notice with its form,
and (backend/declarations.py) the receipt of a declaration.

render() turns blocks into a file; the same blocks make the mails
(mailer.as_text, as_html), so a PDF and its mail can't say different
things:

    ("h1", text)  ("h2", text)  ("p", text)  ("li", text)
    ("row", label, text)        a line of the contract's data
    ("link", text, address)     the address is printed too
    ("break",)                  what follows starts on a new page

The same blocks give the same bytes (no dates or ids of the program's in
the file): a document is kept once however many mails carry it
(contracts.document_put), and its hash says whether a download is whole.

reportlab (BSD) is only loaded when a PDF is made. The fonts are the
image's (backend/Dockerfile: Liberation, DejaVu), embedded; a name or a
reason can hold any script, so what the first font can't draw is taken
from the next.

render and withdrawal are done; contract and terms are ORDERS'.
"""
from __future__ import annotations

import io
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable
from xml.sax.saxutils import escape

from backend import contract_texts
from backend.operator_data import operator

Block = tuple[str, ...]

_DIRS = ("/usr/share/fonts/truetype/liberation2",
         "/usr/share/fonts/truetype/liberation",
         "/usr/share/fonts/truetype/dejavu")
_CJK = Path(__file__).resolve().parents[1] / "assets/caption-fonts/cjk"
# Name, regular and bold file, in the order they are asked. The last two
# are only opened for a text that needs them (6 to 10 MB each).
_FAMILIES = (
    ("LiberationSans", "LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf"),
    ("DejaVuSans", "DejaVuSans.ttf", "DejaVuSans-Bold.ttf"),
    ("Vera", "Vera.ttf", "VeraBd.ttf"),           # comes with reportlab
    ("NotoSansSC", "NotoSansSC-ExtraBold.ttf", "NotoSansSC-ExtraBold.ttf"),
    ("NotoSansKR", "NotoSansKR-ExtraBold.ttf", "NotoSansKR-ExtraBold.ttf"),
)
# reportlab keeps its fonts and a document's subsets in shared tables.
_LOCK = threading.Lock()


# ── fonts ────────────────────────────────────────────────────────────


@lru_cache(maxsize=None)
def _family(name: str) -> Any:
    """The family's characters (a dict to look them up in), its two faces
    registered with reportlab; {} when its files aren't there."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    import reportlab
    files = next(f[1:] for f in _FAMILIES if f[0] == name)
    folders = [*map(Path, _DIRS), _CJK,
               Path(reportlab.__file__).parent / "fonts"]
    paths = [next((d / f for d in folders if (d / f).is_file()), None)
             for f in files]
    if None in paths:
        return {}
    regular = TTFont(name, str(paths[0]))
    pdfmetrics.registerFont(regular)
    pdfmetrics.registerFont(TTFont(f"{name}-Bold", str(paths[1])))
    return regular.face.charToGlyph


def _font_for(ch: str) -> str | None:
    return next((name for name, *_ in _FAMILIES if ord(ch) in _family(name)),
                None)


def _markup(text: str, bold: bool = False) -> str:
    """Text as a reportlab paragraph takes it: escaped, every character in
    a font that has it. One that none has is written as its number, so
    that nothing somebody typed is silently missing."""
    end = "-Bold" if bold else ""
    out: list[str] = []
    font = ""
    for ch in text:
        if ch == "\n":
            piece, want = "<br/>", font
        elif not ch.isprintable():
            continue
        else:
            name = _font_for(ch)
            piece = escape(ch) if name else f"[U+{ord(ch):04X}]"
            want = name or font or _FAMILIES[0][0]
        if want != font:
            out.append(("</font>" if font else "")
                       + f'<font name="{want}{end}">')
            font = want
        out.append(piece)
    return "".join(out) + ("</font>" if font else "")


# ── blocks to a file ─────────────────────────────────────────────────


def render(title: str, blocks: Iterable[Block], lang: str = "de") -> bytes:
    """A4 pages with a footer (the title, "Seite 1 von 3"). `lang`: only a
    receipt can be in English."""
    with _LOCK:
        return _render(title, list(blocks), lang)


def _render(title: str, blocks: list[Block], lang: str) -> bytes:
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    from reportlab.platypus import (PageBreak, Paragraph, SimpleDocTemplate,
                                    Table, TableStyle)
    base = next(name for name, *_ in _FAMILIES if _family(name))
    ink, quiet = HexColor("#1a1a1a"), HexColor("#666666")

    def style(name: str, size: float, before: float, after: float,
              bold: bool = False, **more: Any) -> ParagraphStyle:
        return ParagraphStyle(
            name, fontName=base + ("-Bold" if bold else ""), fontSize=size,
            leading=size * 1.42, spaceBefore=before, spaceAfter=after,
            textColor=ink, **more)

    styles = {
        "h1": style("h1", 17, 0, 10, True, keepWithNext=1),
        "h2": style("h2", 12, 12, 4, True, keepWithNext=1),
        "p": style("p", 10, 0, 7),
        "li": style("li", 10, 0, 4, leftIndent=12, bulletIndent=2),
        "row": style("row", 10, 0, 0),
    }
    margin, foot = 22 * mm, 13 * mm
    width = A4[0] - 2 * margin
    story: list[Any] = []
    rows: list[list[Any]] = []

    def flush() -> None:
        if rows:
            story.append(Table(
                list(rows), colWidths=[38 * mm, width - 38 * mm],
                style=TableStyle([
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 1.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]),
                splitInRow=1, spaceAfter=7))
            rows.clear()

    for kind, *parts in blocks:
        if kind == "row":
            rows.append([Paragraph(_markup(parts[0], True), styles["row"]),
                         Paragraph(_markup(parts[1]), styles["row"])])
            continue
        flush()
        if kind == "break":
            story.append(PageBreak())
        elif kind == "li":
            story.append(Paragraph(_markup(parts[0]), styles["li"],
                                   bulletText="•"))
        elif kind == "link":
            address = escape(parts[1], {'"': "&quot;"})
            story.append(Paragraph(
                f'{_markup(parts[0] + ": ")}<a href="{address}">'
                f"{_markup(parts[1])}</a>", styles["p"]))
        else:
            story.append(Paragraph(_markup(parts[0], kind in ("h1", "h2")),
                                   styles[kind]))
    flush()

    class Numbered(canvas.Canvas):
        """Knows how many pages there are before it writes the first."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self._done: list[dict[str, Any]] = []

        def showPage(self) -> None:
            self._done.append(dict(self.__dict__))
            self._startPage()

        def save(self) -> None:
            for page in self._done:
                self.__dict__.update(page)
                self.setFont(base, 8)
                self.setFillColor(quiet)
                self.drawString(margin, foot, title)
                self.drawRightString(
                    A4[0] - margin, foot,
                    f"{page_word} {self._pageNumber} {of} {len(self._done)}")
                super().showPage()
            super().save()

    page_word, of = ("Page", "of") if lang == "en" else ("Seite", "von")
    out = io.BytesIO()
    pad = 6     # what reportlab's frame keeps free inside its margins
    SimpleDocTemplate(
        out, pagesize=A4, leftMargin=margin - pad, rightMargin=margin - pad,
        topMargin=20 * mm - pad, bottomMargin=22 * mm - pad, title=title,
        author=operator().name, creator="CleoCuts", lang=lang,
        invariant=1).build(story, canvasmaker=Numbered)
    return out.getvalue()


# ── the documents ────────────────────────────────────────────────────


@lru_cache(maxsize=8)
def _same_for_all(title: str, blocks: tuple[Block, ...], who: str) -> bytes:
    """A document without anything personal, made once: anybody can ask for
    these again and again, and every contract mail carries them. `who` is
    in the file, so it is part of the key."""
    return render(title, blocks)


def withdrawal() -> tuple[str, bytes]:
    """The withdrawal notice with the model form on a page of its own, so
    that it can be printed and sent: (file name, content). Nothing but the
    official texts and the one sentence that may stand before them. Goes
    with every contract mail; also at GET
    /billing/documents/withdrawal.pdf."""
    return "Widerrufsbelehrung.pdf", _same_for_all("Widerrufsbelehrung", (
        ("p", contract_texts.NOTICE_INTRO),
        *contract_texts.withdrawal_notice(), ("break",),
        *contract_texts.model_form()), operator().name)


def terms() -> tuple[str, bytes]:
    """The terms (backend/terms_text.py): (file name, content). Goes with
    every contract mail; also at GET /billing/documents/terms.pdf.

    TODO (ORDERS): all sections, their date, the notice in section 10."""
    from backend import terms_text
    return "AGB.pdf", _same_for_all("AGB", (
        ("h1", "AGB"), *(tuple(block) for section in terms_text.sections()
                         for block in section["blocks"])), operator().name)


def contract(order: dict[str, Any], contract: dict[str, Any]
             ) -> tuple[str, bytes]:
    """An order's whole contract in one file: (file name, content). It
    stands in for the contract mail, so it holds all that the mail does,
    what is attached to it included: the data of the contract, both
    parties, every sentence that was ticked and when, the notice, the
    form, the terms. From the texts the order stored, not from today's.

    TODO (ORDERS, texts-order.md 6.2)."""
    return "CleoCuts-Vertrag.pdf", render("CleoCuts-Vertrag", [
        ("h1", "CleoCuts-Vertrag"),
        ("row", "Bestellt am",
         contract_texts.german_moment(order["ordered_at"]))])
