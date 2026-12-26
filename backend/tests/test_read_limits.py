"""What one account may read of its projects (backend/main.py "What reading
may take"): so much a minute, counted by the size of what is read, whatever
it is asked for. Far more than people at work need; whoever is over it is
told to wait, and the web app does (web/src/lib/api.test.ts). And what it
asks for at once is answered one after the other (_turn)."""
from __future__ import annotations

import asyncio
import random
import threading
import time
from types import SimpleNamespace

import httpx
import pytest

import backend.main as M
from backend import doc as D
from backend import limits
from backend.jobs import store
from conftest import TEST_DB
from storage_project import analysed, export, reopen

ADMIN = {"X-Admin-Token": "s3cret"}


@pytest.fixture(autouse=True)
def no_previews(monkeypatch):
    """No preview is encoded for the saves here."""
    monkeypatch.setattr(M, "_rebuild_preview", lambda *a, **k: None)


@pytest.fixture
def now(monkeypatch):
    """The time the limits go by, moved by hand."""
    t = [1000.0]
    monkeypatch.setattr(limits, "time",
                        SimpleNamespace(monotonic=lambda: t[0]))
    return t


@pytest.fixture
def counted(monkeypatch):
    """What counted, in bytes, since it was last emptied."""
    took: list[float] = []
    spend = M._READS.spend

    def spy(who, amount, *a):
        took.append(amount)
        return spend(who, amount, *a)
    monkeypatch.setattr(M._READS, "spend", spy)
    return took


def _in_review(owner="user_a", **fields):
    job = export(analysed(owner=owner, files=False).id, files=False)
    store.update(job.id, edit_rev=0, **fields)
    return reopen(job.id).id


SAVED = {"segments": [{"start": 0, "end": 3}], "base_rev": 0, "rev": 5}
ASKED = {
    "the project": ("GET", "/jobs/{id}", None),
    "its document": ("GET", "/jobs/{id}/doc", None),
    "its captions": ("GET", "/jobs/{id}/subtitles", None),
    "its picture": ("GET", "/jobs/{id}/poster", None),
    "its video": ("GET", "/jobs/{id}/proxy-video", None),
    "a file to take away": ("GET", "/jobs/{id}/captions.srt", None),
    "all of them": ("GET", "/jobs?fields=summary", None),
    "their state": ("GET", "/jobs/status?ids={id}", None),
    "a save": ("POST", "/jobs/{id}/edit-segments", SAVED),
    "its commands": ("POST", "/jobs/{id}/recompute-scenes", {"events": []}),
    "an export": ("POST", "/jobs/{id}/render", {"subtitles": "none"}),
}


def test_an_upload_sent_again_counts_as_well(client, auth_on, bearer,
                                             monkeypatch, now):
    """It is answered with its project; while its account has to wait, so
    does the upload."""
    monkeypatch.setenv("CLEO_READ_MB_PER_MIN", "12")
    key = "uploads/user_a/a.mp4"
    job_id = store.create(None, {}, owner_id="user_a",
                          idempotency_key=key).id
    codes = []
    for _ in range(14):
        r = client.post("/jobs", data={"storage_key": key},
                        headers=bearer("user_a"))
        codes.append(r.status_code)
        assert r.status_code == 429 or r.json()["job_id"] == job_id
    assert codes == sorted(codes) and codes.count(200) in range(9, 13)
    assert int(r.headers["Retry-After"]) >= 1


@pytest.mark.parametrize("what", ASKED)
def test_whoever_has_read_his_share_waits_and_goes_on(
        client, auth_on, bearer, monkeypatch, now, what):
    monkeypatch.setenv("CLEO_READ_MB_PER_MIN", "12")    # 3 MB at once
    monkeypatch.setenv("CLEO_PROXY_VIDEO", "direct")
    mine, theirs = _in_review(), _in_review("user_b")
    method, path, body = ASKED[what]

    def ask(job_id, who):
        return client.request(method, path.format(id=job_id), json=body,
                              headers=bearer(who), follow_redirects=False)
    asked = 0
    while (r := ask(mine, "user_a")).status_code != 429:
        assert r.status_code in (200, 307, 400, 409), r.text
        asked += 1
        assert asked < 13       # (each counts a quarter of a megabyte)
    assert r.json() == {"detail": "too_many_requests",
                        "code": "too_many_requests", "params": {}}
    wait = int(r.headers["Retry-After"])
    assert 1 <= wait <= 60
    # Nobody else waits for it …
    assert ask(theirs, "user_b").status_code != 429
    # … and he goes on when he was told to.
    now[0] += wait
    assert ask(mine, "user_a").status_code != 429


