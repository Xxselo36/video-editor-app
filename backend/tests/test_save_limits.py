"""What the saves of the editor may write (backend/main.py "What saves may
write"): every save writes the project's whole row again. So nothing is
written when nothing changed, what a project keeps has a length that fits
its video, and an account, and all of them together, write so many MB a
minute. Whoever is over it is told to wait, and the web app does
(web/src/features/editor/session/saveRate.test.ts)."""
from __future__ import annotations

import json
import random
from dataclasses import asdict
from types import SimpleNamespace

import pytest

import backend.main as M
from backend import doc as D
from backend import limits
from backend.jobs import store
from conftest import REPO

WORDS = [{"text": t, "start": i * 0.5, "end": i * 0.5 + 0.4}
         for i, t in enumerate(["we", "are", "gonna", "win", "this"])]
CLIPS = [(0.0, 3.0), (4.0, 9.0)]
KEEP = {"type": "keep", "start": 10.0, "end": 10.6}


def _start(n):
    """The n-th place to say "Cleo start" at."""
    return {"type": "start", "start": 2.0 + n / 10, "end": 2.6 + n / 10}


def _job(owner=None, words=WORDS, **fields):
    job = store.create(None, {}, **({"owner_id": owner} if owner else {}))
    store.update(job.id, **{
        "status": "awaiting_review", "segments": CLIPS, "duration": 30.0,
        "mezz_key": f"jobs/{job.id}/mezz.mp4",
        "doc": D.build_doc(D.words_from_transcript(words), "en", {}),
        **fields})
    return store.get(job.id)


@pytest.fixture(autouse=True)
def no_previews(monkeypatch):
    """No preview is encoded for the saves here."""
    monkeypatch.setattr(M, "_rebuild_preview", lambda *a, **k: None)


@pytest.fixture
def writes(monkeypatch):
    """The projects written, in order."""
    M._settle_preview_builds(15)
    wrote, modify = [], store.modify

    def spy(job_id, fn):
        out = modify(job_id, fn)
        if out is not None:
            wrote.append(job_id)
        return out
    monkeypatch.setattr(store, "modify", spy)
    return wrote


@pytest.fixture
def now(monkeypatch):
    """The time the limits go by, moved by hand."""
    t = [1000.0]
    monkeypatch.setattr(limits, "time",
                        SimpleNamespace(monotonic=lambda: t[0]))
    return t


@pytest.fixture
def room(monkeypatch):
    """room(job, n, of_all=None): an account may write `job` so often in a
    minute (`of_all`: all of them together, at once)."""
    def _room(job, n, of_all=None):
        monkeypatch.setenv("CLEO_SAVE_MB_PER_MIN",
                           str((n - 0.5) * store.row_bytes(job.id) / 1e6))
        if of_all is not None:
            monkeypatch.setattr(M, "_SAVES_ALL", limits.Buckets(
                lambda: (1.0, (of_all - 0.5) * store.row_bytes(job.id))))
    return _room


# Every save of a project: (method, path, body of the n-th one).
SAVES = {
    "doc": ("PATCH", "doc", lambda n: {
        "base_rev": n, "rev": n + 1,
        "style": {"presetId": "power", "overrides": {"y": 0.5 + n / 100}}}),
    "timeline": ("POST", "edit-segments", lambda n: {
        "segments": [{"start": 0, "end": 3 + n / 10}],
        "base_rev": n, "rev": n + 1}),
    "timeline without revisions": ("POST", "edit-segments", lambda n: {
        "segments": [{"start": 0, "end": 3 + n / 10}]}),
    "phrases": ("POST", "phrases", lambda n: {"rev": n + 1, "phrases": [
        {"start": 0, "end": 1, "text": f"line {n}"}]}),
    "title": ("PATCH", "", lambda n: {"title": f"Take {n}"}),
    "style": ("PATCH", "", lambda n: {"caption_style": {
        "presetId": "power", "overrides": {"y": 0.5 + n / 100}}}),
    "post text": ("POST", "social-caption", lambda n: {"text": f"Hi {n}"}),
    "commands": ("POST", "recompute-scenes", lambda n: {
        "events": [_start(n), KEEP]}),
}


def _save(client, job_id, kind, n, headers=None, **more):
    method, path, body = SAVES[kind]
    return client.request(method, f"/jobs/{job_id}/{path}".rstrip("/"),
                          headers=headers, json={**body(n), **more})


# ── nothing changed, nothing written ─────────────────────────────────


