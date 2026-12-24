"""The PDFs: the contract, the terms, the withdrawal notice with its form,
and (backend/declarations.py) the receipt of a declaration.

render() turns blocks into a file; the same blocks make the mails
(mailer.as_text, as_html), so a PDF and its mail can't say different
things:

    ("h1", text)  ("h2", text)  ("p", text)  ("li", text)
    ("h3", text)                a heading within a section (the terms only)
    ("row", label, text)        a line of the contract's data
    ("link", text, address)     the address is printed too
    ("break",)                  what follows starts on a new page

The same blocks give the same bytes (no dates or ids of the program's in
the file): a document is kept once however many mails carry it
(contracts.document_put), and its hash says whether a download is whole.

reportlab (BSD) is only loaded when a PDF is made. The fonts are the
image's (backend/Dockerfile: Liberation, DejaVu), embedded; a name or a
reason can hold any script, so what the first font can't draw is taken
from the next. Arabic and Hebrew are laid out before they are drawn
(backend/rtl_text.py): reportlab draws one letter after the other.

A contract's PDF is made from what its order stored, not from today's
texts: the page as it was shown, and with it (keep_legal) the notice, the
form and the terms of that day.
"""
from __future__ import annotations

import base64
import io
import json
import threading
import unicodedata
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterable
from xml.sax.saxutils import escape

from backend import (accounts, contract_math, contract_texts, contracts,
                     mailer, rtl_text, terms_text)
from backend.operator_data import operator

Block = tuple[str, ...]

_DIRS = ("/usr/share/fonts/truetype/liberation2",
         "/usr/share/fonts/truetype/liberation",
         "/usr/share/fonts/truetype/dejavu")
_CJK = Path(__file__).resolve().parents[1] / "assets/caption-fonts/cjk"
# Name, regular and bold file, in the order they are asked. The last two
# are only opened for a text that needs them (6 to 10 MB each).
_FAMILIES = (
    ("LiberationSans", "LiberationSans-Regular.ttf",
     "LiberationSans-Bold.ttf"),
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


def _readable(text: str) -> str:
    """`text` without what no font has: a letter is written as its number,
    so that nothing somebody typed is silently missing; an emoji is left
    out, unless there is nothing else to read."""
    lost = {ch for ch in text if ch.isprintable() and not _font_for(ch)}
    signs = {ch for ch in lost
             if unicodedata.category(ch) in ("So", "Sk", "Me")}
    if not any(unicodedata.category(ch)[0] in "LNPS" and ch not in signs
               for ch in text):
        signs = set()
    return "".join(ch if ch not in lost else "" if ch in signs
                   else f"[U+{ord(ch):04X}]" for ch in text)


def _laid_out(text: str, room: float, size: float, bold: bool) -> str:
    """Text with Arabic or Hebrew in it as lines no longer than `room`, in
    the order reportlab draws them; any other text as it is."""
    if not rtl_text.found(text):
        return text
    from reportlab.pdfbase.pdfmetrics import stringWidth
    end = "-Bold" if bold else ""

    def fits(line: str) -> bool:
        return sum(stringWidth(ch, f"{_font_for(ch)}{end}", size)
                   for ch in line) < room
    return "\n".join(line for part in text.split("\n") for line in
                     rtl_text.lines(part, fits, lambda ch: bool(_font_for(ch))))


def _markup(text: str, bold: bool = False) -> str:
    """Text as a reportlab paragraph takes it: escaped, every character in
    a font that has it."""
    end = "-Bold" if bold else ""
    out: list[str] = []
    font = ""
    for ch in _readable(text):
        if ch == "\n":
            piece, want = "<br/>", font
        elif not ch.isprintable():
            continue
        else:
            piece, want = escape(ch), _font_for(ch)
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
    from reportlab.lib.enums import TA_RIGHT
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
        "h1": style("h1", 17, 16, 10, True, keepWithNext=1),
        "h2": style("h2", 12, 12, 4, True, keepWithNext=1),
        "h3": style("h3", 10, 6, 3, True, keepWithNext=1),
        "p": style("p", 10, 0, 7),
        "li": style("li", 10, 0, 4, leftIndent=12, bulletIndent=2),
        "row": style("row", 10, 0, 0),
    }
    margin, foot = 22 * mm, 13 * mm
    width = A4[0] - 2 * margin
    label, gap = 38 * mm, 6
    story: list[Any] = []
    rows: list[list[Any]] = []

    def para(text: str, kind: str, bold: bool = False, less: float = 0,
             **more: Any) -> Any:
        """A paragraph; `less`: what its line is shorter than the page's.
        One that is read from the right begins there, once it is more than
        a line."""
        look = styles[kind]
        laid = _laid_out(_readable(text), width - look.leftIndent - less,
                         look.fontSize, bold)
        if laid.count("\n") > text.count("\n") and rtl_text.base_level(text):
            look = ParagraphStyle(f"{kind}-right", look, alignment=TA_RIGHT)
        return Paragraph(_markup(laid, bold), look, **more)

    def flush() -> None:
        if rows:
            story.append(Table(
                list(rows), colWidths=[label, width - label],
                style=TableStyle([
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), gap),
                    ("TOPPADDING", (0, 0), (-1, -1), 1.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]),
                splitInRow=1, spaceAfter=7))
            rows.clear()

    for kind, *parts in blocks:
        if kind == "row":
            rows.append([para(parts[0], "row", True, width - label + gap),
                         para(parts[1], "row", less=label + gap)])
            continue
        flush()
        if kind == "break":
            story.append(PageBreak())
        elif kind == "li":
            story.append(para(parts[0], "li", bulletText="•"))
        elif kind == "link":
            address = escape(parts[1], {'"': "&quot;"})
            story.append(Paragraph(
                f'{_markup(parts[0] + ": ")}<a href="{address}">'
                f"{_markup(parts[1])}</a>", styles["p"]))
        else:
            story.append(para(parts[0], kind, kind in ("h1", "h2", "h3")))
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


