"""POST /jobs/{id}/transcribe-span (backlog #20).

Groq is faked (whisper_groq.transcribe_via_groq, as the whisper tests
do) and so is the ffmpeg cut, except in the one test that runs ffmpeg
on a real file. Covers: owner / state rules like the doc routes, the
span cap, the merge into the doc (ids, order, rev rule), idempotency
(called twice: no second Groq call, the same answer), the rate limit,
R2 sources (a presigned URL, never a download)."""
from __future__ import annotations

import json
import shutil
import subprocess
import time

import pytest

from backend import access, accounts, doc as D
from backend import media, span_transcribe as S, whisper_groq
from backend.jobs import store

WORDS = [{"text": t, "start": s, "end": e} for t, s, e in [
    ("we", 0.0, 0.4), ("are", 0.5, 0.9),            # then 4 s without words
    ("back", 5.0, 5.4), ("again", 5.5, 5.9)]]


def _review_job(owner=None, **fields):
    job = store.create(None, {}, **({"owner_id": owner} if owner else {}))
    doc = D.build_doc(D.words_from_transcript(WORDS), "en", {})
    base = dict(status="awaiting_review", segments=[(0.0, 1.0), (5.0, 6.0)],
                duration=6.0, doc=doc, mezz_key=media.job_prefix(job.id) + "mezz.mp4")
    base.update(fields)
    store.update(job.id, **base)
    return store.get(job.id)


@pytest.fixture
def groq(monkeypatch):
    """Groq answers `state.words` (times within the cut audio); ffmpeg is
    faked (it records the source)."""
    class State:
        words = [{"word": " hello", "start": 0.7, "end": 1.0, "probability": 0.9},
                 {"word": " there", "start": 1.1, "end": 1.5, "probability": 0.8}]
        calls: list = []
        sources: list = []
        languages: list = []

    state = State()
    state.calls, state.sources, state.languages = [], [], []

    def fake_groq(path, initial_prompt=None, language=None):
        state.calls.append(path)
        state.languages.append(language)
        return {"language": language or "en",
                "segments": [{"words": list(state.words)}]}

    def fake_extract(source, start, duration, out):
        state.sources.append((source, start, duration))
        with open(out, "wb") as f:
            f.write(b"audio")

    monkeypatch.setattr(whisper_groq, "transcribe_via_groq", fake_groq)
    monkeypatch.setattr(S, "extract_audio", fake_extract)
    S_rate = __import__("backend.main", fromlist=["_SPAN_RATE"])._SPAN_RATE
    S_rate._events.clear()
    return state


def _span(client, job_id, start=1.2, end=4.6, base=0.0, rev=1727700000001, **kw):
    return client.post(f"/jobs/{job_id}/transcribe-span", headers=kw.get("headers"),
                       json={"start": start, "end": end,
                                           "base_rev": base, "rev": rev})


def test_transcribes_and_merges_into_the_doc(client, groq):
    job = _review_job()
    r = _span(client, job.id)
    assert r.status_code == 200, r.text
    body = r.json()
    # the audio from 0.6 s before the span: Groq's 0.7 → 1.3 s source
    assert groq.sources[0][1] == pytest.approx(0.6)
    assert [w["text"] for w in body["words"]] == ["hello", "there"]
    assert body["words"][0]["id"] == "t1300" and body["words"][0]["start"] == pytest.approx(1.3)
    assert body["rev"] == 1727700000001 and body["changed"] is True
    got = store.get(job.id)
    assert got.doc_rev == 1727700000001 and got.doc["rev"] == 1727700000001
    assert [w["text"] for w in got.doc["words"]] == ["we", "are", "hello", "there", "back", "again"]
    assert got.doc["spans"] == [[1.2, 4.6, 0.0, 1727700000001]]
    # the doc stays valid for the editor's next PATCH (its own rule)
    r = client.patch(f"/jobs/{job.id}/doc", content=json.dumps(
        {"base_rev": 1727700000001, "rev": 1727700000002,
         "words": {"upsert": [{**body["words"][0], "text": "Hello"}], "delete": []}}),
        headers={"content-type": "application/json"})
    assert r.status_code == 200, r.text
    # the analysis language goes along (one pass in it)
    assert groq.languages == ["en"]