@pytest.mark.parametrize("kind", SAVES)
def test_a_save_that_changes_nothing_is_not_written(client, writes, kind):
    job = _job()
    r = _save(client, job.id, kind, 0)
    assert r.status_code == 200, r.text
    assert writes == [job.id]
    before = asdict(store.get(job.id))
    # The same again, on the revision it was told: a yes, as before.
    revs = ({"base_rev": 1, "rev": 2} if "base_rev" in SAVES[kind][2](0)
            else {})
    again = _save(client, job.id, kind, 0, **revs)
    assert again.status_code == 200, again.text
    assert kind != "doc" or again.json() == {"rev": 2}
    assert writes == [job.id] and asdict(store.get(job.id)) == before
    # What does change is written.
    r = _save(client, job.id, kind, 2)
    assert r.status_code == 200, r.text
    assert writes == [job.id] * 2


@pytest.mark.parametrize("kind", ["doc", "timeline"])
def test_the_next_save_goes_on_from_the_revision_that_was_told(
        client, writes, kind):
    job = _job()

    def save(n, base, rev):
        r = _save(client, job.id, kind, n, base_rev=base, rev=rev)
        return r.status_code, r.json().get("rev")
    assert save(1, 0, 10)[0] == 200
    # Twice the same content: 20 and 30 are a yes, and not stored.
    assert save(1, 10, 20)[0] == save(1, 20, 30)[0] == 200
    assert writes == [job.id]
    # What was told before the newest is as old as ever ...
    assert save(2, 20, 40) == (409, 10)
    # ... the newest stands for the stored one ...
    assert save(2, 30, 40)[0] == 200
    # ... until there is another.
    assert save(3, 30, 50) == (409, 40)
    assert save(3, 40, 50)[0] == 200
    # A tab that has just read the project stands on the stored one.
    assert save(3, 50, 60)[0] == 200
    assert save(4, 50, 70)[0] == 200
    assert len(writes) == 4


def test_an_older_list_of_lines_stays_old_when_the_newest_was_not_written(
        client, writes):
    job = _job()

    def save(n, rev):
        return _save(client, job.id, "phrases", n, rev=rev).json()
    assert save(1, 10) == {"ok": True, "count": 1}
    assert save(1, 30) == {"ok": True, "count": 1}      # the same: not written
    assert save(0, 20)["stale"] is True                 # overtaken on the way
    assert store.get(job.id).edited_phrases[0]["text"] == "line 1"
    assert save(2, 40) == {"ok": True, "count": 1} and len(writes) == 2


def test_the_same_commands_again_add_no_cuts(client, writes):
    job = _job()
    for _ in range(3):
        assert _save(client, job.id, "commands", 0).status_code == 200
    got = store.get(job.id)
    assert len(got.cut_ranges) == 1 + 1 and writes == [job.id]
    # Other commands: their cuts come on top, as they always did.
    assert _save(client, job.id, "commands", 5).status_code == 200
    assert len(store.get(job.id).cut_ranges) == 2 + 1


# ── what a project keeps ─────────────────────────────────────────────


def _lines(n, text="a line", seconds=30.0):
    step = seconds / n
    return [{"start": i * step, "end": (i + 1) * step, "text": text}
            for i in range(n)]


def test_the_lines_fit_the_length_of_the_video(client, writes):
    job = _job()        # 30 s
    most, chars = D.max_words(30.0), D.max_text(30.0)
    assert (most, chars) == (2600, 33_000)

    def save(lines):
        r = client.post(f"/jobs/{job.id}/phrases", json={"phrases": lines})
        return r.status_code, r.json().get("code")
    assert save(_lines(most + 1)) == (400, "too_many_words")
    assert save(_lines(100, "x" * 400)) == (400, "too_many_words")
    assert writes == []
    # More than anybody says in 30 s is still taken.
    assert save(_lines(most, "word word")) == (200, None)
    # Nobody knows how long: what any video may have.
    unknown = _job(duration=None)
    assert client.post(f"/jobs/{unknown.id}/phrases", json={
        "phrases": _lines(3000)}).status_code == 200


def test_the_words_fit_the_length_of_the_video(client):
    job = _job()
    most = D.max_words(30.0)

    def add(first, n, text="x", base=0, rev=1):
        r = client.patch(f"/jobs/{job.id}/doc", json={
            "base_rev": base, "rev": rev, "words": {"delete": [], "upsert": [
                {"id": f"n{first + i}", "text": text, "start": 3.0,
                 "end": 3.0} for i in range(n)]}})
        return r.status_code, r.json().get("code", "ok")
    # (A request has at most 64 KB: a full document takes several.)
    assert add(0, 200, "y" * 170) == (400, "too_many_words")
    rev = 0
    for k in range(3):
        assert add(k * 800, 800, base=rev, rev=rev + 1) == (200, "ok")
        rev += 1
    room_left = most - len(store.get(job.id).doc["words"])
    assert add(5000, room_left + 1, base=rev, rev=9) == (400, "too_many_words")
    assert add(5000, room_left, base=rev, rev=9) == (200, "ok")