@pytest.mark.parametrize("method, path, body", [
    ("PATCH", "", {"title": "Anders"}), ("POST", "/edit-segments", SAVED),
    ("POST", "/recompute-scenes", {"events": []}),
    ("POST", "/social-caption", {"text": "Anders"})])
def test_a_save_that_is_in_is_not_refused(client, auth_on, bearer, now,
                                          method, path, body):
    """However much it read, it is answered as ever. The next one waits."""
    job_id, me = _in_review(), bearer("user_a")
    M._READS.spend("user_a", M._READS.rate()[1] - 10)
    codes = [client.request(method, f"/jobs/{job_id}{path}", json=body,
                            headers=me).status_code for _ in range(2)]
    assert codes == [200, 429]


def test_one_share_for_all_projects_of_an_account(client, auth_on, bearer,
                                                  monkeypatch, now):
    monkeypatch.setenv("CLEO_READ_MB_PER_MIN", "12")
    jobs = [_in_review() for _ in range(3)]
    codes = [client.get(f"/jobs/{jobs[i % 3]}", headers=bearer("user_a")
                        ).status_code for i in range(20)]
    assert codes[0] == 200 and codes[-1] == 429
    assert sorted(codes) == codes and codes.count(200) <= 12


def test_who_was_given_an_address_uses_up_nothing_of_the_owners(
        client, auth_on, bearer, monkeypatch, now):
    """The address of a video or a file, passed on. However often somebody
    opens it: its owner works on, and plays the video himself (that has the
    same token), and so does everybody else who was given it. All of them
    together may read half as much a minute as an account."""
    monkeypatch.setenv("CLEO_READ_MB_PER_MIN", "12")
    jobs = [_in_review() for _ in range(2)]
    tokens = [client.get(f"/jobs/{j}", headers=bearer("user_a")).json()[
        "download_token"] for j in jobs]

    def opened(address, path="captions.srt"):
        """20 times, of both projects by turns."""
        codes = [client.get(f"/jobs/{jobs[i % 2]}/{path}?t={tokens[i % 2]}",
                            headers={"X-Real-IP": address},
                            follow_redirects=False).status_code
                 for i in range(20)]
        assert sorted(codes) == codes and codes[-1] == 429
        return 20 - codes.count(429)
    once = opened("198.51.100.7")
    assert once > 5
    assert opened("198.51.100.8", "watch") >= once
    assert client.get(f"/jobs/{jobs[0]}", headers=bearer("user_a")
                      ).status_code == 200
    # From however many places.
    assert opened("198.51.100.9") < once / 2
    assert M._LINK_READS.rate()[0] == M._READS.rate()[0] / 2


def test_the_owner_plays_and_saves_his_video_while_others_use_up_its_address(
        client, auth_on, bearer, monkeypatch, now):
    """His player and his downloads have the same address, and nothing else
    to say who asks: he is known by where he is signed in."""
    monkeypatch.setenv("CLEO_READ_MB_PER_MIN", "12")
    job_id = _in_review()
    home, me = {"X-Real-IP": "198.51.100.7"}, bearer("user_a")
    token = client.get(f"/jobs/{job_id}", headers={**me, **home}
                       ).json()["download_token"]

    def opened(path, at):
        return client.get(f"/jobs/{job_id}/{path}?t={token}", headers=at,
                          follow_redirects=False).status_code
    for i in range(60):
        last = opened("watch", {"X-Real-IP": f"203.0.113.{i % 6}"})
    assert last == 429
    for path in ("watch", "download", "captions.srt"):
        assert opened(path, home) != 429
    # Somebody else's sign-in is none of the owner's, and at one address no
    # more can be read than at any other.
    away = {"X-Real-IP": "198.51.100.8"}
    client.get("/jobs", headers={**bearer("user_b"), **away})
    assert opened("watch", away) == 429
    assert [opened("watch", home) for _ in range(20)][-1] == 429