def test_the_groq_call_is_booked(client, groq, monkeypatch):
    """Never charged, but paid by us: the Groq call goes into the job's
    costs and the spend ledger (the daily cost guard). Before, it ran
    outside any tracked stage — invisible to both."""
    from backend import costs
    fake = whisper_groq.transcribe_via_groq

    def paid(path, initial_prompt=None, language=None):
        costs.record_groq(3.4)                     # billed as 10 s
        return fake(path, initial_prompt=initial_prompt, language=language)
    monkeypatch.setattr(whisper_groq, "transcribe_via_groq", paid)
    job = _review_job()
    assert _span(client, job.id).status_code == 200
    assert store.get(job.id).costs["groq_audio_s"] == 10.0
    [spend] = [e["data"] for e in store.events(0, kinds=("spend",))
               if e["job_id"] == job.id]
    assert spend["stage"] == "span"
    assert spend["usd"] >= round(10 * costs.RATES["groq_whisper_s"], 6)


def test_called_twice_is_idempotent(client, groq):
    job = _review_job()
    first = _span(client, job.id).json()
    # the same request again (its answer was lost): no second Groq call,
    # the same words, and it is still this client's change
    again = _span(client, job.id)
    assert again.status_code == 200
    assert again.json() == first
    assert len(groq.calls) == 1
    # another client on another rev: the words, but not its change
    other = _span(client, job.id, base=5.0, rev=1727700000009).json()
    assert other["changed"] is False and other["words"] == first["words"]
    assert len(groq.calls) == 1 and store.get(job.id).doc_rev == 1727700000001


def test_silence_is_remembered(client, groq):
    groq.words = []
    job = _review_job()
    r = _span(client, job.id)
    assert r.json() == {"words": [], "rev": 1727700000001, "changed": True}
    _span(client, job.id, start=1.5, end=4.0, base=1727700000001, rev=1727700000002)
    assert len(groq.calls) == 1     # inside a span Whisper found empty


def test_words_overlapping_the_doc_are_dropped_and_hallucinations_hidden(client, groq):
    job = _review_job()
    # "are" ends at 0.9: a word in the context audio before the span is not taken
    groq.words = [{"word": "are", "start": 0.0, "end": 0.3},
                  {"word": "Thanks", "start": 1.0, "end": 1.3},
                  {"word": "for", "start": 1.3, "end": 1.5},
                  {"word": "watching", "start": 1.5, "end": 2.0}]
    body = _span(client, job.id).json()
    assert [w["text"] for w in body["words"]] == ["Thanks", "for", "watching"]
    assert all(w["hidden"] and w["nospeech"] for w in body["words"])


def test_span_with_words_is_not_transcribed(client, groq):
    job = _review_job()
    r = _span(client, job.id, start=4.8, end=6.0)
    assert r.json()["changed"] is False
    assert [w["text"] for w in r.json()["words"]] == ["back", "again"]
    assert groq.calls == []


@pytest.mark.parametrize("body,status", [
    ({"start": 1.0, "end": 62.0, "base_rev": 0, "rev": 1}, 400),     # > 60 s
    ({"start": 2.0, "end": 2.1, "base_rev": 0, "rev": 1}, 400),      # too short
    ({"start": 3.0, "end": 2.0, "base_rev": 0, "rev": 1}, 400),
    ({"start": 1.0, "end": 2.0}, 400),                               # no revs
    ({"start": 1.0, "end": 2.0, "base_rev": 0, "rev": 1, "x": 1}, 400),
    ([1, 2], 400),
])
def test_refuses_bad_spans(client, groq, body, status):
    job = _review_job(duration=120.0)
    r = client.post(f"/jobs/{job.id}/transcribe-span", json=body)
    assert r.status_code == status
    assert groq.calls == []


def test_the_cap_is_sixty_seconds(client, groq):
    job = _review_job(duration=120.0)
    r = _span(client, job.id, start=6.0, end=66.0)
    assert r.status_code == 200, r.text
    r = _span(client, job.id, start=66.0, end=126.5, base=1727700000001, rev=1727700000002)
    assert r.status_code == 400 and r.json()["detail"] == "invalid_payload"