def withdrawal(legal: dict[str, Any] | None = None) -> tuple[str, bytes]:
    """The withdrawal notice with the model form on a page of its own, so
    that it can be printed and sent: (file name, content). Nothing but the
    official texts and the one sentence that may stand before them. Goes
    with every contract mail, then as the order kept them (`legal`:
    legal_texts); today's at GET /billing/documents/withdrawal.pdf."""
    legal = legal or _today_legal()
    return "Widerrufsbelehrung.pdf", _same_for_all("Widerrufsbelehrung", (
        ("p", contract_texts.NOTICE_INTRO), *legal["notice"], ("break",),
        *legal["form"]), operator().name)


def terms(legal: dict[str, Any] | None = None) -> tuple[str, bytes]:
    """The terms (backend/terms_text.py): (file name, content). Goes with
    every contract mail, then as the order kept them (`legal`); today's at
    GET /billing/documents/terms.pdf."""
    return "AGB.pdf", _same_for_all(
        "AGB", tuple((legal or _today_legal())["terms"]), operator().name)


# ── what an order keeps of the law's texts and ours ──────────────────


def keep_legal(conn: Any = None) -> str:
    """Keep today's notice, form and terms as one file and give its hash:
    an order's texts name it ("legal"), so its contract can be printed
    years later as it was agreed. The same texts are kept once, however
    many orders there are."""
    today = _today_legal()
    body = json.dumps({"terms_version": today.pop("version"), **today},
                      ensure_ascii=False, sort_keys=True)
    return contracts.document_put(body.encode(), "Vertragstexte.json",
                                  "application/json", conn=conn)


def _today_legal() -> dict[str, Any]:
    return {"version": terms_text.VERSION,
            "notice": contract_texts.withdrawal_notice(),
            "form": contract_texts.model_form(),
            "after": contract_texts.after_the_form(),
            "terms": terms_text.blocks()}


