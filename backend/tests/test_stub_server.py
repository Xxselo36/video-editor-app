"""The e2e stub backend (stub_server.py) starts and serves its seeds.

The stub wraps backend internals (the analysis worker's analyze_only,
pipeline.render_to_keys, the preview rebuild, the proxy route), so a
backend change can break it without any change under web/ — whose CI
runs the browser suites against it. This runs it for real, as those
suites do: a subprocess on a free port, anonymous mode, local media.
Needs ffmpeg (the grid clip); not espeak-ng.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

import pytest

import stub_media

from backend import doc as edit_doc

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
WEBM_MAGIC = b"\x1a\x45\xdf\xa3"


class Api:
    def __init__(self, base: str) -> None:
        self.base = base

    def call(self, method: str, path: str, body: bytes | dict | None = None,
             headers: dict | None = None, timeout: float = 120):
        data = json.dumps(body).encode() if isinstance(body, dict) else body
        hdrs = {"Content-Type": "application/json"} if isinstance(body, dict) else {}
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={**hdrs, **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def json(self, method: str, path: str, body: bytes | dict | None = None, **kw):
        status, _, raw = self.call(method, path, body, **kw)
        assert status == 200, f"{method} {path}: {status} {raw[:400]!r}"
        return json.loads(raw)

    def press(self, page: str, do: str, **fields: str) -> tuple[int, str | None, str]:
        """A button on one of the stub's pages in Stripe's place: (status,
        where it sends the browser, the page)."""
        class Stay(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a):
                return None
        req = urllib.request.Request(page, data=urllib.parse.urlencode(
            {"do": do, **fields}).encode())
        try:
            with urllib.request.build_opener(Stay).open(req, timeout=60) as r:
                return r.status, None, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.headers["Location"], e.read().decode()

    def wait_status(self, job_id: str, want: str, timeout: float = 90) -> dict:
        end = time.monotonic() + timeout
        job: dict = {}
        while time.monotonic() < end:
            job = self.json("GET", f"/jobs/{job_id}")
            if job["status"] == want:
                return job
            assert job["status"] != "error", job
            time.sleep(0.25)
        raise AssertionError(f"job {job_id} never reached {want}: {job}")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.contextmanager
def _running_stub(tmp: Path, *flags: str):
    """The stub as the browser suites run it, on a free port: its Api."""
    try:
        stub_media.ffmpeg()
    except RuntimeError as e:
        pytest.skip(str(e))
    port = _free_port()
    # The test run's own settings (DB, R2, test mode) are not the stub's.
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("CLEO_", "R2_", "MOTO_", "DATABASE_URL", "STUB_"))}
    env.update({"STUB_ANALYSIS_SECONDS": "0.3", "TMPDIR": str(tmp),
                "STUB_MEDIA_DIR": os.environ.get("STUB_MEDIA_DIR") or str(tmp / "media")})
    log = open(tmp / "stub.log", "w+")
    proc = subprocess.Popen(
        [sys.executable, str(HERE / "stub_server.py"), "--port", str(port),
         "--web-origin", "http://localhost:3999", *flags],
        cwd=str(REPO), env=env, stdout=log, stderr=subprocess.STDOUT)
    api = Api(f"http://127.0.0.1:{port}")
    try:
        end = time.monotonic() + 240
        while True:
            if proc.poll() is not None:
                log.seek(0)
                pytest.fail(f"stub exited ({proc.returncode}):\n{log.read()[-4000:]}")
            try:
                if api.call("GET", "/health", timeout=2)[0] == 200:
                    break
            except OSError:
                pass
            if time.monotonic() > end:
                log.seek(0)
                pytest.fail(f"stub did not answer /health:\n{log.read()[-4000:]}")
            time.sleep(0.3)
        yield api
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        log.close()


@pytest.fixture(scope="module")
def stub(tmp_path_factory):
    with _running_stub(tmp_path_factory.mktemp("stub")) as api:
        yield api


def test_info(stub):
    info = stub.json("GET", "/_test/info")
    assert info["auth_test"] is False and info["r2"] is False
    assert "review" in info["seeds"] and "done" in info["seeds"]


def test_review_seed_edit_and_render(stub):
    job = stub.json("POST", "/_test/seed/review", {"filename": "smoke.mp4"})
    j = stub.json("GET", f"/jobs/{job['id']}")
    assert j["status"] == "awaiting_review"
    assert j["preview_segments"] == [[0, 6], [7, 14], [15, 22], [23, 30]]  # the grid clip
    assert j["has_proxy"] is False                       # proxy "off" (default)
    assert stub.call("GET", f"/jobs/{job['id']}/proxy-video")[0] == 404
    status, headers, body = stub.call("GET", f"/jobs/{job['id']}/preview-video")
    assert status == 200 and body[:4] == WEBM_MAGIC      # VP8 for Playwright's Chromium

    saved = stub.json("POST", f"/jobs/{job['id']}/edit-segments",
                      {"segments": [{"start": 0, "end": 6}, {"start": 15, "end": 22}]})
    assert saved["preview_ok"] is True
    inner = stub.json("GET", f"/_test/job/{job['id']}")
    assert [[s["start"], s["end"]] for s in inner["edit_segments"]] == [[0, 6], [15, 22]]
    assert inner["preview_version"] >= 2

    subs = stub.json("GET", f"/jobs/{job['id']}/subtitles")["subtitles"]
    stub.json("POST", f"/jobs/{job['id']}/render", {"subtitles": subs, "disabled_cuts": []})
    done = stub.wait_status(job["id"], "done")
    assert "primary" in done["outputs"]
    status, headers, body = stub.call("GET", f"/jobs/{job['id']}/download")
    assert status == 200 and body[:4] == WEBM_MAGIC
    assert headers["content-disposition"].startswith("attachment;")


def test_done_seed_and_proxy_modes(stub):
    done = stub.json("POST", "/_test/seed/done", {"clip": "grid"})
    assert stub.json("GET", f"/jobs/{done['id']}")["status"] == "done"
    status, headers, body = stub.call("GET", f"/jobs/{done['id']}/thumbnail")
    assert status == 200 and headers["content-type"] == "image/jpeg"

    on = stub.json("POST", "/_test/seed/review", {"proxy": "on"})
    assert stub.json("GET", f"/jobs/{on['id']}")["has_proxy"] is True
    status, _, body = stub.call("GET", f"/jobs/{on['id']}/proxy-video")
    assert status == 200 and body[:4] == WEBM_MAGIC

    probe = stub.json("POST", "/_test/seed/review", {"proxy": "probe"})
    assert "has_proxy" not in stub.json("GET", f"/jobs/{probe['id']}")


def test_seeds_with_a_past_under_the_storage_rule(stub):
    """CLEO_STORAGE_RULE set at run time, projects uploaded and exported
    long ago, and the rule's own sweep: the dates and what is left of each
    are the backend's (jobs.storage_dates, main.sweep_storage). Without
    the rule no answer has them."""
    day = 86400
    now = time.time()
    assert stub.json("GET", "/config")["storage"] is None
    old = stub.json("POST", "/_test/seed/done", {"clip": "grid", "age_s": 40 * day})
    assert "edit_until" not in stub.json("GET", f"/jobs/{old['id']}")
    try:
        stub.json("POST", "/_test/config", {"env": {"CLEO_STORAGE_RULE": "on"}})
        assert stub.json("GET", "/config")["storage"] == {"edit_days": 30, "keep_days": 90}

        def dates(job_id: str) -> tuple[int | None, int | None]:
            job = stub.json("GET", f"/jobs/{job_id}")
            return tuple(None if job[k] is None else round((job[k] - now) / day)
                         for k in ("edit_until", "keep_until"))
        new = stub.json("POST", "/_test/seed/review", {"age_s": 25 * day})
        assert dates(new["id"]) == (5, None)
        over = stub.json("POST", "/_test/seed/done", {
            "clip": "grid", "age_s": 40 * day, "exported_ago_s": 20 * day, "sweep": True})
        job = stub.json("GET", f"/jobs/{over['id']}")
        assert dates(over["id"]) == (-10, 70)
        assert (job["status"], job["has_output"]) == ("done", True)
        assert stub.call("POST", f"/jobs/{over['id']}/reopen", {})[0] == 410
        assert stub.call("GET", f"/jobs/{over['id']}/doc")[0] == 410
        lost = stub.json("POST", "/_test/seed/done", {"clip": "grid", "video": False})
        assert stub.json("GET", f"/jobs/{lost['id']}")["has_output"] is False
        assert dates(lost["id"]) == (30, 90)
        never = stub.json("POST", "/_test/seed/review", {"age_s": 40 * day, "sweep": True})
        assert never["status"] == "deleted"
        assert stub.call("GET", f"/jobs/{never['id']}")[0] == 404
    finally:
        stub.json("POST", "/_test/config", {"env": {"CLEO_STORAGE_RULE": None}})
    assert stub.json("GET", "/config")["storage"] is None


def test_a_review_without_a_first_preview_builds_it_on_demand(stub):
    """first_preview false: analysed like CLEO_PROXY_VIDEO=direct does — no
    preview/v1 until a player that fell back to the preview asks."""
    job = stub.json("POST", "/_test/seed/review", {"proxy": "on", "first_preview": False})
    j = stub.json("GET", f"/jobs/{job['id']}")
    assert (j["has_proxy"], j["preview_version"], j["preview_status"]) == (True, 0, "stale")
    assert j["preview_segments"] == [[0, 6], [7, 14], [15, 22], [23, 30]]
    assert stub.json("GET", f"/_test/job/{job['id']}")["preview_key"] is None
    # the fallback player's first request waits for the build and gets it
    status, headers, body = stub.call("GET", f"/jobs/{job['id']}/preview-video?v=0")
    assert status == 200 and body[:4] == WEBM_MAGIC
    j = stub.json("GET", f"/jobs/{job['id']}")
    assert (j["preview_version"], j["preview_status"]) == (1, "ready")
    assert stub.call("GET", f"/jobs/{job['id']}/preview-video?v=0")[2] == body


def test_upload_runs_the_fake_analysis(stub):
    name = f"smoke-{uuid.uuid4().hex[:6]}.mp4"
    stub.json("POST", "/_test/config", {"by_filename": {name: {"clip": "grid"}}})
    _, _, clip = stub.call("GET", "/_test/media/grid.mp4")
    boundary = uuid.uuid4().hex
    parts = [
        (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
         "Content-Type: video/mp4\r\n\r\n").encode() + clip + b"\r\n",
        (f'--{boundary}\r\nContent-Disposition: form-data; name="settings"\r\n\r\n'
         '{"caption_preset": "clipper"}\r\n').encode(),
        f"--{boundary}--\r\n".encode(),
    ]
    job = stub.json("POST", "/jobs", b"".join(parts),
                    headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    # The real POST /jobs: the upload's length is the job's from the start
    # (the time left of its analysis).
    assert job["duration"] == pytest.approx(30.0, abs=0.5)
    review = stub.wait_status(job["id"], "awaiting_review")
    assert review["filename"] == name
    assert review["analysis_started_at"] >= job["created_at"]
    assert len(review["preview_segments"]) == 4          # the grid clip's analysis
    internals = stub.json("GET", f"/_test/job/{job['id']}")
    assert internals["stub"]["clip"] == "grid"
    # the editor plays the proxy: no first preview, as CLEO_PROXY_VIDEO=direct
    # analyses (built when a player falls back)
    assert (review["has_proxy"], review["preview_version"]) == (True, 0)
    assert internals["preview_key"] is None and internals["proxy_key"]
    # new jobs carry the edit document (UT3)
    assert review["has_doc"] is True
    assert stub.json("GET", f"/jobs/{job['id']}/doc")["doc"]["words"][0]["text"] == "Satz"


def test_the_fake_analysis_progress_never_steps_back(stub):
    """Its passes end at 90 and its cleanup reports 85, as the real
    pipeline's do: the job's progress, read as a page reads it, never
    goes down (the real progress writer around the fake analysis keeps
    90 through the cleanup)."""
    name = f"steps-{uuid.uuid4().hex[:6]}.mp4"
    stub.json("POST", "/_test/config", {"by_filename": {name: {"clip": "grid", "analysis_seconds": 10}}})
    _, _, clip = stub.call("GET", "/_test/media/grid.mp4")
    boundary = uuid.uuid4().hex
    body = ((f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
             "Content-Type: video/mp4\r\n\r\n").encode() + clip
            + (f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="settings"\r\n\r\n'
               f"{{}}\r\n--{boundary}--\r\n").encode())
    job = stub.json("POST", "/jobs", body,
                    headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    seen: list[tuple[str | None, float]] = []
    end = time.monotonic() + 90
    while time.monotonic() < end:
        now = stub.json("GET", f"/jobs/{job['id']}")
        if now["status"] != "processing":
            break
        seen.append((now.get("stage"), now["progress"]))
        time.sleep(0.1)
    assert now["status"] == "awaiting_review", now
    progress = [pct for _, pct in seen]
    assert progress == sorted(progress), seen
    cleanup = [pct for stage, pct in seen if stage == "analyze.cleanup"]
    assert cleanup and min(cleanup) >= 90, seen


def test_an_original_keeps_a_landscape_upload_landscape(stub):
    """Format "Original" keeps the source's frame, as the real analysis
    does: a landscape upload ends landscape (its filmstrip's tiles)."""
    name = f"quer-{uuid.uuid4().hex[:6]}.webm"
    _, _, clip = stub.call("GET", "/_test/media/landscape.webm")
    boundary = uuid.uuid4().hex
    parts = [
        (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
         "Content-Type: video/webm\r\n\r\n").encode() + clip + b"\r\n",
        (f'--{boundary}\r\nContent-Disposition: form-data; name="settings"\r\n\r\n'
         '{"target_aspect": "original"}\r\n').encode(),
        f"--{boundary}--\r\n".encode(),
    ]
    job = stub.json("POST", "/jobs", b"".join(parts),
                    headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    review = stub.wait_status(job["id"], "awaiting_review")
    assert stub.json("GET", f"/_test/job/{job['id']}")["stub"]["orientation"] == "landscape"
    tile = review["filmstrip"]
    assert tile["tileW"] > tile["tileH"]


def test_doc_get_and_patch(stub):
    job = stub.json("POST", "/_test/seed/review", {})
    got = stub.json("GET", f"/jobs/{job['id']}/doc")
    doc = got["doc"]
    # a new project's doc is of the current version (doc.py DOC_VERSION: 3)
    assert (got["rev"], got["read_only"], doc["v"], doc["clips"]) == (
        0, False, edit_doc.DOC_VERSION, None)
    assert doc["v"] == 3
    assert doc["style"] == {"presetId": "power", "overrides": {}}
    assert [w["text"] for w in doc["words"][:3]] == ["Satz", "1", "hier."]
    w = dict(doc["words"][0], text="Szene")
    assert stub.json("PATCH", f"/jobs/{job['id']}/doc", {
        "base_rev": 0, "rev": 7, "words": {"upsert": [w]},
        "style": {"presetId": "clipper", "overrides": {"y": 0.6}}}) == {"rev": 7}
    status, _, raw = stub.call("PATCH", f"/jobs/{job['id']}/doc",
                               {"base_rev": 0, "rev": 8, "format": {"aspect": "16:9"}})
    assert status == 409 and json.loads(raw) == {"detail": "stale_rev", "rev": 7,
                                            "code": "stale_rev", "params": {"rev": 7}}
    again = stub.json("GET", f"/jobs/{job['id']}/doc")
    assert again["rev"] == 7 and again["doc"]["words"][0]["text"] == "Szene"
    old = stub.json("POST", "/_test/seed/review", {"doc": False})
    assert stub.call("GET", f"/jobs/{old['id']}/doc")[0] == 404
    assert stub.json("GET", f"/jobs/{old['id']}")["has_doc"] is False


def test_a_doc_v2_project_keeps_its_version_when_edited(stub):
    """A project made before doc version 3 (seed option doc_version) keeps
    the shipped presets' old rules: GET /doc gives v 2 and a PATCH (which
    cannot carry v) leaves it at 2."""
    job = stub.json("POST", "/_test/seed/review", {"doc_version": 2})
    got = stub.json("GET", f"/jobs/{job['id']}/doc")
    assert (got["rev"], got["doc"]["v"]) == (0, 2)
    w = dict(got["doc"]["words"][0], text="Szene")
    assert stub.json("PATCH", f"/jobs/{job['id']}/doc", {
        "base_rev": 0, "rev": 3, "words": {"upsert": [w]},
        "style": {"presetId": "minimal", "overrides": {"y": 0.6}}}) == {"rev": 3}
    again = stub.json("GET", f"/jobs/{job['id']}/doc")
    assert (again["rev"], again["doc"]["v"]) == (3, 2)
    assert again["doc"]["words"][0]["text"] == "Szene"
    status, _, _ = stub.call("PATCH", f"/jobs/{job['id']}/doc",
                             {"base_rev": 3, "rev": 4, "v": 3})
    assert status == 400                      # "v" is not a patch field
    assert stub.json("GET", f"/jobs/{job['id']}/doc")["doc"]["v"] == 2


def test_a_word_no_font_has_and_a_language_without_captions(stub):
    """What the web's suites need for them: a word that says something else,
    an export that stops at it as the real one does, and a doc built for
    another language."""
    job = stub.json("POST", "/_test/seed/review_speech",    # (no espeak needed)
                    {"clip": "grid", "texts": {"1": "שלום"}, "render": "characters"})["id"]
    words = stub.json("GET", f"/jobs/{job}/doc")["doc"]["words"]
    assert words[1]["text"] == "שלום" and words[0]["text"] != "שלום"
    subs = stub.json("GET", f"/jobs/{job}/subtitles")["subtitles"]
    stub.json("POST", f"/jobs/{job}/render", {"subtitles": subs, "disabled_cuts": []})
    end = time.monotonic() + 30
    while (j := stub.json("GET", f"/jobs/{job}"))["status"] == "processing" and time.monotonic() < end:
        time.sleep(0.2)
    assert (j["status"], j["error_code"], j["error_params"]) == (
        "awaiting_review", "caption_characters", {"chars": "שלום"})

    th = stub.json("POST", "/_test/seed/review_speech", {"clip": "grid", "language": "th"})["id"]
    d = stub.json("GET", f"/jobs/{th}/doc")["doc"]
    assert (d["language"], d["style"]["presetId"]) == ("th", "none")


def test_whisper_like_times_touch_and_drift():
    """whisper_times (wordcuts-11): the stub's words had ideal gaps (0 of
    87 pairs touching; real Whisper: 94 %), so no e2e test ever saw a
    cut on touching words."""
    true = [{"text": "a", "start": 0.05, "end": 0.40}, {"text": "b", "start": 0.44, "end": 0.80},
            {"text": "c", "start": 1.50, "end": 1.90}, {"text": "d", "start": 1.95, "end": 2.30}]
    got = stub_media.whisper_like(true)
    assert [(w["start"], w["end"]) for w in got] == [
        (0.0, 0.34), (0.34, 0.7), (1.4, 1.85), (1.85, 2.2)]
    assert true[0]["start"] == 0.05            # the input is left alone


@pytest.mark.skipif(not stub_media.has_espeak(), reason="the speech clip needs espeak-ng")
def test_review_speech_with_whisper_times(stub):
    plain = stub.json("POST", "/_test/seed/review_speech", {})
    real = stub.json("POST", "/_test/seed/review_speech", {"whisper_times": True})

    def words(job):
        return stub.json("GET", f"/jobs/{job['id']}/doc")["doc"]["words"]
    a, b = words(plain), words(real)
    assert [w["text"] for w in a] == [w["text"] for w in b]
    touching = sum(1 for x, y in zip(b, b[1:]) if y["start"] - x["end"] < 1e-6)
    assert touching > len(b) / 2
    assert all(y["start"] <= x["start"] for x, y in zip(a, b))


@pytest.mark.skipif(not stub_media.has_espeak(), reason="the speech clip needs espeak-ng")
def test_cut_kinds_and_a_cleo_cut_take(stub):
    """UX10: seeded cuts carry their reason; ai_cuts add a Cleo-cut take
    and a repeat (its words cut: "filler", not hidden); extra_words a
    word in a pause (nospeech)."""
    job = stub.json("POST", "/_test/seed/review_speech", {
        "ai_cuts": [[10.45, 13.55, "voice_cmd"], [24.6, 25.6, "filler"]],
        "extra_words": [{"text": "really", "start": 14.2, "end": 14.5, "nospeech": True}]})
    cuts = stub.json("GET", f"/jobs/{job['id']}")["cut_ranges"]
    assert {"silence", "filler", "voice_cmd"} <= {c["kind"] for c in cuts}
    take = next(c for c in cuts if c["kind"] == "voice_cmd")
    assert take["start"] <= 10.45 and take["end"] >= 13.55
    words = {w["text"]: w for w in stub.json("GET", f"/jobs/{job['id']}/doc")["doc"]["words"]}
    assert words["Most"]["cut"] == "filler" and "hidden" not in words["Most"]
    assert words["really"]["nospeech"] is True and "hidden" not in words["really"]
    assert words["Nobody"]["cut"] == "voice_cmd"
    assert words["uh,"]["filler"] and words["uh,"]["hidden"] and "cut" not in words["uh,"]
    # the grid clip has no fillers: pauses only
    grid = stub.json("POST", "/_test/seed/review", {})
    assert {c["kind"] for c in stub.json("GET", f"/jobs/{grid['id']}")["cut_ranges"]} == {"silence"}


def test_filmstrip_seeded_and_made_lazily(stub):
    """UX7b: seeded jobs have the clip's filmstrip; `filmstrip: false`
    makes a job from before it, which gets one on the first request."""
    job = stub.json("POST", "/_test/seed/review", {})
    meta = stub.json("GET", f"/jobs/{job['id']}")["filmstrip"]
    assert meta["tileH"] == 90 and meta["n"] >= 1 and meta["interval"] == 1.0
    status, _, raw = stub.call("GET", f"/jobs/{job['id']}/filmstrip")
    assert status == 200 and raw[:2] == b"\xff\xd8"
    old = stub.json("POST", "/_test/seed/review", {"filmstrip": False})   # (no espeak needed)
    assert stub.json("GET", f"/jobs/{old['id']}")["filmstrip"] is None
    assert stub.call("GET", f"/jobs/{old['id']}/filmstrip?meta=1")[0] == 202
    end = time.monotonic() + 30
    while stub.call("GET", f"/jobs/{old['id']}/filmstrip?meta=1")[0] != 200:
        assert time.monotonic() < end, "no lazy filmstrip"
        time.sleep(0.25)
    made = stub.json("GET", f"/jobs/{old['id']}")["filmstrip"]
    # the same grid clip's tiles (n: the job's duration vs the probed proxy's)
    same = ("interval", "tileW", "tileH")
    assert {k: made[k] for k in same} == {k: meta[k] for k in same}
    assert abs(made["n"] - meta["n"]) <= 1


def test_r2_stub_lets_a_whole_run_open_its_uploads(tmp_path):
    """The R2 suites' pages are all 127.0.0.1, one caller with auth off:
    a whole run (both projects, CI's retries) opens more multipart
    uploads than production lets one caller open in an hour
    (CLEO_UPLOAD_INITS_PER_HOUR, 20). The stub has no such cap: the last
    suites' uploads were refused (429 too_many_uploads) on CI."""
    with _running_stub(tmp_path, "--r2") as api:
        assert api.json("GET", "/_test/info")["r2"] is True
        for n in range(61):
            status, _, raw = api.call("POST", "/uploads/multipart/init",
                                      {"filename": f"clip-{n}.mp4", "content_type": "video/mp4",
                                       "size": 3 * 1024 * 1024, "duration": 12})
            assert status == 200, f"init {n + 1}: {status} {raw[:300]!r}"


def test_container_signatures():
    """The stub's clips start a container; random bytes (the R2 suites'
    payloads) and a text ffprobe takes for subtitles don't."""
    import random

    import stub_server
    for path in (stub_media.grid()["src"], *(stub_media.refused_media(n) for n in stub_media.REFUSED_MEDIA)):
        assert stub_server.has_container_signature(path.read_bytes()[:16]), path.name
    assert stub_server.has_container_signature(b"\x1a\x45\xdf\xa3" + bytes(12))      # WebM
    rnd = random.Random(7)
    for _ in range(200):
        assert not stub_server.has_container_signature(rnd.randbytes(16))
    assert not stub_server.has_container_signature(b"[00:01.00]one\n[0")


def _r2_upload(api: Api, data: bytes, name: str) -> str:
    """The browser's multipart upload to the stub's moto: its storage key."""
    init = api.json("POST", "/uploads/multipart/init",
                    {"filename": name, "content_type": "video/mp4", "size": len(data), "duration": 12})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    ps = init["part_size"]
    for p in init["parts"]:
        n = p["part_number"]
        req = urllib.request.Request(p["url"], data=data[(n - 1) * ps:n * ps], method="PUT",
                                     headers={"Content-Type": "application/octet-stream"})
        with opener.open(req, timeout=30) as r:
            assert r.status == 200
    api.json("POST", "/uploads/multipart/complete", {"ticket": init["ticket"]})
    return init["storage_key"]


def _post_job(api: Api, key: str, name: str):
    boundary = uuid.uuid4().hex
    fields = {"storage_key": key, "filename": name, "duration": "12", "settings": "{}"}
    body = "".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
                   for k, v in fields.items()) + f"--{boundary}--\r\n"
    return api.call("POST", "/jobs", body.encode(),
                    headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})