def test_stale_rev_and_states(client, groq):
    job = _review_job(doc_rev=5.0)
    for base, rev in ((4.0, 6.0), (5.0, 5.0)):
        r = _span(client, job.id, base=base, rev=rev)
        assert (r.status_code, r.json()["detail"], r.json()["rev"]) == (
            409, "stale_rev", 5.0)
    assert store.get(job.id).doc_rev == 5.0 and "spans" not in store.get(job.id).doc
    assert groq.calls == []         # nothing paid for words it can't store
    done = _review_job(status="done")
    assert _span(client, done.id).json()["detail"] == "doc_read_only"
    old = store.create(None, {})
    store.update(old.id, status="awaiting_review")
    assert _span(client, old.id).json()["detail"] == "no_doc"
    assert _span(client, "000000000000").status_code == 404
    gone = _review_job(mezz_key=None)
    assert _span(client, gone.id).status_code == 409


def test_owner_only(client, groq, auth_on, bearer):
    job = _review_job(owner="user_a")
    assert _span(client, job.id, headers=bearer("user_b")).status_code == 404
    assert _span(client, job.id).status_code in (401, 404)
    assert groq.calls == []
    r = _span(client, job.id, headers=bearer("user_a"))
    assert r.status_code == 200, r.text


def test_rate_limited(client, groq, monkeypatch):
    from backend import main as M
    monkeypatch.setattr(M._SPAN_RATE, "limit", 2)
    job = _review_job()
    assert _span(client, job.id).status_code == 200
    assert _span(client, job.id).status_code == 200
    r = _span(client, job.id)
    assert (r.status_code, r.json()["detail"]) == (429, "too_many_requests")


def test_budget_and_billed_seconds():
    # a video may use its own length, at least BUDGET_MIN_S
    assert S.budget_s(None) == S.budget_s(30.0) == S.BUDGET_MIN_S
    assert S.budget_s(1800.0) == 1800.0
    # a call is billed for its audio (the span and its context), at
    # least Groq's minimum
    assert S.billed_s({"start": 1.0, "end": 2.0}, 60.0) == S.GROQ_MIN_BILLED_S
    assert S.billed_s({"start": 10.0, "end": 60.0}, 600.0) == pytest.approx(51.2)
    assert S.billed_s({"start": 589.0, "end": 600.0}, 600.0) == pytest.approx(11.6)


def test_a_video_may_use_its_own_length_at_most(client, groq, monkeypatch):
    """A client looping over spans can't make Groq time grow: the calls
    of one video add up in job.costs (no client writes there) and stop
    at its budget (409 span_limit: the editor shows its quiet retry
    chip). Answers it already has still come back."""
    monkeypatch.setattr(S, "BUDGET_MIN_S", 15.0)
    job = _review_job()                       # 6 s long: 15 s of budget
    assert _span(client, job.id).status_code == 200          # billed 10 s
    assert store.get(job.id).costs["span_audio_s"] == 10.0
    r = _span(client, job.id, start=4.7, end=4.95, base=1727700000001,
              rev=1727700000002)                             # 10 s more
    assert (r.status_code, r.json()["detail"]) == (409, "span_limit")
    assert r.json()["limit_s"] == 15
    assert len(groq.calls) == 1
    assert store.get(job.id).costs["span_audio_s"] == 10.0
    # the first span again (its answer was lost): no Groq, no budget
    assert _span(client, job.id).status_code == 200
    assert len(groq.calls) == 1


def test_what_groq_billed_counts_and_a_failed_call_too(client, groq,
                                                       monkeypatch):
    from backend import costs
    fake = whisper_groq.transcribe_via_groq

    def two_passes(path, initial_prompt=None, language=None):
        costs.record_groq(12.0)                  # a second language pass
        costs.record_groq(12.0)
        return fake(path, initial_prompt=initial_prompt, language=language)
    monkeypatch.setattr(whisper_groq, "transcribe_via_groq", two_passes)
    job = _review_job()
    assert _span(client, job.id).status_code == 200
    assert store.get(job.id).costs["span_audio_s"] == 24.0

    def boom(*a, **k):
        raise whisper_groq.GroqTranscriptionError("down")
    monkeypatch.setattr(whisper_groq, "transcribe_via_groq", boom)
    r = _span(client, job.id, start=4.7, end=4.95, base=1727700000001,
              rev=1727700000002)
    assert r.status_code == 502
    assert store.get(job.id).costs["span_audio_s"] == 34.0