def legal_texts(order: dict[str, Any]) -> dict[str, Any]:
    """{notice, form, after, terms} as blocks, and `version`, the day of the
    terms: as they were when the order was placed, today's if it kept
    none."""
    digest = (order.get("texts") or {}).get("legal")
    kept = contracts.document_get(digest) if digest else None
    if kept is None:
        return _today_legal()
    raw = json.loads(base64.b64decode(kept["content_b64"]))
    return {"version": raw["terms_version"],
            **{name: [tuple(b) for b in raw[name]]
               for name in ("notice", "form", "after", "terms")}}


# ── a contract ───────────────────────────────────────────────────────


def _fact(order: dict[str, Any], key: str) -> str:
    """A line of the order page as this order stored it."""
    return next((contract_texts.plain(f["parts"])
                 for f in order["texts"]["facts"] if f["key"] == key), "")


def _month_of_change(order: dict[str, Any]) -> tuple[float, float]:
    """The first month of the plan that was changed to."""
    start = order["effective_at"] or order["ordered_at"]
    return start, accounts.add_months(start, 1)


def _today(order: dict[str, Any]) -> str:
    """"46,77 € (69,99 € minus 23,22 € für 24 nicht genutzte Tage Pro)."
    and, when it is so, the sentence about minutes used beforehand."""
    paid = order["due"] if order["paid_amount"] is None else order[
        "paid_amount"]
    quote = SimpleNamespace(price=order["amount"], credit=order["credit"],
                            days_left=order["credit_days"])
    line = f"{contract_texts.eur(paid)}"
    if order["credit"] and order["from_plan"]:
        line += f" ({contract_texts.credit_line(order['from_plan'], quote)})"
    carry = contract_texts.carry_line(order["plan"],
                                      order["carry_minutes"] or 0)
    return " ".join(filter(None, (line + ".", carry)))


def change_right(order: dict[str, Any]) -> str:
    """What stands before the notice of a change of plan: it can be
    withdrawn by itself (texts-order.md 7.2)."""
    old = contract_texts.PLAN_NAMES.get(order["from_plan"], "")
    lead = "Für diesen Wechsel hast du ein eigenes Widerrufsrecht. "
    if order["kind"] == "downgrade":
        return lead + f"Widerrufst du ihn, bleibt dein Tarif {old}."
    days = order["credit_days"] or 0
    first = ("" if days < 1 else ", zuerst für den Tag, den wir dir "
             "angerechnet haben" if days == 1 else
             f", zuerst für die {days} Tage, die wir dir angerechnet haben")
    text = f"{lead}Widerrufst du ihn, gilt wieder dein Tarif {old}{first}. "
    if "start_now" not in (order["ticks"] or {}):
        return (text + "Was du für den Wechsel gezahlt hast, bekommst du "
                "zurück.")
    start, end = _month_of_change(order)
    paid = order["due"] if order["paid_amount"] is None else order[
        "paid_amount"]
    example = contract_math.withdrawal(
        paid=paid, price=order["amount"], active_at=start,
        received_at=start + 7 * contract_math.DAY_S, period_start=start,
        period_end=end, may_keep=True)
    return (f"{text}Was du für den Wechsel gezahlt hast, bekommst du zurück, "
            "abzüglich des Anteils für die Tage in "
            f"{contract_texts.PLAN_NAMES[order['plan']]}. Beispiel nach 7 "
            f"Tagen: Wir behalten {contract_texts.eur(example.kept)} und "
            f"erstatten {contract_texts.eur(example.back)}.")


