"""Closed beta, data foundation (phase 2, WP0a): the e-mail matching key
(backend/identity.py normalize_email), the beta list's data functions
(backend/accounts.py beta_*: add, re-add, remove, forget, sign-in
touch with the grant's activation), the identity cache on the users row
(set_identity, touch_last_seen, list_users) and the shared fixtures the
access tests build on (conftest.py). Runs on the suite's database
(SQLite, or Postgres with CLEO_TEST_DB=postgres). Placeholder addresses
only.
"""
from __future__ import annotations

import sys
import threading
import time
import types

import pytest

import conftest
from backend import accounts, identity
from backend.identity import normalize_email

T0 = 1_790_000_000.0          # 2026-09-21 14:13:20 UTC
DAY = 86400.0


# ── normalize_email ──────────────────────────────────────────────────

@pytest.mark.parametrize("raw, key", [
    ("person@example.com", "person@example.com"),
    ("Person@Example.COM", "person@example.com"),
    ("  person@example.com \n", "person@example.com"),
    ("\tPERSON@EXAMPLE.COM\u00a0", "person@example.com"),
    # full-width letters and "@" (NFKC)
    ("ＰＥＲＳＯＮ＠ＥＸＡＭＰＬＥ．ＣＯＭ", "person@example.com"),
    ("person@example.com.", "person@example.com"),       # trailing dot
    ("o'brien-x_y@sub.example.org", "o'brien-x_y@sub.example.org"),
    # other domains keep "+" and dots
    ("First.Last+News@Example.com", "first.last+news@example.com"),
    # internationalized domains: punycode, whatever form was typed
    ("ali@bücher.example", "ali@xn--bcher-kva.example"),
    ("ali@BÜCHER.EXAMPLE", "ali@xn--bcher-kva.example"),
    ("ali@xn--bcher-kva.example", "ali@xn--bcher-kva.example"),
    ("ali@XN--BCHER-KVA.EXAMPLE", "ali@xn--bcher-kva.example"),
    ("ali@bücher。example", "ali@xn--bcher-kva.example"),  # ideographic stop
    ("ali@例え.テスト", "ali@xn--r8jz45g.xn--zckzah"),  # IANA's IDN test TLD
    # IDNA 2008 (UTS #46, non-transitional), as registries and mail
    # servers read a domain: "ß" and the final "ς" are letters of their
    # own — straße.example is xn--strae-oqa.example, another domain than
    # strasse.example — and a domain's punycode and Unicode spellings
    # are one key.
    ("owner@straße.example", "owner@xn--strae-oqa.example"),
    ("Owner@STRAẞE.EXAMPLE", "owner@xn--strae-oqa.example"),  # capital ẞ
    ("owner@XN--STRAE-OQA.Example", "owner@xn--strae-oqa.example"),
    ("owner@strasse.example", "owner@strasse.example"),
    ("ali@λογος.example", "ali@xn--oxapmbp.example"),     # final sigma
    ("ali@λογοσ.example", "ali@xn--oxapmbu.example"),
    ("ali@ΛΟΓΟΣ.example", "ali@xn--oxapmbu.example"),     # capital Σ is σ
    ("Jöran@Example.com", "jöran@example.com"),       # Unicode local part
    # Gmail: dots and "+suffix" don't matter, googlemail.com is gmail.com.
    # (Local parts with "_": Gmail never gives those out — no real
    # mailbox.)
    ("Cleo_Test@Gmail.com", "cleo_test@gmail.com"),
    ("c.l.e.o_t.e.s.t@gmail.com", "cleo_test@gmail.com"),
    ("cleo_test+beta+x@gmail.com", "cleo_test@gmail.com"),
    ("Cleo_.Test+news@GoogleMail.com", "cleo_test@gmail.com"),
    ("cleo_test@googlemail.com.", "cleo_test@gmail.com"),
    # ... but only for those two domains
    ("cleo.test+x@gmail.com.example", "cleo.test+x@gmail.com.example"),
    ("cleo.t_est+x@mail.gmail.com", "cleo.t_est+x@mail.gmail.com"),
])
def test_normalize_email(raw, key):
    assert normalize_email(raw) == key
    assert normalize_email(key) == key          # a key is its own key