def test_a_document_that_is_longer_already_can_still_be_edited(client):
    """From before the caps, or of a recording whose length was read
    wrong: its words can be changed (for longer ones, too) and deleted, and
    the lines made of them are saved; only no more are added."""
    many = [{"text": "abcdefg", "start": i * 0.001, "end": i * 0.001 + 0.0005}
            for i in range(5000)]
    job = _job(words=many)
    assert 5000 > D.max_words(30.0) and 5000 * 7 > D.max_text(30.0)
    word = {**job.doc["words"][0], "text": "abcdefghij"}

    def patch(base, up=(), de=()):
        r = client.patch(f"/jobs/{job.id}/doc", json={
            "base_rev": base, "rev": base + 1,
            "words": {"upsert": list(up), "delete": list(de)}})
        return r.status_code, r.json().get("code", "ok")

    def save(lines):
        r = client.post(f"/jobs/{job.id}/phrases", json={"phrases": lines})
        return r.status_code, r.json().get("code", "ok")
    assert patch(0, [word]) == (200, "ok")
    assert store.get(job.id).doc["words"][0]["text"] == "abcdefghij"
    assert save(_lines(625, " ".join(["abcdefg"] * 8))) == (200, "ok")
    assert save(_lines(5000, "abcdefg")) == (200, "ok")
    assert patch(1, de=[job.doc["words"][5]["id"]]) == (200, "ok")
    more = [{"id": f"w0001.{i}", "text": "x", "start": 0, "end": 0}
            for i in (1, 2)]
    assert patch(2, more) == (400, "too_many_words")
    assert save(_lines(5000, "abcdefg")) == (400, "too_many_words")
    assert save(_lines(625, "x" * 200)) == (400, "too_many_words")


def test_an_hour_of_somebody_who_talks_fast_fits(client):
    minutes, per_minute = 60, 250
    assert D.max_words(minutes * 60) >= 3 * minutes * per_minute
    # Chinese counts every character as a word: 300 a minute.
    assert D.max_words(600) > 3 * 10 * 300
    # A word has six or seven characters, its space among them.
    assert D.max_text(minutes * 60) >= 15 * minutes * per_minute


def test_commands_and_their_cuts_have_a_number(client, writes, monkeypatch):
    monkeypatch.setenv("CLEO_MAX_EDIT_SEGMENTS", "3")
    job = _job()

    def save(events):
        r = client.post(f"/jobs/{job.id}/recompute-scenes",
                        json={"events": events})
        return r.status_code, r.json().get("code", "ok")
    assert save([_start(0), KEEP] * 2) == (400, "too_many_segments")
    assert save([_start(0), KEEP]) == (200, "ok")
    assert len(store.get(job.id).cut_ranges) == 2
    # Each time other cuts: the list ends at its number.
    codes = [save([_start(n)])[1] for n in (1, 2, 3)]
    assert codes == ["ok", "too_many_segments", "too_many_segments"]
    assert len(store.get(job.id).cut_ranges) == 3 and len(writes) == 2


# ── how much is written in a minute ──────────────────────────────────


@pytest.mark.parametrize("kind", SAVES)
def test_an_account_writes_so_much_in_a_minute(client, auth_on, bearer, now,
                                               room, kind):
    job, me = _job("user_a"), bearer("user_a")
    assert _save(client, job.id, kind, 0, me).status_code == 200
    M._SAVES.clear()
    room(job, 3)
    codes = [_save(client, job.id, kind, n, me).status_code
             for n in range(1, 4)]
    assert codes == [200] * 3
    kept = asdict(store.get(job.id))
    r = _save(client, job.id, kind, 4, me)
    assert (r.status_code, r.json()["code"]) == (429, "too_many_requests")
    assert 1 <= int(r.headers["Retry-After"]) <= 60
    assert asdict(store.get(job.id)) == kept
    # Every kind of save, and the other things that write the project.
    for other in SAVES:
        assert _save(client, job.id, other, 7, me).status_code == 429
    for path in ("preview", "fonts/refresh"):
        assert client.post(f"/jobs/{job.id}/{path}", headers=me
                           ).status_code == 429
    assert client.post(f"/jobs/{job.id}/transcribe-span", headers=me, json={
        "start": 12, "end": 14, "base_rev": 4, "rev": 5}).status_code == 429
    # Looking goes on, and so do other people.
    assert client.get(f"/jobs/{job.id}/doc", headers=me).status_code == 200
    theirs = _job("user_b")
    assert _save(client, theirs.id, kind, 0, bearer("user_b")
                 ).status_code == 200
    # The same save again, once the time is up that it was told.
    now[0] += int(r.headers["Retry-After"])
    assert _save(client, job.id, kind, 4, me).status_code == 200