def test_none_from_twice_the_daily_spend_cap(client, groq, monkeypatch):
    """Like an export: uploads held back (the cap) still lets a project
    be finished; from twice the cap nothing paid starts."""
    from backend import main as M
    job = _review_job()
    monkeypatch.setattr(M, "_spend_state", lambda usd: "uploads")
    assert _span(client, job.id).status_code == 200
    monkeypatch.setattr(M, "_spend_state", lambda usd: "all")
    r = _span(client, job.id, start=4.7, end=4.95, base=1727700000001,
              rev=1727700000002)
    assert (r.status_code, r.json()["detail"]) == (503, "beta_full_today")
    assert len(groq.calls) == 1


# ── Groq's requests of the day, which everybody shares ───────────────


def _groq_said(left, limit=100, ago=60.0):
    store.record_event("groq_quota", None, {"limit": limit, "left": left},
                       at=time.time() - ago)


@pytest.mark.parametrize("limit,left,ago,goes", [
    (100, 90, 60, True), (100, 51, 60, True),
    (100, 49, 60, False), (100, 0, 60, False),
    # What comes back over the day counts: half of it in twelve hours.
    (100, 20, 6 * 3600, False), (100, 20, 8 * 3600, True),
    # A bigger plan has the same share, of more.
    (14_400, 7300, 60, True), (14_400, 7000, 60, False)])
def test_the_analyses_keep_their_share_of_the_day(client, groq, limit, left,
                                                  ago, goes):
    """Groq counts the requests of all of us together. Below half of them
    a span waits, and an analysis finds what it needs."""
    from backend import main as M
    job = _review_job()
    _groq_said(left, limit, ago)
    r = _span(client, job.id)
    if goes:
        assert r.status_code == 200, r.text
        assert len(groq.calls) == 1
        return
    assert (r.status_code, r.json()["code"]) == (
        503, "transcription_unavailable")
    # Asked again once the share is back, as far as anybody knows now.
    share = left / limit + ago / 86400
    assert int(r.headers["Retry-After"]) == pytest.approx(
        (S.FOR_ANALYSES - share) * 86400, abs=5)
    assert groq.calls == [] and groq.sources == []
    got = store.get(job.id)
    assert not got.doc_rev and "span_audio_s" not in (got.costs or {})
    # The owner hears of few requests only from the analyses.
    assert S.FOR_ANALYSES > M._GROQ_LOW


def test_the_named_wait_is_long_enough(client, groq, monkeypatch):
    from backend import main as M
    job = _review_job()
    _groq_said(49, ago=0)
    wait = int(_span(client, job.id).headers["Retry-After"])
    assert wait == pytest.approx(864, abs=2)        # one of 100, at 24 h
    now = time.time
    monkeypatch.setattr(M.time, "time", lambda: now() + wait)
    assert _span(client, job.id).status_code == 200


def test_an_answer_that_is_there_already_takes_no_request(client, groq):
    job = _review_job()
    first = _span(client, job.id)
    assert first.status_code == 200
    _groq_said(0)
    assert _span(client, job.id).json() == first.json()
    assert len(groq.calls) == 1


def test_where_nobody_knows_what_is_left_a_number_for_all(
        client, groq, monkeypatch):
    """No word of Groq's for a day (a first run, another service in its
    place): so many spans a day, whoever asks."""
    from backend import main as M
    monkeypatch.setattr(M._SPAN_BLIND, "limit", 2)
    _groq_said(0, ago=86400 + 60)                 # (too long ago)
    answers = [_span(client, _review_job().id) for _ in range(3)]
    assert [r.status_code for r in answers] == [200, 200, 503]
    assert answers[-1].headers["Retry-After"] == "3600"
    # Once it says something, that counts.
    _groq_said(80)
    assert _span(client, _review_job().id).status_code == 200
    assert S.PER_DAY_BLIND < 100 * S.FOR_ANALYSES


def _spans_today(owner, n, ago=3600.0):
    for i in range(n):
        store.record_spend({"at": time.time() - ago - i, "owner_id": owner,
                            "job_id": "x", "stage": "span",
                            "usd_providers": 0.0001})