@pytest.mark.parametrize("raw", [
    None, 42, b"person@example.com", ["person@example.com"],
    "", "   ", "person", "person@", "@example.com", "@",
    "a@b@example.com",                            # two "@"
    "person example@example.com",                 # whitespace inside
    "person@exa mple.com", "per\tson@example.com",
    "per\u200bson@example.com",                   # zero-width space
    "person@exa\u200dmple.com",                   # zero-width joiner
    "person@example.com\x00", "pers\x07on@example.com",
    "person@example", "person@localhost",         # one label
    "person@example..com", "person@.example.com", "person@example.com..",
    "person@-example.com", "person@example-.com", "person@ex_ample.com",
    "person@example,com", "person@exam!ple.com",
    "Person <person@example.com>", "<person@example.com>",
    "person@1.2.3.4", "person@[1.2.3.4]",
    "person@" + "a" * 64 + ".com",                # label > 63
    "+news@gmail.com", "...@gmail.com", ".+x@googlemail.com",
    # not a domain under IDNA 2008: a symbol, an A-label that decodes to
    # nothing valid, an empty or a malformed one
    "person@☃.example", "person@xn--n3h.example",
    "person@xn--abc.example", "person@xn--.example", "person@xn--a-.example",
])
def test_normalize_email_refuses_what_is_not_an_address(raw):
    assert normalize_email(raw) is None


# What comes along when an address is copied: out of a contacts app, a
# mail program, a chat, a web page.
COPIED = {
    "Windows contacts": "\u202aAnna.Muster@example.com\u202c",
    "isolates": "\u2068Anna.Muster@example.com\u2069",
    "zero-width space": "Anna.Muster@example.com\u200b",
    "left-to-right mark": "Anna.Muster@example.com\u200e",
    "byte order mark": "\ufeffAnna.Muster@example.com",
    "word joiner and spaces": " \u2060 Anna.Muster@example.com\u200b\u00a0 ",
}


@pytest.mark.parametrize("typed", COPIED.values(), ids=COPIED)
def test_invisible_signs_around_an_address_are_nobodys(typed):
    """The address looks right, so it has to be right."""
    assert identity.as_typed(typed) == "Anna.Muster@example.com"
    assert normalize_email(typed) == "anna.muster@example.com"
    # In the middle they are a mistake nobody can guess (and joiners belong
    # to some scripts): not for the key that says who somebody is.
    assert normalize_email(typed.replace("Muster", "Mus\u200bter")) is None


@pytest.mark.parametrize("sign", ["'", "\u2019", "\u2018", "\u02bc", "\u00b4",
                                  "\uff07"])
def test_an_apostrophe_is_an_apostrophe(sign):
    """Phones, word processors and German keyboards make another one of
    it; no mailbox has that."""
    assert normalize_email(f"Sean.O{sign}Brien@example.com") == \
        "sean.o'brien@example.com"
    assert identity.as_typed(f"O{sign}Brien@example.com") == \
        "O'Brien@example.com"


def test_ss_and_sharp_s_domains_are_two_keys():
    """strasse.example and straße.example are two registrable domains
    (IDNA 2008): an address on one never gets the key of the other — the
    owner list and the beta list compare these keys. IDNA 2003 (Python's
    "idna" codec) folded both to strasse."""
    sharp = {normalize_email(a) for a in (
        "owner@straße.example", "owner@xn--strae-oqa.example",
        "OWNER@STRAẞE.example", "owner@Straße.Example.")}
    plain = {normalize_email(a) for a in (
        "owner@strasse.example", "owner@STRASSE.example")}
    assert sharp == {"owner@xn--strae-oqa.example"}
    assert plain == {"owner@strasse.example"}
    assert normalize_email("ali@λογος.example") != \
        normalize_email("ali@λογοσ.example")


def test_normalize_email_length_limit():
    domain = "@example.com"
    local = "a" * (254 - len(domain))
    assert normalize_email(local + domain) == local + domain        # 254
    assert normalize_email("a" + local + domain) is None            # 255
    assert normalize_email(" " * 50 + local + domain + " " * 50) == \
        local + domain                       # surrounding blanks don't count
    # IDNA makes a domain longer: typed in 254 characters, as a key more.
    labels = ["ü" * 20] * 5 + ["de"]
    typed = "a" * (254 - 1 - len(".".join(labels))) + "@" + ".".join(labels)
    assert len(typed) == 254
    assert normalize_email(typed) is None
    ascii_twin = typed.replace("ü", "u")
    assert normalize_email(ascii_twin) == ascii_twin