def test_r2_stub_takes_bytes_without_a_container_for_a_video(tmp_path):
    """The R2 suites upload random bytes as videos. ffprobe takes some
    for a stream of their own (here, deterministically: LRC subtitles),
    and the backend's header probe then refused them (no_video) — a
    suite going on to Let's go failed at random. The stub probes an
    object without a container signature as unknown (accepted); a real
    clip is still probed, so its refusal stays."""
    with _running_stub(tmp_path, "--r2") as api:
        lrc = b"".join(b"[00:%02d.00]line %d\n" % (i, i) for i in range(40))
        key = _r2_upload(api, lrc, "lrc.mp4")
        status, _, raw = _post_job(api, key, "lrc.mp4")
        assert status == 200, raw[:300]
        silent = stub_media.refused_media("silent.mp4").read_bytes()
        key = _r2_upload(api, silent, "silent.mp4")
        status, _, raw = _post_job(api, key, "silent.mp4")
        assert status == 400 and json.loads(raw)["code"] == "no_audio", raw[:300]


def test_prepare_env_scrubs_billing_keys(tmp_path):
    """A developer's Stripe keys (shell or .env) must not switch billing
    on in the e2e stub."""
    import argparse

    import stub_server
    saved = dict(os.environ)
    try:
        os.environ.update({"STRIPE_SECRET_KEY": "sk_test_dummy",
                           "STRIPE_WEBHOOK_SECRET": "whsec_dummy",
                           "STRIPE_PRICE_PRO": "price_dummy",
                           "CLEO_BILLING_ENFORCE": "1"})
        stub_server._prepare_env(argparse.Namespace(
            web_origin="http://localhost:3501", auth=False), tmp_path)
        assert not [k for k in os.environ if k.startswith("STRIPE_")]
        assert "CLEO_BILLING_ENFORCE" not in os.environ
    finally:
        os.environ.clear()
        os.environ.update(saved)