def test_an_account_has_a_number_a_day(client, groq, auth_on, bearer,
                                       monkeypatch):
    """Whatever Groq's plan. Correcting text for a whole day stays far
    below it: the editor asks 40 times in a sitting at most."""
    _groq_said(14_000, limit=14_400)
    job, me = _review_job(owner="user_a"), bearer("user_a")
    # Other work and the day before don't count, one's own spans do.
    _spans_today("user_a", 30, ago=86400 + 60)
    _spans_today("user_b", 30)
    store.record_spend({"at": time.time(), "owner_id": "user_a",
                        "job_id": "x", "stage": "analyze",
                        "usd_providers": 0.01})
    _spans_today("user_a", S.PER_DAY - 1, ago=7200)
    assert _span(client, job.id, headers=me).status_code == 200
    r = _span(client, job.id, start=4.7, end=4.95, base=1727700000001,
              rev=1727700000002, headers=me)
    body = r.json()
    assert (r.status_code, body["code"]) == (429, "usage_limit")
    assert body["params"]["scope"] == "day"
    # From when on it goes again: a day after the oldest of them.
    oldest = time.time() - 7200 - (S.PER_DAY - 2)
    assert int(r.headers["Retry-After"]) == pytest.approx(
        oldest + 86400 - time.time(), abs=30)
    assert body["params"]["resets_at"]
    assert len(groq.calls) == 1
    # Somebody else goes on, and so does the owner.
    theirs = _review_job(owner="user_b")
    assert _span(client, theirs.id, headers=bearer("user_b")
                 ).status_code == 200
    monkeypatch.setattr(access, "limits_exempt",
                        lambda user: user.id == "user_a")
    assert _span(client, job.id, start=4.7, end=4.95, base=1727700000001,
                 rev=1727700000002, headers=me).status_code == 200


def test_the_accounts_of_one_approval_share_that_number(
        client, groq, auth_on, bearer, gate, beta_add):
    """As its minutes and its costs: one person's, however many accounts
    signed in with it, and what a deleted one took still counts."""
    _groq_said(14_000, limit=14_400)
    gate("on")
    for box, people in (("cleo_review@gmail.com", ("user_a", "user_b", "user_gone")),
                        ("else@example.com", ("user_c",))):
        beta_add(box, activated_at=time.time() - 86400, user_id=people[0])
        for one in people:
            accounts.set_identity(one, box, True)
    _spans_today("user_gone", S.PER_DAY - 2)
    accounts.delete_user("user_gone")
    _spans_today("user_b", 1)
    job, me = _review_job(owner="user_a"), bearer("user_a")
    assert _span(client, job.id, headers=me).status_code == 200
    r = _span(client, job.id, start=4.7, end=4.95, base=1727700000001,
              rev=1727700000002, headers=me)
    assert (r.status_code, r.json()["code"]) == (429, "usage_limit")
    other = _review_job(owner="user_c")
    assert _span(client, other.id, headers=bearer("user_c")).status_code == 200


def test_groq_off_and_failing(client, monkeypatch, groq):
    job = _review_job()
    monkeypatch.setattr(whisper_groq, "transcribe_via_groq", lambda *a, **k: None)
    r = _span(client, job.id)
    assert (r.status_code, r.json()["detail"]) == (503, "transcription_unavailable")

    def boom(*a, **k):
        raise whisper_groq.GroqTranscriptionError("down")
    monkeypatch.setattr(whisper_groq, "transcribe_via_groq", boom)
    assert _span(client, job.id).status_code == 502
    assert "spans" not in store.get(job.id).doc       # nothing recorded


def test_a_hidden_hallucination_does_not_block_real_words(client, groq):
    # the only word in the gap is a hidden "Thank you." over the pause:
    # a real word there replaces nothing, but it is not dropped either
    job = _review_job()
    doc = dict(store.get(job.id).doc)
    ghost = {"id": "w9000", "text": "Thanks.", "start": 1.9, "end": 2.6,
             "hidden": True, "nospeech": True}
    doc["words"] = sorted(doc["words"] + [ghost], key=lambda w: w["start"])
    store.update(job.id, doc=doc)
    groq.words = [{"word": " right", "start": 1.4, "end": 2.0, "probability": 0.9}]
    body = _span(client, job.id).json()
    assert [w["text"] for w in body["words"] if not w.get("hidden")] == ["right"]
    assert body["changed"] is True