# ── beta list ────────────────────────────────────────────────────────

def _row(addr: str) -> dict | None:
    return accounts.beta_get(normalize_email(addr))


def test_add_then_already(capsys):
    got = accounts.beta_upsert(
        ["Person@Example.com", "not an address", "second@example.com",
         " person@example.COM "], note="from the meetup",
         added_by="user_owner", now=T0)
    assert got == {"added": [0, 2], "reactivated": [], "already": [3],
                   "invalid": [1]}
    row = _row("person@example.com")
    assert row["email_norm"] == "person@example.com"
    assert row["email"] == "Person@Example.com"            # as typed
    assert row["added_at"] == pytest.approx(T0)
    assert row["updated_at"] == pytest.approx(T0)
    assert row["activated_at"] is None and row["removed_at"] is None
    assert row["note"] == "from the meetup" and row["added_by"] == "user_owner"
    assert row["user_id"] is None and row["first_seen_at"] is None
    assert len(row["grant_id"]) == 32 and int(row["grant_id"], 16) >= 0
    assert row["grant_id"] != _row("second@example.com")["grant_id"]
    assert accounts.beta_status(row, T0 + DAY) == "pending"
    # An address already on the list (also not signed in yet) stays as it is.
    again = accounts.beta_upsert(["PERSON@example.com"], note="other",
                                 added_by="svc:admin", now=T0 + DAY)
    assert again == {"added": [], "reactivated": [], "already": [0],
                     "invalid": []}
    assert _row("person@example.com") == row
    assert [r["email_norm"] for r in accounts.beta_list()] == [
        "person@example.com", "second@example.com"]
    assert "@" not in "".join(capsys.readouterr())


def test_a_copied_address_stands_on_the_list_as_it_looks():
    """Whoever copies it from there again gets the address alone."""
    got = accounts.beta_upsert([COPIED["Windows contacts"]], now=T0)
    assert got["added"] == [0] and got["invalid"] == []
    assert _row("anna.muster@example.com")["email"] == \
        "Anna.Muster@example.com"
    assert accounts.beta_upsert([COPIED["isolates"]], now=T0)["already"] == [
        0]
    assert accounts.beta_remove([COPIED["byte order mark"]], now=T0)[
        "removed"] == [0]


def test_nothing_valid_writes_nothing():
    assert accounts.beta_upsert([], now=T0) == {
        "added": [], "reactivated": [], "already": [], "invalid": []}
    assert accounts.beta_upsert(["x", None, 5], now=T0)["invalid"] == [0, 1, 2]
    assert accounts.beta_list() == []


def test_gmail_variants_are_one_entry():
    got = accounts.beta_upsert(["Cleo_Test@gmail.com",
                                "cleo_t.est+cleo@googlemail.com"], now=T0)
    assert got["added"] == [0] and got["already"] == [1]
    assert [r["email_norm"] for r in accounts.beta_list()] == [
        "cleo_test@gmail.com"]


def test_note_and_added_by_are_capped():
    accounts.beta_upsert(["person@example.com"], note="x" * 500,
                         added_by="y" * 500, now=T0)
    row = _row("person@example.com")
    assert row["note"] == "x" * accounts.BETA_NOTE_MAX == "x" * 200
    assert len(row["added_by"]) == 200
    accounts.beta_upsert(["other@example.com"], note="   ", now=T0)
    assert _row("other@example.com")["note"] is None