# ── phase 2 at run time (POST /_test/config) ─────────────────────────


@pytest.fixture
def saved_env():
    """The process environment as it was, back after the test (the
    stub's config writes os.environ itself)."""
    saved = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(saved)


def test_phase2_config_sets_only_the_phase2_switches(saved_env):
    """env: only _PHASE2_ENV's names (never a secret, an auth or billing
    switch), strings or numbers or null (null and "" remove one), the
    owner's entries placeholders only; a refused body changes nothing,
    the rest of it included."""
    import stub_server
    from backend import access, guard, identity
    got = stub_server.phase2_config({"env": {
        "CLEO_ACCESS_GATE": "on", "CLEO_COST_GUARD": "shadow",
        "CLEO_OWNER_EMAILS": "e2e-owner@example.com, boss@team.test",
        "CLEO_BETA_MINUTES": 30}})
    assert (access.gate(), guard.mode(), os.environ["CLEO_BETA_MINUTES"]) == (
        "on", "shadow", "30")
    assert identity.owner_emails() == {"e2e-owner@example.com", "boss@team.test"}
    assert got["env"]["CLEO_ACCESS_GATE"] == "on"
    assert stub_server.phase2_info() == {"access_gate": "on", "cost_guard": "shadow",
                                         "owner_configured": True}
    for bad in ({"env": {"CLEO_ADMIN_TOKEN": "x"}}, {"env": {"CLERK_SECRET_KEY": "x"}},
                {"env": {"CLEO_AUTH_TEST": "1"}}, {"env": {"CLEO_BILLING_ENFORCE": "1"}},
                {"env": {"CLEO_OWNER_EMAILS": "some_one@gmail.com"}},
                {"env": {"CLEO_OWNER_EMAILS": "e2e-owner@example.com,not an address"}},
                {"env": {"CLEO_ACCESS_GATE": ["on"]}}, {"env": ["CLEO_ACCESS_GATE"]},
                {"env": {"CLEO_ACCESS_GATE": "off"}, "beta": [{"email": "a_b@gmail.com"}]},
                {"env": {"CLEO_ACCESS_GATE": "off"}, "clear": ["jobs"]}):
        with pytest.raises(stub_server.ConfigError):
            stub_server.phase2_config(bad)
        assert access.gate() == "on"
    got = stub_server.phase2_config({"env": {"CLEO_ACCESS_GATE": None,
                                             "CLEO_OWNER_EMAILS": ""}})
    assert (access.gate(), identity.owner_emails()) == ("off", frozenset())
    assert "CLEO_ACCESS_GATE" not in got["env"]
    assert stub_server.phase2_config({}) == {
        "cleared": [], "seeded": {"users": 0, "beta": 0, "spend": 0, "failures": 0},
        "env": {"CLEO_BETA_MINUTES": "30", "CLEO_COST_GUARD": "shadow"}}