def test_busy_job_is_refused_at_once(client, groq):
    from backend import main as M
    job = _review_job()
    lock = M._span_lock(job.id)
    assert lock.acquire(blocking=False)
    try:
        r = _span(client, job.id)
    finally:
        lock.release()
    assert (r.status_code, r.json()["detail"]) == (409, "busy")
    assert r.headers.get("retry-after") == "5"
    assert groq.calls == []
    assert _span(client, job.id).status_code == 200      # free again


def test_groq_gets_one_short_attempt(client, groq, monkeypatch):
    seen = []
    groq_fake = whisper_groq.transcribe_via_groq

    def spy(*a, **k):
        seen.append(whisper_groq._REQUEST_POLICY.get())
        return groq_fake(*a, **k)
    monkeypatch.setattr(whisper_groq, "transcribe_via_groq", spy)
    assert _span(client, _review_job().id).status_code == 200
    assert seen == [(1, S.GROQ_TIMEOUT_S)]
    assert whisper_groq._REQUEST_POLICY.get() is None


SIGNED = "https://r2.example/jobs/abc/mezz.mp4?X-Amz-Signature=deadbeef&X-Amz-Credential=key"


def test_redact():
    assert S.redact(f"Opening '{SIGNED}' failed: 403") == "Opening '<url> failed: 403"
    assert S.redact("no url here") == "no url here"


@pytest.mark.parametrize("how", ["stderr", "timeout"])
def test_presigned_url_never_logged(monkeypatch, capsys, how):
    def fake_run(cmd, **kw):
        assert kw["timeout"] == S.FFMPEG_TIMEOUT_S == 45
        # over a URL a stalled read fails after RW_TIMEOUT_S, before the -i
        i = cmd.index("-rw_timeout")
        assert cmd[i + 1] == "15000000" and i < cmd.index("-i")
        if how == "timeout":
            raise subprocess.TimeoutExpired(cmd, kw["timeout"])
        return subprocess.CompletedProcess(cmd, 1, "", f"{SIGNED}: Server returned 403 Forbidden")
    monkeypatch.setattr(S.subprocess, "run", fake_run)
    with pytest.raises(S.SpanError) as ei:
        S.transcribe(SIGNED, {"start": 1.0, "end": 2.0}, "en", 10.0)
    assert ei.value.status == 502
    out = capsys.readouterr()
    logged = out.out + out.err
    assert "[span]" in logged
    assert "X-Amz-Signature" not in logged and "r2.example" not in logged


def test_local_source_has_no_rw_timeout(monkeypatch, tmp_path):
    cmds = []

    def fake_run(cmd, **kw):
        cmds.append(cmd)
        with open(cmd[-1], "wb") as f:
            f.write(b"audio")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(S.subprocess, "run", fake_run)
    S.extract_audio(str(tmp_path / "mezz.mp4"), 1.0, 2.0, str(tmp_path / "o.m4a"))
    assert "-rw_timeout" not in cmds[0]


def test_r2_reads_a_presigned_url(client, groq, monkeypatch):
    job = _review_job(proxy_key=None)
    monkeypatch.setattr(media, "store_of", lambda j: "r2")
    from backend import storage
    monkeypatch.setattr(storage, "r2_available", lambda: True)
    monkeypatch.setattr(media, "presign_get", lambda key, **k: f"https://r2.example/{key}?sig=1")
    got = []
    monkeypatch.setattr(media, "get_file", lambda *a, **k: got.append(a))
    assert _span(client, job.id).status_code == 200
    assert groq.sources[0][0].startswith("https://r2.example/jobs/")
    assert got == []                                   # never downloaded whole


@pytest.mark.local_media_only
def test_real_ffmpeg_cut(tmp_path):
    if not shutil.which("ffmpeg"):
        pytest.skip("no ffmpeg")
    src = tmp_path / "tone.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "sine=frequency=440:duration=6", "-c:a", "aac", str(src)], check=True)
    out = tmp_path / "span.m4a"
    S.extract_audio(str(src), 1.0, 2.0, str(out))
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                "-of", "csv=p=0", str(out)], capture_output=True,
                               text=True).stdout)
    assert dur == pytest.approx(2.0, abs=0.1)