def test_sign_in_activates_the_grant_once():
    """D1 (changed): the 12 months start when the person first signs in
    with the address — beta_touch from GET /me — not on the add date."""
    accounts.beta_upsert(["person@example.com"], now=T0)
    key = "person@example.com"
    row = accounts.beta_touch(key, "user_a", now=T0 + 5 * DAY)
    assert row["activated_at"] == pytest.approx(T0 + 5 * DAY)
    assert row["first_seen_at"] == pytest.approx(T0 + 5 * DAY)
    assert row["last_seen_at"] == pytest.approx(T0 + 5 * DAY)
    assert row["user_id"] == "user_a"
    assert accounts.beta_status(row, T0 + 5 * DAY) == "active"
    assert accounts.beta_until(row) == pytest.approx(
        accounts.add_months(T0 + 5 * DAY, 12))
    # Seen again within the hour: nothing written.
    later = accounts.beta_touch(key, "user_a", now=T0 + 5 * DAY + 3599)
    assert later == row
    # An hour later: last seen moves, the activation doesn't.
    later = accounts.beta_touch(key, "user_a", now=T0 + 5 * DAY + 3600)
    assert later["last_seen_at"] == pytest.approx(T0 + 5 * DAY + 3600)
    assert later["activated_at"] == pytest.approx(T0 + 5 * DAY)
    assert later["first_seen_at"] == pytest.approx(T0 + 5 * DAY)
    # Another account with the same address (a re-created Clerk user):
    # remembered at once, same grant.
    other = accounts.beta_touch(key, "user_b", now=T0 + 5 * DAY + 3700)
    assert other["user_id"] == "user_b"
    assert other["grant_id"] == row["grant_id"]
    assert other["activated_at"] == pytest.approx(T0 + 5 * DAY)
    assert accounts.beta_touch("nobody@example.com", "user_c") is None


def test_touch_without_activation_only_records_the_sighting():
    accounts.beta_upsert(["person@example.com"], now=T0)
    row = accounts.beta_touch("person@example.com", "user_a", now=T0 + 60,
                              activate=False)
    assert row["activated_at"] is None and row["user_id"] == "user_a"
    assert row["first_seen_at"] == pytest.approx(T0 + 60)
    # The activation is never held back by the hourly throttle.
    row = accounts.beta_touch("person@example.com", "user_a", now=T0 + 120)
    assert row["activated_at"] == pytest.approx(T0 + 120)


def test_grant_months_end_twelve_months_after_activation(monkeypatch):
    accounts.beta_upsert(["person@example.com"], now=T0)
    row = accounts.beta_touch("person@example.com", "user_a", now=T0)
    until = accounts.add_months(T0, 12)
    assert accounts.beta_status(row, until - 1) == "active"
    assert accounts.beta_status(row, until) == "expired"
    monkeypatch.setenv("CLEO_BETA_MONTHS", "3")
    assert accounts.beta_until(row) == pytest.approx(
        accounts.add_months(T0, 3))
    assert accounts.beta_status(row, accounts.add_months(T0, 3)) == "expired"
    # Not signed in yet: never expires on its own.
    accounts.beta_upsert(["late@example.com"], now=T0)
    pending = _row("late@example.com")
    assert accounts.beta_until(pending) is None
    assert accounts.beta_status(pending, T0 + 400 * DAY) == "pending"


@pytest.mark.parametrize("value, months, minutes", [
    (None, 12, 300.0), ("", 12, 300.0), ("6", 6, 6.0), (" 18 ", 18, 18.0),
    ("0", 1, 0.0), ("-3", 1, 0.0), ("lots", 12, 300.0), ("2.5", 12, 2.5),
])
def test_grant_size_from_the_environment(monkeypatch, value, months,
                                         minutes):
    for name in ("CLEO_BETA_MONTHS", "CLEO_BETA_MINUTES"):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    assert accounts.beta_months() == months
    assert accounts.beta_minutes() == minutes