def test_placeholder_addresses():
    import stub_server
    for ok in ("a@example.com", "a@mail.example.org", "a@team.test", "a@x.invalid",
               "a@box.localhost", "a@corp.example", "A@EXAMPLE.NET."):
        assert stub_server.placeholder_address(ok), ok
    # real domains with local parts no Gmail mailbox can have (an underscore)
    for bad in ("a_b@gmail.com", "a_b@example.com.gmail.com", "a_b@team.testing",
                "example.com", "@example.com", "a@b@example.com", None, 7):
        assert not stub_server.placeholder_address(bad), bad


def test_phase2_seeding_is_what_the_backend_reads(saved_env, capsys):
    """users, beta and spend seeded as the real paths leave them: GET
    /me's minutes and the owner's lists read them back; clear empties
    them again. The log says counts, never an address."""
    import stub_server
    from backend import access, accounts, admin_api
    from backend.auth import User
    from backend.jobs import store
    os.environ["CLEO_AUTH_TEST"] = "1"
    now = time.time()
    got = stub_server.phase2_config({
        "env": {"CLEO_ACCESS_GATE": "on", "CLEO_OWNER_EMAILS": "e2e-owner@example.com"},
        "users": [{"id": "e2e_none", "email": "e2e-none@example.com",
                   "seen_ago_s": 3 * 86400, "created_ago_s": 9 * 86400},
                  {"id": "e2e_beta", "email": "e2e-beta@example.com"}],
        "beta": [{"email": "e2e-beta@example.com", "note": "wave 1",
                  "activated_ago_s": 40 * 86400, "user_id": "e2e_beta",
                  "used_seconds": 600},
                 {"email": "e2e-pending@example.com", "added_ago_s": 2 * 86400},
                 {"email": "e2e-gone@example.com", "removed": True}],
        "spend": [{"owner": "e2e_beta", "usd": 2.5, "ago_s": 60},
                  {"owner": None, "usd": 1.0, "ago_s": 3600, "stage": "render",
                   "railway": 0.25},
                  {"owner": "e2e_beta", "usd": 9.0, "test": True}]})
    assert got["seeded"] == {"users": 2, "beta": 3, "spend": 3, "failures": 0}
    ent = accounts.entitlement("e2e_beta")
    assert ent.source == "beta"
    act = accounts.beta_get("e2e-beta@example.com")["activated_at"]
    assert abs(act - (now - 40 * 86400)) < 60
    minutes = accounts.minutes_summary("e2e_beta", ent)
    assert (minutes["used_seconds"], minutes["remaining_seconds"]) == (600, 17400)
    assert minutes["period_start"] == accounts.iso(accounts.add_months(act, 1))
    report = admin_api.beta_report(time.time())
    assert report["counts"] == {"active": 1, "pending": 1, "expired": 0, "removed": 1}
    row = next(r for r in report["emails"] if r["email"] == "e2e-beta@example.com")
    assert (row["note"], row["month"]["used_seconds"]) == ("wave 1", 600)
    assert access.describe("e2e_none") == {"sources": [], "beta_until": None}
    user = accounts.get_user("e2e_none")
    assert user["email_verified"] is True
    assert abs(user["last_seen_at"] - (now - 3 * 86400)) < 60
    assert abs(user["created_at"] - (now - 9 * 86400)) < 60
    assert store.spend_sum(now - 86400) == pytest.approx(3.5)
    assert admin_api.costs_block(time.time())["last_24h"] == {
        "providers": 12.5, "railway_est": 0.25, "owner": 0.0, "tests": 9.0}
    assert access.is_owner(User(id="e2e_owner", email="e2e-owner@example.com",
                                email_verified=True))
    with pytest.raises(stub_server.ConfigError):
        stub_server.phase2_config({"beta": [{"email": "e2e-x@example.com",
                                             "used_seconds": 60}]})
    # the process's caches go with a change: the breaker's sum, read and
    # kept for a minute, is read again at once
    from backend import guard
    assert guard.breaker_state() == "open"
    stub_server.phase2_config({"spend": [{"owner": None, "usd": 150.0}]})
    assert guard.breaker_state() == "uploads"
    got = stub_server.phase2_config({"clear": ["beta", "spend", "users"]})
    assert got["cleared"] == ["beta", "spend", "users"]
    assert (accounts.beta_list(), accounts.list_users(), store.spend_rows(0, include_tests=True)) \
        == ([], [], [])
    assert accounts._read("SELECT job_id FROM usage") == []
    assert "@" not in capsys.readouterr().out


