"""The e2e stub backend (stub_server.py) starts and serves its seeds.

The stub wraps backend internals (the analysis worker's analyze_only,
pipeline.render_to_keys, the preview rebuild, the proxy route), so a
backend change can break it without any change under web/ — whose CI
runs the browser suites against it. This runs it for real, as those
suites do: a subprocess on a free port, anonymous mode, local media.
Needs ffmpeg (the grid clip); not espeak-ng.
"""
from __future__ import annotations

import contextlib
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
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


def test_a_review_without_a_first_preview_builds_it_on_demand(stub):
    """first_preview false: analysed like CLEO_PROXY_VIDEO=1 does — no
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
    # the editor plays the proxy: no first preview, as CLEO_PROXY_VIDEO=1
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