def test_remove_then_re_add_starts_a_new_window_with_the_same_grant():
    accounts.beta_upsert(["person@example.com"], note="first", now=T0)
    first = accounts.beta_touch("person@example.com", "user_a", now=T0 + 60)
    got = accounts.beta_remove(["PERSON@example.com", "nobody@example.com",
                                "not an address"], now=T0 + DAY)
    assert got == {"removed": [0], "forgotten": [], "not_found": [1, 2]}
    removed = _row("person@example.com")
    assert removed["removed_at"] == pytest.approx(T0 + DAY)
    assert accounts.beta_status(removed, T0 + DAY) == "removed"
    # Removing twice keeps the first removal time.
    assert accounts.beta_remove(["person@example.com"], now=T0 + 2 * DAY
                                )["removed"] == [0]
    assert _row("person@example.com")["removed_at"] == pytest.approx(T0 + DAY)
    # A removed address is frozen: signing in records nothing.
    assert accounts.beta_touch("person@example.com", "user_x",
                               now=T0 + 3 * DAY) == _row("person@example.com")
    assert _row("person@example.com")["user_id"] == "user_a"
    # Added again: a new 12-month window from the next sign-in, the same
    # grant id (its usage rows point at it), the new note.
    got = accounts.beta_upsert([" Person@Example.com"], note="again",
                               added_by="svc:admin", now=T0 + 10 * DAY)
    assert got["reactivated"] == [0]
    again = _row("person@example.com")
    assert again["grant_id"] == first["grant_id"]
    assert again["added_at"] == pytest.approx(T0 + 10 * DAY)
    assert again["removed_at"] is None and again["activated_at"] is None
    assert again["note"] == "again" and again["added_by"] == "svc:admin"
    assert again["email"] == "Person@Example.com"
    assert again["first_seen_at"] == pytest.approx(T0 + 60)   # history kept
    assert accounts.beta_status(again, T0 + 10 * DAY) == "pending"
    row = accounts.beta_touch("person@example.com", "user_a",
                              now=T0 + 11 * DAY)
    assert row["activated_at"] == pytest.approx(T0 + 11 * DAY)
    # Re-adding without a note keeps the one there is.
    accounts.beta_remove(["person@example.com"], now=T0 + 12 * DAY)
    accounts.beta_upsert(["person@example.com"], now=T0 + 13 * DAY)
    assert _row("person@example.com")["note"] == "again"


def test_an_expired_grant_is_re_added():
    accounts.beta_upsert(["person@example.com"], now=T0)
    first = accounts.beta_touch("person@example.com", "user_a", now=T0)
    after = accounts.add_months(T0, 12) + 60
    got = accounts.beta_upsert(["person@example.com"], now=after)
    assert got["reactivated"] == [0]
    row = _row("person@example.com")
    assert row["grant_id"] == first["grant_id"]
    assert row["added_at"] == pytest.approx(after)
    assert row["activated_at"] is None


def test_forget_deletes_the_row_whatever_its_state():
    accounts.beta_upsert(["active@example.com", "removed@example.com"],
                         now=T0)
    accounts.beta_remove(["removed@example.com"], now=T0 + 60)
    got = accounts.beta_remove(["removed@example.com", "active@example.com",
                                "removed@example.com", "x"], forget=True,
                               now=T0 + 120)
    assert got == {"removed": [], "forgotten": [0, 1], "not_found": [2, 3]}
    assert accounts.beta_list() == []
    # A forgotten address added again is a new grant.
    accounts.beta_upsert(["active@example.com"], now=T0 + 180)
    assert accounts.beta_upsert(["active@example.com"], now=T0 + 240
                                )["already"] == [0]