def test_phase2_failures_are_what_the_owner_sees(saved_env, capsys):
    """failures: the events a failed video leaves, as the owner's videos
    read them (admin_api.failed_report): whose fault, whose video — a
    deleted one's owner from its booking —, by code within 24 hours; the
    accounts count theirs. A cost test's counts nowhere. A body with an
    unknown kind, no code or no account id is refused whole; a reset
    clears them."""
    import stub_server
    from backend import admin_api
    from backend.jobs import store
    got = stub_server.phase2_config({
        "users": [{"id": "e2e_a", "email": "e2e-a@example.com"}],
        "failures": [
            {"owner": "e2e_a", "code": "transcription_unavailable", "ours": True, "ago_s": 60},
            {"owner": "e2e_a", "code": "transcription_unavailable", "ours": True, "ago_s": 3600},
            {"owner": "e2e_a", "code": "unreadable_video", "ago_s": 7200},
            {"owner": None, "code": "render_timeout", "kind": "render", "ago_s": 7300},
            {"owner": "e2e_a", "code": "quota_exceeded", "kind": "refused", "ago_s": 3 * 86400},
            {"owner": "e2e_a", "code": "no_speech", "test": True}]})
    assert got["seeded"]["failures"] == 6
    now = time.time()
    report = admin_api.failed_report(now)
    assert report["counts"]["24h"] == {"total": 4, "ours": 3, "file": 1, "account": 0}
    assert report["counts"]["7d"] == {"total": 5, "ours": 3, "file": 1, "account": 1}
    top = report["groups_24h"][0]
    assert (top["code"], top["kind"], top["fault"], top["count"]) == (
        "transcription_unavailable", "analysis", "ours", 2)
    assert top["last_owner"] == {"id": "e2e_a", "email": "e2e-a@example.com"}
    assert all(f["deleted"] for f in report["failures"])
    assert admin_api.job_counts(["e2e_a"], now)["e2e_a"] == {
        "total": 0, "running": 0, "failed_7d": 4}
    assert store.spend_sum(now - 86400) == 0.0
    for bad in ({"owner": None, "code": "no_speech", "kind": "upload"}, {"owner": None},
                {"owner": None, "code": " "}, {"owner": "not an id", "code": "no_speech"}):
        with pytest.raises(stub_server.ConfigError):
            stub_server.phase2_config({"failures": [bad]})
    assert "@" not in capsys.readouterr().out
    stub_server.phase2_config({"reset": True})
    assert admin_api.failed_report(time.time())["total"] == 0


def test_phase2_reset_is_the_stub_as_it_started(saved_env):
    """reset: every phase 2 setting unset and nothing left of what the
    owner's dashboard counts (accounts and their minutes, the beta list,
    spend, projects, events); the rest of the body comes on top of that.
    Anything but true or false is refused and changes nothing."""
    import stub_server
    from backend import access, accounts, admin_api, guard, identity
    from backend.jobs import store

    def fill() -> None:
        stub_server.phase2_config({
            "env": {"CLEO_ACCESS_GATE": "on", "CLEO_COST_GUARD": "on",
                    "CLEO_BETA_MINUTES": 30,
                    "CLEO_OWNER_EMAILS": "e2e-owner@example.com"},
            "users": [{"id": "e2e_none", "email": "e2e-none@example.com"}],
            "beta": [{"email": "e2e-beta@example.com", "activated_ago_s": 3600,
                      "user_id": "e2e_beta", "used_seconds": 60}],
            "spend": [{"owner": "e2e_beta", "usd": 2.5, "ago_s": 60}]})
        job = store.create(None, {}, owner_id="e2e_beta")
        store.update(job.id, status="processing")
        store.record_event("access_shadow", None, {"code": "no_access"})
        store.record_event("analysis_failed", job.id, {"code": "server_error"})

    def counted() -> dict:
        o = admin_api.overview(time.time())
        return {"beta": o["beta"]["active"], "users": o["users"]["total"],
                "usd": o["costs"]["last_30d"]["providers"],
                "running": o["jobs"]["running"] + o["jobs"]["queued"],
                "failed": o["jobs"]["failed_24h"],
                "refused": o["access"]["shadow_refusals_24h"]}

    fill()
    assert counted() == {"beta": 1, "users": 1, "usd": 2.5, "running": 1,
                         "failed": 1, "refused": 1}
    for bad in ("yes", 1, None, ["beta"]):
        with pytest.raises(stub_server.ConfigError):
            stub_server.phase2_config({"reset": bad})
    assert access.gate() == "on" and counted()["running"] == 1
    assert stub_server.phase2_config({"reset": False})["cleared"] == []
    assert counted()["running"] == 1

    got = stub_server.phase2_config({"reset": True})
    assert (got["env"], got["cleared"]) == ({}, ["beta", "spend", "users"])
    assert (access.gate(), guard.mode(), identity.owner_emails()) == (
        "off", "off", frozenset())
    assert counted() == dict.fromkeys(counted(), 0)
    assert accounts._read("SELECT job_id FROM usage") == []

    # a clean slate first, then the rest of the same body
    fill()
    got = stub_server.phase2_config({
        "reset": True, "env": {"CLEO_ACCESS_GATE": "shadow"},
        "users": [{"id": "e2e_a"}, {"id": "e2e_b"}]})
    assert got["env"] == {"CLEO_ACCESS_GATE": "shadow"}
    assert counted() == {**dict.fromkeys(counted(), 0), "users": 2}


def test_phase2_config_over_http(tmp_path):
    """The stub with test auth, as the closed-beta suites run it: the
    owner's placeholder and the gate set at run time, an approved
    address seeded with used minutes, an account without access, spend
    — GET /me, the owner's admin API and the refusals answer from them;
    a refused body (a real-looking address) changes nothing; a reset
    puts the running stub back to its start; its log carries no
    address."""
    with _running_stub(tmp_path, "--auth") as api:
        assert api.json("GET", "/_test/info")["phase2"] == {
            "access_gate": "off", "cost_guard": "off", "owner_configured": False}
        body = api.json("POST", "/_test/config", {
            "env": {"CLEO_ACCESS_GATE": "on", "CLEO_COST_GUARD": "on",
                    "CLEO_OWNER_EMAILS": "e2e-owner@example.com"},
            "users": [{"id": "e2e_none", "email": "e2e-none@example.com"}],
            "beta": [{"email": "e2e-beta@example.com", "activated_ago_s": 3600,
                      "user_id": "e2e_beta", "used_seconds": 600}],
            "spend": [{"owner": "e2e_beta", "usd": 2.5, "ago_s": 60}]})
        assert body["phase2"]["seeded"] == {"users": 1, "beta": 1, "spend": 1,
                                            "failures": 0}
        assert body["analysis_seconds"] == 0.3            # the old keys stay
        owner = {"X-Test-User": "e2e_owner;email=e2e-owner@example.com"}
        beta = {"X-Test-User": "e2e_beta;email=e2e-beta@example.com"}
        none = {"X-Test-User": "e2e_none;email=e2e-none@example.com"}
        me = api.json("GET", "/me", headers=owner)
        assert (me["admin"], me["access"]["owner"]) == (True, True)
        me = api.json("GET", "/me", headers=beta)
        assert me["access"]["sources"] == ["beta"]
        assert (me["minutes"]["used_seconds"], me["minutes"]["remaining_seconds"]) == (
            600, 17400)
        assert api.json("GET", "/me", headers=none)["access"]["can_process"] is False
        status, _, raw = api.call("POST", "/uploads/presign", {"filename": "a.mp4", "size": 10},
                                  headers=none)
        assert (status, json.loads(raw)["code"]) == (403, "no_access")
        users = {u["id"]: u for u in api.json("GET", "/admin/users", headers=owner)["users"]}
        assert users["e2e_beta"]["usd"]["last_24h"] == 2.5
        assert users["e2e_none"]["access"]["sources"] == []
        overview = api.json("GET", "/admin/overview", headers=owner)
        assert overview["switches"]["access_gate"] == "on"
        assert overview["beta"]["active"] == 1
        status, _, raw = api.call("POST", "/_test/config", {
            "env": {"CLEO_ACCESS_GATE": "off"}, "beta": [{"email": "some_one@gmail.com"}]})
        assert status == 400 and b"placeholder" in raw
        assert api.json("GET", "/_test/info")["phase2"]["access_gate"] == "on"
        api.json("POST", "/_test/config", {"env": {"CLEO_ACCESS_GATE": None},
                                           "clear": ["beta", "spend", "users"]})
        assert api.json("GET", "/_test/info")["phase2"]["access_gate"] == "off"
        # The dashboard's way to approve an address, then the clean slate.
        assert api.json("POST", "/admin/beta", {"emails": ["e2e-beta@example.com"]},
                        headers=owner)["added"] == 1
        job = api.json("POST", "/_test/seed/analyzing", {"owner": "e2e_beta"})["id"]
        assert api.json("GET", "/admin/jobs?view=running", headers=owner)["total"] == 1
        api.json("POST", "/_test/config", {"reset": True})
        assert api.json("GET", "/_test/info")["phase2"] == {
            "access_gate": "off", "cost_guard": "off", "owner_configured": False}
        assert api.call("GET", f"/_test/job/{job}")[0] == 404
        assert api.call("GET", "/admin/beta", headers=owner)[0] == 404
        api.json("POST", "/_test/config",
                 {"env": {"CLEO_OWNER_EMAILS": "e2e-owner@example.com"}})
        assert api.json("GET", "/admin/beta", headers=owner)["emails"] == []
        log = (tmp_path / "stub.log").read_text()
        assert "[stub] phase 2:" in log and "@" not in log