def test_it_counts_what_is_written_not_how_often(client, auth_on, bearer,
                                                 now, room):
    """A small project can be saved more often than a big one, and what
    isn't written isn't counted."""
    small, me = _job("user_a"), bearer("user_a")
    big = _job("user_a", **_hour(20))
    assert store.row_bytes(big.id) > 20 * store.row_bytes(small.id)
    room(big, 2)
    assert [_save(client, big.id, "title", n, me).status_code
            for n in range(3)] == [200, 200, 429]
    now[0] += 60
    assert {_save(client, small.id, "title", n, me).status_code
            for n in range(20)} == {200}
    now[0] += 60
    assert {_save(client, big.id, "title", 9, me).status_code
            for _ in range(20)} == {200}


def test_a_project_bigger_than_a_minutes_share_can_be_saved(client, now,
                                                            room):
    job = _job()
    room(job, 0.75)                 # (a quarter of its row a minute)
    assert _save(client, job.id, "title", 1).status_code == 200
    r = _save(client, job.id, "title", 2)
    assert r.status_code == 429
    now[0] += int(r.headers["Retry-After"])
    assert _save(client, job.id, "title", 2).status_code == 200


def test_all_accounts_together_have_a_share_as_well(client, auth_on, bearer,
                                                    now, room):
    jobs = {u: _job(u) for u in ("user_a", "user_b", "user_c")}
    room(jobs["user_a"], 50, of_all=2)

    def save(user, n=1):
        return _save(client, jobs[user].id, "title", n, bearer(user))
    assert save("user_a").status_code == save("user_b").status_code == 200
    r = save("user_c")
    assert (r.status_code, r.json()["code"]) == (503, "server_busy")
    assert int(r.headers["Retry-After"]) >= 1
    now[0] += int(r.headers["Retry-After"])
    assert save("user_c").status_code == 200


def test_the_operators_tools_are_not_counted(client, auth_on, monkeypatch,
                                             now, room):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    job = _job("user_a")
    room(job, 1)
    assert {_save(client, job.id, "title", n, {"X-Admin-Token": "s3cret"}
                  ).status_code for n in range(5)} == {200}
    assert M._SAVES.keys() == M._SAVES_ALL.keys() == 0


def test_without_accounts_each_project_counts_by_itself(client, now, room):
    job = _job()
    room(job, 1, of_all=9)
    assert [_save(client, job.id, "title", n).status_code
            for n in (1, 2)] == [200, 429]
    assert _save(client, _job().id, "title", 1).status_code == 200


def test_the_limit_can_be_switched_off(client, monkeypatch, now):
    monkeypatch.setenv("CLEO_SAVE_MB_PER_MIN", "0")
    job = _job()
    M._SAVES.spend(f"job:{job.id}", 1e12)
    assert {_save(client, job.id, "title", n).status_code
            for n in range(5)} == {200}


def test_a_save_is_in_even_if_its_size_cannot_be_read(client, monkeypatch):
    def broken(job_id):
        raise OSError("gone away")
    monkeypatch.setattr(store, "row_bytes", broken)
    job = _job()
    assert _save(client, job.id, "title", 1).status_code == 200
    assert store.get(job.id).title == "Take 1"


def test_the_preview_built_for_a_save_counts_too(monkeypatch, tmp_path):
    """It is stored in the same row, for the same account."""
    from backend import pipeline
    monkeypatch.undo()              # the real _rebuild_preview
    monkeypatch.setattr(pipeline, "_ffmpeg_cuts_preview",
                        lambda src, segs, out, *a: open(out, "wb").close())
    job = _job("user_a")
    M._rebuild_preview(job.id, "/src.mp4", [(0.0, 1.0)])
    wrote = M._save_mb_per_min() * 1e6 - M._SAVES._left["user_a"][0]
    assert wrote == pytest.approx(store.row_bytes(job.id), rel=0.01)