def test_parallel_adds_of_one_address_add_it_once():
    """The beta lock: whoever comes second sees the row (Postgres: one
    pooled connection per thread, as two processes would)."""
    results: list[dict] = []
    barrier = threading.Barrier(8)

    def add():
        barrier.wait()
        results.append(accounts.beta_upsert(["person@example.com"]))
    threads = [threading.Thread(target=add) for _ in range(8)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert sorted(len(r["added"]) for r in results) == [0] * 7 + [1]
    assert len(accounts.beta_list()) == 1


def test_beta_functions_never_print_an_address(capsys):
    accounts.beta_upsert(["person@example.com", "bad@"], note="n", now=T0)
    accounts.beta_touch("person@example.com", "user_a", now=T0)
    accounts.beta_list()
    accounts.beta_remove(["person@example.com"], now=T0)
    accounts.beta_remove(["person@example.com"], forget=True, now=T0)
    accounts.set_identity("user_a", "person@example.com", True, now=T0)
    out, err = capsys.readouterr()
    assert "@" not in out + err


# ── identity cache on the users row ──────────────────────────────────

def test_set_identity_creates_and_overwrites():
    row = accounts.set_identity("user_a", "Person@Example.com", True, now=T0)
    assert row["email"] == "Person@Example.com"
    assert row["email_verified"] is True
    assert row["email_checked_at"] == pytest.approx(T0)
    assert row["created_at"] == pytest.approx(T0)
    # The next lookup's answer replaces it, whatever it says.
    row = accounts.set_identity("user_a", "new@example.com", False,
                                now=T0 + 60)
    assert (row["email"], row["email_verified"]) == ("new@example.com", False)
    assert row["email_checked_at"] == pytest.approx(T0 + 60)
    assert row["created_at"] == pytest.approx(T0)
    row = accounts.set_identity("user_a", None, False, now=T0 + 120)
    assert row["email"] is None and row["email_verified"] is False
    assert accounts.get_user("user_a")["email_verified"] is False
    # An existing row (made by ensure_user) keeps its creation time.
    accounts.ensure_user("user_b", "b@example.com")
    created = accounts.get_user("user_b")["created_at"]
    assert accounts.get_user("user_b")["email_verified"] is None
    row = accounts.set_identity("user_b", "b@example.com", True, now=T0)
    assert row["created_at"] == pytest.approx(created)
    assert row["email_verified"] is True


def test_last_seen_is_written_at_most_hourly():
    accounts.ensure_user("user_a")
    assert accounts.get_user("user_a")["last_seen_at"] is None
    assert accounts.touch_last_seen("user_a", now=T0) is True
    assert accounts.touch_last_seen("user_a", now=T0 + 3599) is False
    assert accounts.get_user("user_a")["last_seen_at"] == pytest.approx(T0)
    assert accounts.touch_last_seen("user_a", now=T0 + 3600) is True
    assert accounts.get_user("user_a")["last_seen_at"] == pytest.approx(
        T0 + 3600)
    # A user without a row yet gets one.
    assert accounts.touch_last_seen("user_new", now=T0) is True
    row = accounts.get_user("user_new")
    assert row["last_seen_at"] == pytest.approx(T0)
    assert row["created_at"] == pytest.approx(T0)


def test_list_users_newest_first():
    for i, uid in enumerate(("user_a", "user_b", "user_c")):
        accounts.set_identity(uid, f"{uid}@example.com", bool(i % 2),
                              now=T0 + i)
    accounts.touch_last_seen("user_a", now=T0 + 10)
    users = accounts.list_users()
    assert [u["id"] for u in users] == ["user_c", "user_b", "user_a"]
    assert [u["email_verified"] for u in users] == [False, True, False]
    assert users[2]["last_seen_at"] == pytest.approx(T0 + 10)
    assert [u["id"] for u in accounts.list_users(limit=2)] == [
        "user_c", "user_b"]
    assert [u["id"] for u in accounts.list_users(limit=2, offset=2)] == [
        "user_a"]
    assert [u["id"] for u in accounts.list_users(offset=1)] == [
        "user_b", "user_a"]


def test_usage_reads_a_missing_beta_part_as_zero():
    """Rows charged before two-bucket minutes (and every row the current
    charge writes) have no beta part: read as 0, no grant."""
    accounts.charge("j1", "user_a", 61.2, enforce=False, now=T0)
    usage = accounts.get_usage("j1")
    assert usage["beta_seconds"] == 0.0 and usage["grant_id"] is None
    assert usage["seconds_billed"] == 62.0


# ── shared fixtures (conftest.py) ────────────────────────────────────

def test_switch_fixtures(gate, guard, owner_email):
    import os
    assert os.environ.get("CLEO_OWNER_EMAILS") == owner_email == \
        "owner@example.com"
    assert gate() == "on" and os.environ["CLEO_ACCESS_GATE"] == "on"
    assert gate("shadow") == "shadow"
    assert os.environ["CLEO_ACCESS_GATE"] == "shadow"
    assert guard() == "on" and os.environ["CLEO_COST_GUARD"] == "on"
    for name in ("CLEO_ACCESS_GATE", "CLEO_COST_GUARD", "CLEO_OWNER_EMAILS",
                 "CLEO_BETA_MINUTES", "CLEO_BETA_MONTHS",
                 "CLEO_IDENTITY_TTL_S", "CLEO_ANON_CLAIM_UNTIL",
                 "CLEO_GUARD_USD_PER_MIN", "CLEO_GUARD_DAY_FACTOR",
                 "CLEO_GUARD_MONTH_FACTOR", "CLEO_GUARD_DAY_CEILING",
                 "CLEO_GUARD_MONTH_CEILING", "CLEO_BREAKER_USD_PER_DAY"):
        assert name in conftest._FEATURE_ENV, name


def test_new_switches_start_unset_in_every_test():
    """clean_state clears them (a developer's shell can't leak in):
    every test starts as production does today."""
    import os
    for name in ("CLEO_ACCESS_GATE", "CLEO_COST_GUARD", "CLEO_OWNER_EMAILS",
                 "CLEO_BETA_MINUTES", "CLEO_BREAKER_USD_PER_DAY"):
        assert name not in os.environ


def test_fake_clerk_stands_in_for_the_lookup(fake_clerk):
    import os
    assert os.environ["CLERK_SECRET_KEY"]
    fake_clerk.set("user_a", "person@example.com")
    fake_clerk.set("user_b", "other@example.com", verified=False)
    assert identity.lookup("user_a") == ("person@example.com", True)
    assert identity.lookup("user_b") == ("other@example.com", False)
    assert identity.lookup("user_c") == (None, False)
    fake_clerk.down = True
    assert identity.lookup("user_a") is None
    assert fake_clerk.calls == ["user_a", "user_b", "user_c", "user_a"]


def test_beta_add_fixture(beta_add):
    row = beta_add("Person@Example.com", now=T0)
    assert row["email_norm"] == "person@example.com"
    assert row["activated_at"] is None
    row = beta_add("second@example.com", now=T0, activated_at=T0 + 60,
                   user_id="user_b")
    assert row["activated_at"] == pytest.approx(T0 + 60)
    assert row["user_id"] == "user_b"
    assert accounts.beta_status(row, T0 + 120) == "active"


def test_reset_hooks_of_the_phase2_modules(monkeypatch):
    """clean_state resets the in-process caches of identity / access /
    guard / admin_api — each module that is loaded and has a
    _reset_for_tests; a module not loaded (yet) is skipped."""
    called: list[str] = []
    for name in ("access", "guard"):
        mod = types.ModuleType(f"backend.{name}")
        mod._reset_for_tests = (lambda n=name: called.append(n))
        monkeypatch.setitem(sys.modules, f"backend.{name}", mod)
    monkeypatch.setitem(sys.modules, "backend.admin_api",
                        types.ModuleType("backend.admin_api"))
    conftest._reset_phase2_modules()
    assert called == ["access", "guard"]
    assert set(conftest._RESETTABLE) == {
        "backend.identity", "backend.access", "backend.guard",
        "backend.admin_api",
        # phase 3: the senders' limits, the lines said once
        "backend.contract_deps", "backend.mailer",
        # when the settings at Stripe were looked at, what is set up there,
        # and whether the sale has started
        "backend.stripe_setup", "backend.stripe_store",
        "backend.sale_switch",
        # which accounts are going, and who couldn't be found at Clerk
        "backend.gone_accounts", "backend.lost_sign_ins"}


def test_beta_rows_are_gone_in_the_next_test_1():
    accounts.beta_upsert(["person@example.com"], now=T0)


def test_beta_rows_are_gone_in_the_next_test_2():
    assert accounts.beta_list() == []


def test_only_a_changed_identity_counts_as_a_change():
    """accounts.identity_stamp moves when a cached identity really
    changes — a new account, another address, the verification — not on
    every lookup that finds the same (every CLEO_IDENTITY_TTL_S per
    signed-in account): what is derived from the verified addresses
    (access.key_accounts) is rebuilt only then."""
    start = accounts.identity_stamp()
    accounts.set_identity("user_a", "person@example.com", True, now=T0)
    first = accounts.identity_stamp()
    assert first > start                                  # new account
    accounts.set_identity("user_a", "person@example.com", True,
                          now=T0 + DAY)
    assert accounts.identity_stamp() == first             # the same again
    assert accounts.get_user("user_a")["email_checked_at"] == \
        pytest.approx(T0 + DAY)                           # still written
    accounts.set_identity("user_a", "person@example.com", False,
                          now=T0 + 2 * DAY)
    second = accounts.identity_stamp()
    assert second > first                                 # unverified
    accounts.set_identity("user_a", "other@example.com", False,
                          now=T0 + 3 * DAY)
    assert accounts.identity_stamp() > second             # another address
    third = accounts.identity_stamp()
    accounts.ensure_user("user_a", "other@example.com")
    assert accounts.identity_stamp() == third
    accounts.ensure_user("user_a", "third@example.com")
    assert accounts.identity_stamp() > third