# ── selling at run time (POST /_test/config "selling") ───────────────


@pytest.fixture
def sells(saved_env, monkeypatch):
    """stub_selling.Selling in this process, with test auth; what it puts in
    the place of the server's own is gone after the test."""
    import stub_selling
    for module, name in stub_selling.PATCHED:
        monkeypatch.setattr(module, name, getattr(module, name))
    os.environ["CLEO_AUTH_TEST"] = "1"
    return stub_selling.Selling("http://localhost:3999", "http://localhost:8999")


def _sell(sells, reset: bool = False, **selling) -> dict:
    import stub_server
    return stub_server.apply_config({"reset": reset, "selling": selling}, sells)["selling"]


def _signed_in(user: str) -> dict[str, str]:
    return {"X-Test-User": f"{user};email={user}@example.com"}


def test_selling_on_is_a_deployment_that_may_sell(sells):
    """on: every plan can be ordered, with a live key or a test one; a
    setting taken away closes the sale for the reason the server names; off
    leaves every setting as it was."""
    from backend import accounts, billing, orders
    was = dict(os.environ)
    assert _sell(sells, on=True) == {"on": "live", "sale": None, "customers": {}, "cases": {}}
    assert [orders.sale_problem(p) for p in accounts.PLAN_ORDER] == [None] * 3
    assert accounts.test_mode() is False
    for name, reason in (("CLEO_OPERATOR_PHONE", "operator"), ("RESEND_API_KEY", "mail")):
        assert _sell(sells, on=True, env={name: None})["sale"] == reason
    assert _sell(sells, on=True, env={"CLEO_SALE_PAUSED": 1})["sale"] == "paused"
    _sell(sells, env={"CLEO_SALE_PAUSED": None, "STRIPE_PRICE_PRO": None})
    assert set(billing.prices()) == {"starter", "studio"}
    assert _sell(sells, on="sandbox")["on"] == "sandbox" and accounts.test_mode()
    assert _sell(sells, on=False) == {"on": None, "sale": None, "customers": {}, "cases": {}}
    assert dict(os.environ) == was


@pytest.mark.parametrize("bad", [
    True, {"on": "test"}, {"on": 1}, {"off": True}, {"on": False, "cases": "all"},
    {"on": True, "env": ["CLEO_SALE_PAUSED"]},
    {"on": True, "env": {"CLEO_ACCESS_GATE": "on"}},
    {"on": True, "env": {"RESEND_API_KEY": "re_real"}},
    {"on": True, "env": {"CLEO_CONTRACT_NOTICE_TO": "some_one@gmail.com"}},
    {"on": True, "stripe": {"slow": True}}, {"on": True, "stripe": {"down": "yes"}},
    {"on": True, "stripe": {"refuse": {"/v1/refunds": "500"}}},
    {"on": True, "mail": {"refuse": [422]}}, {"on": True, "clerk": {"down": 1}},
    {"on": True, "customers": [{"id": "lena", "state": "happy"}]},
    {"on": True, "customers": [{"id": "lena", "state": "active", "plan": "gold"}]},
    {"on": True, "customers": [{"id": "lena", "state": "active", "days": 28}]},
    {"on": True, "customers": [{"id": "lena", "state": "open", "days": 1}]},
    {"on": True, "customers": [{"id": "lena", "state": "asking", "plan": "studio"}]},
    {"on": True, "customers": [{"id": "a@b", "state": "active"}]},
    {"on": True, "customers": [{"id": "lena", "state": "active"},
                               {"id": "lena", "state": "open"}]},
    {"on": True, "cases": ["late", "early"]}])
def test_selling_refuses_what_it_does_not_know(sells, bad):
    """Checked whole first: nothing of a refused body is applied, the closed
    beta's part of it neither."""
    import stub_server
    from backend import access, billing
    with pytest.raises(stub_server.ConfigError):
        stub_server.apply_config({"env": {"CLEO_ACCESS_GATE": "on"}, "selling": bad}, sells)
    assert not billing.enabled() and access.gate() == "off"


def test_selling_needs_accounts(sells):
    import stub_server
    del os.environ["CLEO_AUTH_TEST"]
    with pytest.raises(stub_server.ConfigError, match="--auth"):
        _sell(sells, on=True)
    with pytest.raises(stub_server.ConfigError, match='"on": true'):
        _sell(sells, cases=["late"])


def test_a_look_waits_for_what_comes_after_the_answer(sells):
    """The server answers first and sends mails and tells Stripe then: who
    asks for the mails or the books must not be faster than that."""
    from starlette.background import BackgroundTask
    for look in (sells.mails, lambda: sells.books("nobody"), sells.hear, sells.reset):
        sent: list[bool] = []

        def late() -> None:
            time.sleep(0.2)
            sent.append(True)
        task = BackgroundTask(late)
        threading.Thread(target=lambda t=task: asyncio.run(t())).start()
        look()
        assert sent


# state → (the open order's state, the contract's status, orders that can be
# withdrawn, the plan it may use, minutes left: "carried" with what was used
# beyond the seven days of the old plan)
SEEN = {
    "open": ("open", None, 0, None, None),
    "paid": ("paid", "active", 1, None, None),
    "active": (None, "active", 1, "pro", 176),
    "ending": (None, "ending", 0, "pro", 176),
    "unpaid": (None, "unpaid", 0, "pro", 176),
    "smaller": (None, "active", 2, "pro", 176),
    "asking": ("open", "active", 1, "pro", 176),
    "changed": (None, "active", 2, "studio", "carried"),
    "credited": (None, "active", 1, "pro", 176),
    "withdrawn": (None, None, 0, None, None),
    "former": (None, None, 0, None, None),
    "bounced": (None, "active", 1, "pro", 240),
}