def test_new_caption_fonts_are_made_so_often(client, monkeypatch):
    """It takes seconds of this server's time, so there is a number a
    minute; asking for what is there already isn't counted."""
    from backend import font_subset
    made = []
    monkeypatch.setattr(font_subset, "covers", lambda have, text: bool(have))
    monkeypatch.setattr(font_subset, "public", lambda subsets: subsets)
    monkeypatch.setattr(font_subset, "refresh",
                        lambda *a: made.append(1) or {"noto-sans-jp-800": {}})
    words = [{"text": "今日", "start": 0, "end": 0.5}]
    job = _job(doc=D.build_doc(D.words_from_transcript(words), "ja", {}))
    codes = [client.post(f"/jobs/{job.id}/fonts/refresh").status_code
             for _ in range(7)]
    assert codes == [200] * 5 + [429] * 2 and len(made) == 5
    store.update(job.id, font_subsets={"noto-sans-jp-800": {"rev": "x"}})
    assert client.post(f"/jobs/{job.id}/fonts/refresh").status_code == 200


# ── people who edit don't meet it ────────────────────────────────────


def _hour(per_minute=200):
    """An hour's video of somebody who talks fast, cut and edited."""
    rnd = random.Random(7)
    said = [w for w in (REPO / "DEPLOY.md").read_text(encoding="utf-8"
                                                      ).split()
            if w.isalpha()][:4000]
    words, t = [], 0.4
    step = 60 / per_minute
    for _ in range(60 * per_minute):
        words.append({"text": rnd.choice(said), "start": round(t, 2),
                      "end": round(t + step * rnd.uniform(0.45, 0.9), 2),
                      "probability": round(rnd.uniform(0.5, 1), 4)})
        t += step
    clips, cuts, t = [], [], 0.0
    while t < 3600:
        end = min(3600.0, t + rnd.uniform(3, 9))
        gap = end + rnd.uniform(0.3, 1.2)
        clips.append((round(t, 3), round(end, 3)))
        cuts.append({"id": len(cuts), "start": round(end, 3),
                     "end": round(gap, 3), "source": "silence",
                     "kind": "silence"})
        t = gap
    lines = [{"start": w[0]["start"], "end": w[-1]["end"],
              "original_start": w[0]["start"], "original_end": w[-1]["end"],
              "confidence": 0.93, "text": " ".join(x["text"] for x in w)}
             for w in (words[i:i + 8] for i in range(0, len(words), 8))]
    subtitles = [{"start": w["start"], "end": w["end"], "text": w["text"],
                  "original_start": w["start"], "original_end": w["end"],
                  "confidence": w["probability"]} for w in words]
    return dict(words=words, duration=3600.0, segments=clips, cut_ranges=cuts,
                preview_segments=[list(c) for c in clips],
                subtitles=subtitles, edited_phrases=lines,
                settings={"segment_effects": [
                    {"speed": 1.0, "fadeIn": 0.0, "fadeOut": 0.0,
                     "volume": 1.0} for _ in clips]})


def test_an_hour_of_the_fastest_editing_there_is_is_never_refused(client):
    """The editor saves 75 times a minute at most, and each save of it
    writes the row twice: the document and its lines, or the timeline and
    its preview (session/saveRate.test.ts, which counts with this size)."""
    job = _job(**_hour())
    size = store.row_bytes(job.id)
    assert 0.5e6 < size < 0.8e6
    # It counts as much as it writes.
    before = M._save_mb_per_min() * 1e6
    assert _save(client, job.id, "doc", 0).status_code == 200
    assert before - M._SAVES._left[f"job:{job.id}"][0] == pytest.approx(
        store.row_bytes(job.id))
    M._SAVES.clear()
    M._SAVES_ALL.clear()
    # Four people at once, each with an hour's video, for an hour.
    now = 1000.0
    for _ in range(60 * 75):
        now += 0.8
        for who in "abcd":
            assert M._SAVES.wait_s(who, now) == 0
            assert M._SAVES_ALL.wait_s("", now) == 0
            for _ in range(2):
                M._SAVES.spend(who, size, now)
                M._SAVES_ALL.spend("", size, now)


def test_the_size_of_a_row(client):
    small, big = _job(), _job(**_hour())
    assert 0 < store.row_bytes(small.id) < 10_000
    text = len(json.dumps(asdict(store.get(big.id))))
    assert text / 5 < store.row_bytes(big.id) < text / 3
    assert store.row_bytes("000000000000") == 0
    assert store.row_bytes("not an id") == 0
