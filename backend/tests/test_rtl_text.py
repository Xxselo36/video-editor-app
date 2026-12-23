"""Arabic and Hebrew for a program that draws from left to right
(backend/rtl_text.py). The expected orders are a browser's own."""
from __future__ import annotations

import pytest

from backend import rtl_text


def drawn(text: str, room: int = 10_000, has=lambda ch: True) -> list[str]:
    return rtl_text.lines(text, lambda line: len(line) <= room, has)


@pytest.mark.parametrize("typed, seen", [
    ("רחל כהן", "ןהכ לחר"),
    # Numbers and Latin words stay as they are, brackets turn round.
    ("רחל (Lena) 12", "12 (Lena) לחר"),
    ("Lena (רחל) Müller", "Lena (לחר) Müller"),
    ("רחל 3/5, 10:30!", "!10:30 ,3/5 לחר"),
    ("מחיר 29,99 € לחודש", "שדוחל € 29,99 ריחמ"),
    ("5 % רחל", "לחר % 5"),
    ("a [ר (b) ל] c", "a [ר (b) ל] c"), ("a [ר ל] c", "a [ל ר] c"),
    ("ר{b c} ל", "ל {b c}ר"),
    ("«רחל»", "«לחר»"),
    ("abc", "abc"), ("", ""),
])
def test_the_order(typed, seen):
    assert drawn(typed) == [seen]


@pytest.mark.parametrize("typed, seen", [
    # محمد علي: every letter in the form its place gives it.
    ("محمد علي", "\ufef2\ufee0\ufecb \ufeaa\ufee4\ufea4\ufee3"),
    # Lam with an alef is one sign; after it nothing joins.
    ("سلام", "\ufee1\ufefc\ufeb3"), ("لأن", "\ufee5\ufef7"),
    # Persian and Urdu letters; a "zero width non-joiner" parts two.
    ("پهلوان", "\ufee5\ufe8d\ufeee\ufee0\ufeec\ufb58"),
    ("علی\u200cرضا", "\ufe8e\ufebf\ufead\ufbfd\ufee0\ufecb"),
    # A mark over a letter doesn't part it from the next one.
    ("مُحمد", "\ufeaa\ufee4\ufea4\u064f\ufee3"),
    # Arabic numbers are read from the left, too.
    ("محمد ٢٠٢٦", "٢٠٢٦ \ufeaa\ufee4\ufea4\ufee3"),
])
def test_arabic_letters_join(typed, seen):
    assert drawn(typed) == [seen]


def test_a_letter_keeps_its_own_shape_when_the_font_has_no_other():
    assert drawn("محمد", has=lambda ch: ch < "\ufb50") == ["دمحم"]
    assert drawn("سلام", has=lambda ch: ch < "\ufb50") == ["مالس"]


def test_what_is_read_first_stands_in_the_first_line():
    assert drawn("אחת שתיים שלוש ארבע", 9) == ["םייתש תחא", "עברא שולש"]
    # Each line is turned by itself, a Latin word in it is not.
    assert drawn("אחת two three ארבע", 9) == ["two תחא", "three", "עברא"]
    # Longer than a line: cut, and still in order.
    assert drawn("אבגדהוז", 3) == ["גבא", "והד", "ז"]


def test_control_characters_are_taken_out():
    assert drawn("a\u202eb\u200fרח\u2067\x00") == ["abחר"]


def test_whether_there_is_anything_to_do():
    assert rtl_text.found("Lena כ") and rtl_text.found("ع")
    assert not rtl_text.found("Zoë Łukasiewicz 李小龙 😀 1,5 %")