def test_customers_in_every_state(sells, client, capsys):
    """What GET /me says of each, the page of a change where one is blocked,
    and the money at Stripe."""
    import stub_selling
    from backend import accounts, contract_math, contracts, plan_change
    from fastapi import HTTPException
    got = _sell(sells, on=True, customers=[
        {"id": f"e2e_{state}", "state": state} for state in stub_selling.STATES])

    def month_of(user: str) -> int:     # 28 to 31 days: when the test runs
        first = contracts.orders_of(user)[-1]["ordered_at"]
        return contract_math.month_days(first, accounts.add_months(first, 1))

    carried = 64 - contract_math.fair_minutes(240, 7, month_of("e2e_changed"))
    assert set(SEEN) == set(stub_selling.STATES)
    for state, (order, status, withdraw, plan, minutes) in SEEN.items():
        minutes = 630 - carried if minutes == "carried" else minutes
        me = client.get("/me", headers=_signed_in(f"e2e_{state}")).json()
        contract = me["contract"] or {"withdraw": []}
        assert ((me["order"] or {}).get("state"), contract.get("status"),
                len(contract["withdraw"]), sells.books(f"e2e_{state}")["plan"],
                me["minutes"] and me["minutes"]["remaining"]) == (
            order, status, withdraw, plan, minutes), state
        assert me["legal_buttons"] is True
        newest = sells.books(f"e2e_{state}")["orders"][0]
        assert newest["id"] == got["customers"][f"e2e_{state}"], state
    for state, reason in (("ending", "ending"), ("unpaid", "unpaid"), ("asking", "pending"),
                          ("paid", "waiting"), ("credited", "credited")):
        with pytest.raises(HTTPException) as e:
            plan_change.page(sells._account(f"e2e_{state}", f"e2e_{state}@example.com"), "studio")
        assert e.value.detail["reason"] == reason
    kept = contract_math.share_cents(2999, 3, month_of("e2e_withdrawn"))
    assert sells.books("e2e_withdrawn")["stripe"] == [{
        "status": "canceled", "ends_at": None, "plan": "pro", "paid": 2999, "back": 2999 - kept}]
    # Too late to withdraw, and the right to for the last time.
    _sell(sells, customers=[{"id": "e2e_old", "state": "active", "days": 20},
                            {"id": "e2e_new", "state": "active", "days": 14, "plan": "studio"}])
    assert client.get("/me", headers=_signed_in("e2e_old")).json()["contract"]["withdraw"] == []
    me = client.get("/me", headers=_signed_in("e2e_new")).json()
    assert (me["contract"]["plan"], len(me["contract"]["withdraw"])) == ("studio", 1)
    assert "@" not in capsys.readouterr().out


def test_a_mail_that_comes_back_and_a_key_that_may_only_send(sells, client):
    os.environ["CLEO_OWNER_EMAILS"] = "e2e-owner@example.com"
    owner = {"X-Test-User": "e2e_owner;email=e2e-owner@example.com"}
    _sell(sells, on=True, customers=[{"id": "e2e_bounced", "state": "bounced"}],
          mail={"only_sends": True})
    [row] = client.get("/admin/contracts", headers=owner).json()["cases"]
    assert (row["needs"], row["why"]) == ("mail_failed", "bounced")

    def hints():
        return client.get("/admin/overview", headers=owner).json()["sale"]["hints"]
    assert hints() == ["mail_read"]
    _sell(sells, mail={"only_sends": False})
    assert hints() == []


def test_stripes_word_gets_lost(sells, client):
    """Paid while nothing of it reaches us: the server only finds out when it
    asks (GET /me does)."""
    from backend import orders
    _sell(sells, on=True, customers=[{"id": "e2e_a", "state": "open"}],
          stripe={"unheard": True})
    session = orders.contracts.orders_of("e2e_a")[0]["checkout_session"]
    sells._pay(session)
    assert sells.books("e2e_a")["orders"][0]["state"] == "open"
    me = client.get("/me", headers=_signed_in("e2e_a")).json()
    assert (me["plan"], me["order"]) == ("pro", None)
    _sell(sells, reset=True, on=True)
    assert not sells.stripe.unheard


def test_a_month_goes_by(sells, client):
    """Whoever goes on is charged and has new minutes, a booked smaller plan
    has begun, a cancelled one is over; with the reset it is today again."""
    import stub_server
    _sell(sells, on=True, customers=[
        {"id": "e2e_a", "state": "active"}, {"id": "e2e_b", "state": "smaller"},
        {"id": "e2e_c", "state": "ending"}])
    today = time.time()
    sells.later(31)
    assert time.time() - today >= 31 * 86400
    paid = {"e2e_a": 2 * 2999, "e2e_b": 2999 + 1199, "e2e_c": 2999}
    for user, (plan, minutes) in {"e2e_a": ("pro", 240), "e2e_b": ("starter", 90),
                                  "e2e_c": (None, None)}.items():
        books = sells.books(user)
        assert (books["plan"], [s["paid"] for s in books["stripe"]]) == (plan, [paid[user]]), user
        me = client.get("/me", headers=_signed_in(user)).json()
        assert (me["minutes"] and me["minutes"]["remaining"]) == minutes, user
        assert (me["contract"] and me["contract"]["plan"]) == plan, user
    assert sells.books("e2e_c")["stripe"][0]["status"] == "canceled"
    stub_server.apply_config({"reset": True}, sells)
    assert time.time() - today < 86400


def test_a_case_of_every_kind(sells, client):
    """The owner's list with one row of each, with the buttons it has; asked
    for again it stays as it is."""
    from backend import declarations
    os.environ["CLEO_OWNER_EMAILS"] = "e2e-owner@example.com"
    cases = _sell(sells, on=True, cases="all")["cases"]
    owner = {"X-Test-User": "e2e_owner;email=e2e-owner@example.com"}
    rows = client.get("/admin/contracts", headers=owner).json()["cases"]
    assert {r["needs"]: r["id"] for r in rows} == cases
    assert len(rows) == len(declarations.NEEDS) == len(cases)
    assert {r["needs"]: r["actions"][0] for r in rows if len(r["actions"]) > 1} == {
        **dict.fromkeys(("signed_out", "late", "after_change", "several", "no_contract"),
                        "withdraw_now"),
        **dict.fromkeys(("extraordinary", "foreign_refund", "dispute_lost",
                         "sign_in_gone"), "end_now"),
        **dict.fromkeys(("refund_failed", "stripe_failed", "mail_failed", "not_unlocked",
                         "invoice_open"), "retry"), "change_withdrawn": "undo_change",
        "similar": "assign"}
    similar = next(r for r in rows if r["needs"] == "similar")
    assert [o["buyer"]["name"] for o in similar["orders"]] == ["Mia Muster"]
    several = next(r for r in rows if r["needs"] == "several")
    assert len({o["user_id"] for o in several["orders"]}) == 2
    assert _sell(sells, cases=["late", "price_wrong"])["cases"] == {
        k: cases[k] for k in ("late", "price_wrong")}
    # Everything works again: what failed goes through at the second try.
    for kind in ("refund_failed", "stripe_failed", "mail_failed", "not_unlocked",
                 "invoice_open"):
        r = client.post("/admin/contracts/act", headers=owner,
                        json={"id": cases[kind], "action": "retry"})
        assert r.status_code == 200 and r.json()["handled_at"], (kind, r.text)
    assert sells.books("case_mail_failed")["plan"] == "pro"
    # And the plan of somebody who can't sign in any more ends.
    r = client.post("/admin/contracts/act", headers=owner,
                    json={"id": cases["sign_in_gone"], "action": "end_now"})
    assert r.status_code == 200 and r.json()["handled_at"], r.text
    assert sells.books("case_sign_in_gone")["stripe"][0]["status"] == "canceled"


def test_a_sign_in_that_is_back(sells, client):
    """Clerk is asked once more first."""
    os.environ["CLEO_OWNER_EMAILS"] = "e2e-owner@example.com"
    owner = {"X-Test-User": "e2e_owner;email=e2e-owner@example.com"}
    case = _sell(sells, on=True, cases=["sign_in_gone"])["cases"]["sign_in_gone"]
    # (Whoever is signed in is known from the first request on.)
    assert len(client.get("/admin/contracts", headers=owner).json()["cases"]) == 1

    def end() -> tuple[int, str | None]:
        r = client.post("/admin/contracts/act", headers=owner,
                        json={"id": case, "action": "end_now"})
        return r.status_code, r.json().get("code")

    _sell(sells, clerk={"down": True})
    assert end() == (502, "clerk_unavailable")
    _sell(sells, clerk={"down": False, "back": True})
    assert end() == (409, "sign_in_back")
    assert sells.books("case_sign_in_gone")["stripe"][0]["status"] == "active"
    assert client.get("/admin/contracts", headers=owner).json()["cases"] == []


def test_an_account_is_deleted(sells, client):
    """Clerk is asked about accounts with ids like its own and answers,
    unless it is told not to."""
    import stub_server
    from backend import accounts
    os.environ["CLEO_OWNER_EMAILS"] = "e2e-owner@example.com"
    owner = {"X-Test-User": "e2e_owner;email=e2e-owner@example.com"}
    _sell(sells, on=True, clerk={"down": True}, customers=[
        {"id": user, "state": "active"} for user in ("user_e2e", "e2e_a")])

    def delete(user: str) -> tuple[int, str | None]:
        r = client.post("/admin/accounts/delete", headers=owner,
                        json={"user_id": user, "confirm": True})
        return r.status_code, r.json().get("code")

    assert delete("user_e2e") == (502, "clerk_unavailable")
    _sell(sells, clerk={"down": False})
    assert delete("user_e2e") == (200, None)
    assert accounts.get_user("user_e2e") is None
    assert sells.books("user_e2e")["stripe"][0]["status"] == "canceled"
    assert delete("e2e_a") == (200, None)
    # Gone is gone, until the stub starts afresh.
    lena = {"X-Test-User": "e2e_a;email=e2e-a@example.com"}
    r = client.get("/me", headers=lena)
    assert (r.status_code, r.json()["code"]) == (401, "account_deleted")
    stub_server.apply_config({"reset": True}, sells)
    assert client.get("/me", headers=lena).status_code == 200