def test_what_is_asked_for_in_vain_counts_too(client, auth_on, bearer,
                                              counted):
    theirs = _in_review("user_b")
    for path, least in (("/jobs/000000000000", M._READ_LEAST),
                        (f"/jobs/{theirs}", M._READ_LEAST + 1000)):
        counted.clear()
        assert client.get(path, headers=bearer("user_a")).status_code == 404
        assert sum(counted) >= least


def test_it_holds_without_accounts_and_can_be_switched_off(
        client, monkeypatch, now):
    monkeypatch.setenv("CLEO_READ_MB_PER_MIN", "4")
    job_id = _in_review(owner=None)
    codes = [client.get(f"/jobs/{job_id}").status_code for _ in range(9)]
    assert codes[0] == 200 and codes[-1] == 429
    monkeypatch.setenv("CLEO_READ_MB_PER_MIN", "0")
    assert {client.get(f"/jobs/{job_id}").status_code
            for _ in range(9)} == {200}


def test_the_operators_tools_are_not_counted(client, auth_on, monkeypatch,
                                             counted):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    job_id = _in_review()
    for path in (f"/jobs/{job_id}", f"/jobs/{job_id}/doc", "/jobs",
                 f"/jobs/status?ids={job_id}"):
        assert client.get(path, headers=ADMIN).status_code == 200
    assert counted == []


# ── one after the other ──────────────────────────────────────────────


@pytest.fixture
def at_once(monkeypatch):
    """at_once([(headers, method, path, body)]): all of it asked for at the
    same moment, of one server. Returns the answers' codes, how many
    projects one account had being read at a time, at most, and when
    (seconds) each account's were read."""
    lock, reading, most = threading.Lock(), [], [0]
    owners: dict[str, str] = {}
    began, when = [0.0], []

    def slowly(real, whose):
        def read(what, *a, **kw):
            owner = whose(what)
            with lock:
                reading.append(owner)
                most[0] = max(most[0], max(map(reading.count, reading)))
                when.append((time.monotonic() - began[0], owner))
            time.sleep(0.02 if owners else 0)
            try:
                return real(what, *a, **kw)
            finally:
                with lock:
                    reading.remove(owner)
        return read
    for name, whose in (("get", owners.get), ("modify", owners.get),
                        ("status_many", lambda ids: owners.get(ids[0])),
                        ("list_by_owner", lambda owner: owner)):
        monkeypatch.setattr(store, name, slowly(getattr(store, name), whose))

    async def ask(asked):
        async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=M.app),
                base_url="http://t") as c:
            return await asyncio.gather(*(
                c.request(method, path, json=body, headers=headers)
                for headers, method, path, body in asked))

    def _at_once(asked):
        owners.update((job.id, job.owner_id) for job in store.scan())
        when.clear()
        most[0], began[0] = 0, time.monotonic()
        codes = [r.status_code for r in asyncio.run(ask(asked))]
        return codes, most[0], when
    return _at_once


def test_an_account_is_answered_one_after_the_other(
        client, auth_on, bearer, at_once, monkeypatch):
    """However much it asks for at once, of however many projects, reading
    and saving."""
    # (A preview that a save asks for is built on its own.)
    monkeypatch.setattr(M, "_preview_needed", lambda job: False)
    one, other = _in_review(), _in_review()
    me = bearer("user_a")
    codes, most, _ = at_once([
        (me, "GET", f"/jobs/{one}", None),
        (me, "GET", f"/jobs/{one}/doc", None),
        (me, "GET", f"/jobs/{other}/doc", None),
        (me, "GET", f"/jobs/{other}/subtitles", None),
        (me, "GET", f"/jobs/{one}/captions.srt", None),
        (me, "GET", "/jobs?fields=summary", None),
        (me, "GET", f"/jobs/status?ids={one},{other}", None),
        (me, "PATCH", f"/jobs/{one}", {"title": "Anders"}),
        (me, "PATCH", f"/jobs/{other}/doc", {
            "base_rev": 0, "rev": 7, "format": {"aspect": "9:16"}}),
        (me, "POST", f"/jobs/{one}/phrases", {"rev": 7, "phrases": [
            {"start": 0, "end": 1, "text": "Hallo"}]}),
        (me, "POST", f"/jobs/{one}/edit-segments", SAVED),
        (me, "POST", f"/jobs/{one}/social-caption", {"text": "Neu"}),
        (me, "POST", f"/jobs/{one}/render", {"subtitles": "none"})])
    assert codes == [200] * 12 + [400]
    assert most == 1