def contract_blocks(order: dict[str, Any], contract: dict[str, Any]
                    ) -> list[Block]:
    """"Dein Vertrag", "Dein Vertragspartner" and what was ticked
    (texts-order.md 6.2 and 7.2), for a new contract and for a change of
    plan. Every sentence as the order stored it. `contract`: its row
    (period_end: the next payment). Ends with the heading "Widerruf":
    the notice and the form come next (terms_text.withdrawal_blocks)."""
    T, texts, kind = contract_texts, order["texts"], order["kind"]
    minutes, included, limits, storage = texts["box"]["lines"][:4]
    at = T.german_moment(order["ordered_at"])
    me = operator()
    if kind == "new":
        # One without its month yet (its invoice is still to be read): a
        # month from the payment on.
        next_payment = contract.get("period_end") or accounts.add_months(
            order["paid_at"] or order["ordered_at"], 1)
    else:
        start, end = _month_of_change(order)
        next_payment = start if kind == "downgrade" else end
    rows: list[Block] = [
        ("row", "Bestellt am", f"{at}. Seitdem besteht der Vertrag."),
        ("row", "Tarif", texts["box"]["title"].replace("Wechsel zu ", "")),
        ("row", "Preis", T.price_line(order["amount"]))]
    if kind == "upgrade":
        rows.append(("row", "Heute bezahlt", _today(order)))
    if kind == "downgrade":
        begin = (f"Am {T.german_day(next_payment)}. Bis dahin bleibt alles, "
                 "wie es ist.")
    else:
        begin = "Ab sofort."
    short = limits.removeprefix("Pro Video ")
    rows += [
        ("row", "Minuten", minutes), ("row", "Dabei", included),
        ("row", "Pro Video", short[:1].upper() + short[1:]),
        ("row", "Speichern", storage),
        ("row", "Laufzeit", "1 Monat, danach unbefristet, bis du kündigst."),
        ("row", "Kündigen", "Jederzeit zum Ende des bezahlten Monats, online "
         f"unter {T.cancel_address()} oder per E-Mail an {me.email}."),
        ("row", "Bezahlen", "Jeden Monat im Voraus mit dem Zahlungsmittel, "
         "das du bei Stripe angegeben hast. Nächste Abbuchung am "
         f"{T.german_day(next_payment)}. Auf deinem Kontoauszug beginnt sie "
         f"mit „{T.STATEMENT}“."),
        ("row", "Start", begin),
        ("row", "Technik", _fact(order, "tech")),
        ("row", "Updates", _fact(order, "updates")),
        ("row", "Mängel", _fact(order, "defects"))]
    ticks = order["ticks"] or {}
    titles = {t["key"]: t["title"] for t in texts["ticks"]}
    out: list[Block] = [
        ("h2", "Dein Vertrag"), *rows,
        ("h2", "Dein Vertragspartner"), ("p", _fact(order, "provider")),
        ("p", f"Verkauf und Zahlung laufen über {_fact(order, 'seller')} Sie "
              "kommt in einer eigenen E-Mail.")]
    if ticks:
        out.append(("h2", "Das hast du bei der Bestellung angekreuzt, am "
                          f"{at}"))
        out += [("p", f"{titles.get(key, key)}: „{text}“")
                for key, text in ticks.items()]
    out.append(("h2", "Widerruf"))
    if kind != "new":
        out.append(("p", change_right(order)))
    return out


def contract(order: dict[str, Any], contract: dict[str, Any]
             ) -> tuple[str, bytes]:
    """An order's whole contract in one file: (file name, content). It
    stands in for the contract mail, so it holds all that the mail does,
    what is attached to it included: the data of the contract, both
    parties, every sentence that was ticked and when, the notice, the
    form, the terms. From the texts the order stored, not from today's."""
    legal = legal_texts(order)
    name = mailer.quoted(contract.get("buyer_name") or "")
    title = ("CleoCuts-Vertrag" if order["kind"] == "new"
             else "CleoCuts-Tarifwechsel")
    return f"{title}.pdf", render(title, [
        ("h1", f"{title}: {contract_texts.PLAN_NAMES[order['plan']]}, "
               f"{contract_texts.eur(order['amount'])} im Monat"),
        ("p", "Diese Datei ist deine Vertragsbestätigung. Heb sie bitte "
              "auf."),
        *([("row", "Kunde", name)] if name else []),
        ("row", "E-Mail", order["email"]),
        *contract_blocks(order, contract),
        *terms_text.withdrawal_blocks(legal["notice"], legal["form"],
                                      legal["after"]),
        *legal["terms"]])