def test_an_account_is_deleted_while_nothing_is_sold(sells, client):
    import stub_server
    from backend import accounts
    headers = {"X-Test-User": "user_e2e;email=e2e@example.com"}
    assert client.get("/me", headers=headers).status_code == 200

    def delete() -> tuple[int, dict]:
        r = client.post("/me/delete", headers=headers, json={"confirm": True})
        return r.status_code, r.json()

    stub_server.apply_config({"selling": {"clerk": {"down": True}}}, sells)
    status, body = delete()
    assert (status, body["code"]) == (502, "clerk_unavailable")
    # Begun, and Clerk falls silent: the loop ends it.
    stub_server.apply_config({"selling": {"clerk": {
        "down": False, "keeps": True}}}, sells)
    assert delete() == (200, {"done": False})
    assert accounts.get_user("user_e2e") is not None
    stub_server.apply_config({"selling": {"clerk": {"keeps": False}}}, sells)
    sells.loop(3600)
    assert accounts.get_user("user_e2e") is None


def test_selling_reset_is_the_stub_as_it_started(sells):
    import stub_server
    from backend import accounts, billing, contracts
    was = dict(os.environ)
    _sell(sells, on=True, stripe={"needs_approval": True}, mail={"refuse": [422, "x"]},
          clerk={"down": True},
          customers=[{"id": "e2e_a", "state": "changed"}, {"id": "e2e_b", "state": "paid"}],
          cases=["charged_after_end"])
    contracts.credit_add("e2e_a", 60, period="now", reason="x", created_by="stub")
    stub_server.apply_config({"reset": True}, sells)
    assert dict(os.environ) == was and not billing.enabled()
    for table in (*contracts.COLUMNS, "subscriptions", "billing_events", "users", "usage"):
        assert accounts._read(f"SELECT COUNT(*) AS n FROM {table}")[0]["n"] == 0, table
    assert not (sells.stripe.subs or sells.stripe.calls or sells.mails()
                or sells.clerk_down)
    # The same accounts can order again.
    _sell(sells, on=True, customers=[{"id": "e2e_a", "state": "active"}])
    assert sells.books("e2e_a")["stripe"][0]["paid"] == 2999


def test_selling_over_http(tmp_path):
    """The stub as the browser suites run it: ordered, paid on its page in
    Stripe's place, the contract mail, the plan, a bigger one the bank asks
    about, the portal, the mail service down for a while; then the clean
    slate. Its log carries no address."""
    with _running_stub(tmp_path, "--auth") as api:
        lena = _signed_in("e2e_lena")
        mail = "e2e_lena@example.com"

        def click(page: str, to: str, plan: str) -> dict:
            p = api.json("GET", f"{page}?plan={plan}", headers=lena)
            return api.json("POST", to, {
                "plan": plan, "version": p["version"], "token": uuid.uuid4().hex,
                "ticks": {t["key"]: True for t in p["ticks"]}}, headers=lena)

        def me() -> dict:
            return api.json("GET", "/me", headers=lena)

        assert api.json("GET", "/_test/info")["selling"] == {"on": None, "sale": None}
        assert api.call("GET", "/billing/order?plan=pro", headers=lena)[0] == 404
        api.json("POST", "/_test/config", {"selling": {"on": True}})
        config = api.json("GET", "/billing/config")
        assert config["enabled"] and config["sale"] == {"open": True, "reason": None}

        # The page changes while it is open: read again, nothing ordered.
        old = api.json("GET", "/billing/order?plan=pro", headers=lena)
        api.json("POST", "/_test/config", {"selling": {
            "env": {"CLEO_OPERATOR_HOURS": "Mo bis Do 9 bis 11 Uhr"}}})
        status, _, raw = api.call("POST", "/billing/orders", {
            "plan": "pro", "version": old["version"], "token": uuid.uuid4().hex,
            "ticks": {t["key"]: True for t in old["ticks"]}}, headers=lena)
        assert status == 409 and b"texts_changed" in raw and me()["order"] is None

        # Paying: refused, the bank asks and hears no, then yes.
        pay = click("/billing/order", "/billing/orders", "pro")["url"]
        assert pay.startswith(f"{api.base.replace('127.0.0.1', 'localhost')}/_test/stripe/pay/")
        page = api.call("GET", urllib.parse.urlsplit(pay).path)[2].decode()
        assert "29.99 EUR" in page and mail in page
        assert "http://localhost:3999/pricing/order/pro" in page
        [received] = api.json("GET", f"/_test/mails?to={mail}")
        assert pay in received["text"] and pay in received["html"]
        assert "declined" in api.press(pay, "refused")[2]
        assert "is this you" in api.press(pay, "bank", email=mail)[2]
        assert "unable to authenticate" in api.press(pay, "unproven")[2]
        assert me()["order"]["state"] == "open"
        assert api.press(pay, "pay", email=mail, name="Lena Beispiel")[:2] == (
            303, "http://localhost:3999/app/account?billing=success")
        assert "over" in api.press(pay, "pay")[2]
        assert (me()["order"], me()["contract"]["name"], me()["minutes"]["limit"]) == (
            None, "Lena Beispiel", 240)
        contract = api.json("GET", f"/_test/mails?to={mail}")[1]
        assert [a["name"] for a in contract["attachments"]] and contract["attachments"][0]["sha256"]

        # A bigger plan the bank asks about.
        api.json("POST", "/_test/config", {"selling": {"stripe": {"needs_approval": True}}})
        bank = click("/billing/change", "/billing/change", "studio")["url"]
        assert "/_test/stripe/invoice/" in bank
        assert "Not approved" in api.press(bank, "unproven")[2]
        assert me()["contract"]["plan"] == "pro"
        assert "Invoice paid" in api.press(bank, "approve")[2]
        assert me()["contract"]["plan"] == "studio"

        # The portal: cancelled there, taken back there.
        portal = api.json("GET", "/billing/portal", headers=lena)["url"]
        page = api.call("GET", urllib.parse.urlsplit(portal).path)[2].decode()
        sub = page.split('name="sub" value="')[1].split('"')[0]
        api.press(portal, "cancel", sub=sub)
        assert me()["contract"]["status"] == "ending"
        api.press(portal, "keep", sub=sub)
        assert me()["contract"]["status"] == "active"

        # Paid while the mail service is down: the plan starts with the mail.
        api.json("POST", "/_test/config", {"selling": {
            "mail": {"down": True}, "customers": [{"id": "e2e_paid", "state": "paid"}]}})
        paid = _signed_in("e2e_paid")
        assert api.json("GET", "/me", headers=paid)["order"]["mail"] == "queued"
        api.json("POST", "/_test/loop", {"ahead_s": 60})
        assert api.json("GET", "/me", headers=paid)["order"]["state"] == "paid"
        api.json("POST", "/_test/config", {"selling": {"mail": {"down": False}}})
        assert api.json("POST", "/_test/loop", {"ahead_s": 120})["done"]["mailer"] == 1
        assert api.json("GET", "/_test/customer/e2e_paid")["plan"] == "pro"

        status, _, raw = api.call("POST", "/_test/config", {"selling": {"cases": ["never"]}})
        assert status == 400 and b"selling.cases" in raw

        # A test key: only its testers may order.
        api.json("POST", "/_test/config", {"reset": True, "selling": {
            "on": "sandbox", "env": {"CLEO_BILLING_TESTERS": "e2e_lena"}}})
        assert api.call("GET", "/billing/order?plan=pro", headers=paid)[0] == 403
        assert click("/billing/order", "/billing/orders", "pro")["order"]["state"] == "open"

        api.json("POST", "/_test/config", {"reset": True})
        assert api.json("GET", "/_test/info")["selling"] == {"on": None, "sale": None}
        assert api.json("GET", "/_test/mails") == []
        assert "contract" not in me()
        log = (tmp_path / "stub.log").read_text()
        assert "webhook checkout.session.completed" in log and "@" not in log