def test_nobody_else_waits_for_it(client, auth_on, bearer, at_once):
    """More of one account's at once than the server has threads: somebody
    else who comes after all of it is answered long before."""
    mine, theirs = _in_review(), _in_review("user_b")
    codes, _, when = at_once(
        [(bearer("user_a"), "GET", f"/jobs/{mine}", None)] * 60
        + [(bearer("user_b"), "GET", f"/jobs/{theirs}", None)])
    assert codes == [200] * 61
    order = [owner for _at, owner in when]
    assert order.index("user_b") < 20 and order.count("user_a") == 60


def test_a_turn_ends_with_a_refusal_too(client, auth_on, bearer, at_once):
    mine, me = _in_review(), bearer("user_a")
    codes, _, _ = at_once([(me, "GET", "/jobs/000000000000", None),
                           (me, "POST", f"/jobs/{mine}/phrases",
                            {"phrases": 1}),
                           (me, "GET", f"/jobs/{mine}", None)])
    assert codes == [404, 400, 200]
    assert not M._TURNS


# ── how much something counts ────────────────────────────────────────


def _hour(owner="user_a"):
    """An hour's talk by somebody who talks fast, in review: 12 000 words,
    their captions, the lines the editor saves beside them, a cut every six
    seconds."""
    rnd = random.Random(7)
    text = [w for w in (D.__doc__ or "").split() if w.isalpha()]
    words = D.words_from_transcript(
        {"word": rnd.choice(text), "start": i * 0.3, "end": i * 0.3 + 0.21,
         "probability": rnd.random()} for i in range(12_000))
    lines = [{"start": g[0]["start"], "end": g[-1]["end"], "confidence": 0.93,
              "original_start": g[0]["start"], "original_end": g[-1]["end"],
              "text": " ".join(w["text"] for w in g)}
             for g in (words[i:i + 8] for i in range(0, len(words), 8))]
    units = [{**{k: w[k] for k in ("start", "end", "text")},
              "original_start": w["start"], "original_end": w["end"],
              "confidence": 0.93} for w in words]
    clips = [(i * 6.0, i * 6.0 + 5.2) for i in range(600)]
    job = analysed(owner=owner, files=False, duration=3600.0, segments=clips,
                   preview_segments=clips, subtitles=units,
                   edited_phrases=lines, doc=D.build_doc(words, "de", {}))
    store.update(job.id, settings={"segment_effects": [
        {"speed": 1.0, "fadeIn": 0.0, "fadeOut": 0.0, "volume": 1.0}
        for _ in clips]})
    return job.id


@pytest.fixture
def counts(client, auth_on, bearer, counted):
    """counts(job, what): by how many megabytes a request counts."""
    revs = iter(range(1, 1000))

    def _counts(job_id, what) -> float:
        n = next(revs)
        cur = store.get(job_id)
        method, path, body = {
            **ASKED,
            "words saved": ("PATCH", "/jobs/{id}/doc", {
                "base_rev": cur.doc_rev, "rev": cur.doc_rev + 1,
                "style": {"presetId": "power",
                          "overrides": {"y": n / 1000}}}),
            "words refused": ("PATCH", "/jobs/{id}/doc", {
                "base_rev": -5, "rev": -4, "format": {"aspect": "9:16"}}),
            "lines saved": ("POST", "/jobs/{id}/phrases", {
                "phrases": cur.edited_phrases[1:],
                "rev": cur.edited_phrases_rev + 1}),
            "the same lines again": ("POST", "/jobs/{id}/phrases", {
                "phrases": cur.edited_phrases,
                "rev": cur.edited_phrases_rev + 1}),
            "clips saved": ("POST", "/jobs/{id}/edit-segments", {
                "segments": [{"start": 0, "end": 3 + n / 100},
                             *({"start": a, "end": b}
                               for a, b in cur.segments[1:])],
                "base_rev": cur.edit_rev, "rev": cur.edit_rev + 1}),
        }[what]
        counted.clear()
        r = client.request(method, path.format(id=job_id), json=body,
                           headers=bearer("user_a"), follow_redirects=False)
        assert r.status_code == (409 if what == "words refused" else 200), (
            what, r.text)
        return sum(counted) / 1e6
    return _counts


def test_it_counts_by_how_much_is_read(counts):
    short, long = _in_review(), _hour()
    look, doc = counts(long, "the project"), counts(long, "its document")
    assert counts(short, "the project") < look
    assert counts(short, "its document") < 0.3 < 1 < doc
    if TEST_DB == "postgres":       # (SQLite hands out whole rows)
        assert look < doc / 1.5
    # A save reads the project whole, also one that ends up refused or finds
    # nothing new; what it writes counts there (test_save_limits.py).
    whole = counts(long, "words saved")
    assert whole > 2.5
    for what in ("words refused", "lines saved", "the same lines again"):
        assert counts(long, what) == pytest.approx(whole, rel=0.2), what
    # The timeline's is answered with the project: one look more.
    assert counts(long, "clips saved") == pytest.approx(whole + look, rel=0.1)


def test_a_caption_file_counts_by_its_captions(counts):
    """Making it takes far longer than reading them."""
    job = _hour()
    cur = store.get(job)
    file = {"clips": [[a, b, 1.0] for a, b in cur.segments], "units": [
        [u["text"], u["start"], u["end"]] for u in cur.subtitles]}
    store.update(job, export_captions=file)
    whole = counts(job, "a file to take away")
    store.update(job, export_captions={**file, "units": file["units"][:10]})
    assert 12 < whole - counts(job, "a file to take away") < 14


def test_commands_count_by_the_words_they_go_through(counts):
    """None of their cuts may end inside a word: all of them are looked
    at."""
    job = _hour()
    assert counts(job, "its commands") > 12 + counts(job, "clips saved")


# ── nobody who works meets it ────────────────────────────────────────


def _an_hour_of(minute: dict[float, float]) -> None:
    """An hour, each minute like `minute` ({megabytes: how often}): is
    anything refused?"""
    assert M._read_mb_per_min() == 1200
    per_s = sum(mb * n for mb, n in minute.items()) * 1e6 / 60
    now = 1000.0
    for _ in range(3600):
        now += 1
        assert M._READS.wait_s("user_a", now) == 0
        M._READS.spend("user_a", per_s, now)


def test_an_hour_of_hard_work_in_three_windows_is_far_below(counts):
    """The busiest minute there was when a person's hour was played through
    in a browser: an hour's talk in two windows and on a phone, 4 300 edits,
    each in all three (Dec 2026). And twice as much would go."""
    job = _hour()
    opened = sum(counts(job, what) * n for what, n in {
        "the project": 6, "its document": 3, "its captions": 1}.items())
    words, clips = counts(job, "words saved"), counts(job, "clips saved")
    look = counts(job, "the project")
    # (100 saves of words and lines, 21 of the timeline, 42 looks.)
    _an_hour_of({words: 200, clips: 42, look: 42} if TEST_DB == "postgres"
                else {words: 100, clips: 21})
    # Opening all of them at once, with a projects page full of them.
    M._READS.clear()
    M._READS.spend("user_a", (3 * opened + 25 * 2) * 1e6, 0.0)
    assert M._READS.wait_s("user_a", 0.0) == 0


@pytest.mark.skipif(TEST_DB != "postgres", reason="SQLite hands out whole "
                    "rows, so there a look at a project counts as much as "
                    "all of it")
def test_the_limit_of_the_saves_comes_first(counts):
    """However fast the editor saves: as long as what it writes is within
    its own limit, what it reads for that is within this one, with three
    windows beside it that look once a second."""
    job = _hour()
    writes = store.row_bytes(job) / 1e6
    saves = M._save_mb_per_min() / writes
    assert saves > 150
    _an_hour_of({counts(job, "words saved"): saves,
                 counts(job, "the project"): 3 * 60})


def test_in_the_long_run_it_is_the_same_for_whatever_is_asked():
    """However many ask at once and however much each reads."""
    took = 0.0
    size, per_s = M._READS.rate()[1], M._READS.rate()[0]
    rnd = random.Random(3)
    for tick in range(6000):        # ten minutes, ten looks a second
        for _ in range(3):
            amount = rnd.choice([0.3, 1, 18, 40]) * 1e6
            if M._READS.wait_s("a", tick / 10) == 0:
                M._READS.spend("a", amount, tick / 10)
                took += amount
    assert took <= size + per_s * 600 + 40e6
