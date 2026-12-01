"""UX3: a video without a sound track is refused by POST /jobs (400
no_audio) before the upload is claimed or charged — 0 minutes, no job,
the upload deleted. Unknown (the probe can't read the streams) is
accepted: only a clear "no audio stream" refuses."""
from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path

import pytest

import backend.main as M
from backend import accounts, storage
from backend.jobs import store
from conftest import add_sub

FFMPEG = shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(
    not FFMPEG or not shutil.which("ffprobe"),
    reason="ffmpeg/ffprobe not installed")

KEY = "uploads/user_a/00112233445566778899aabbccddeeff.mp4"


def _clip(path: Path, audio: bool, video: bool = True,
          seconds: float = 4.0) -> Path:
    """A test clip (4 s: over the 3-second minimum, UX5)."""
    args = [FFMPEG, "-y", "-v", "error"]
    if video:
        args += ["-f", "lavfi", "-i",
                 f"testsrc=size=64x64:rate=10:duration={seconds}"]
    if audio:
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
                 "-c:a", "aac", "-shortest"]
    if video:
        args += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    subprocess.run([*args, str(path)], check=True)
    return path


def _usage_rows():
    return accounts._read("SELECT * FROM usage")


# ── the probes ───────────────────────────────────────────────────────


@pytest.mark.parametrize("streams,verdict", [
    ([{"codec_type": "video"}, {"codec_type": "audio"}], True),
    ([{"codec_type": "audio"}], True),
    ([{"codec_type": "video"}], False),
    ([{"codec_type": "video"}, {"codec_type": "data"}], False),
    ([], None),
    (None, None),
    ("junk", None),
])
def test_audio_verdict(streams, verdict):
    assert M._audio_verdict(streams) is verdict


@needs_ffmpeg
def test_probes_tell_sound_from_silence(tmp_path):
    with_audio = _clip(tmp_path / "talk.mp4", audio=True)
    silent = _clip(tmp_path / "screen.mp4", audio=False)
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"not a video")
    assert M._probe_audio(str(with_audio)) is True
    assert M._probe_audio(str(silent)) is False
    assert M._probe_audio(str(junk)) is None
    # The remote probe is one ffprobe run for length + streams (ffprobe
    # reads a local path like a URL).
    seconds, has_audio, has_video = M._probe_remote(str(silent))
    assert seconds == pytest.approx(4.0, abs=0.2) and has_audio is False
    assert has_video is True
    seconds, has_audio, has_video = M._probe_remote(str(with_audio))
    assert seconds == pytest.approx(4.0, abs=0.2) and has_audio is True
    assert M._probe_remote(str(junk)) == (None, None, None)
    # UX5: an audio file has no picture (no_video).
    song = _clip(tmp_path / "song.m4a", audio=True, video=False)
    assert M._probe_streams(str(song)) == (True, False)
    assert M._probe_remote(str(song))[1:] == (True, False)


@pytest.mark.parametrize("streams,verdict", [
    ([{"codec_type": "video"}, {"codec_type": "audio"}], True),
    ([{"codec_type": "audio"}], False),
    # An mp3's cover art is a "video" stream: still an audio file.
    ([{"codec_type": "audio"},
      {"codec_type": "video", "disposition": {"attached_pic": 1}}], False),
    ([{"codec_type": "video", "disposition": {"attached_pic": 0}}], True),
    ([], None),
    (None, None),
])
def test_video_verdict(streams, verdict):
    assert M._video_verdict(streams) is verdict


# ── POST /jobs, body upload ──────────────────────────────────────────


def _upload_body(client, headers, data: bytes):
    return client.post("/jobs", headers=headers,
                       data={"settings": "{}", "filename": "v.mp4"},
                       files={"file": ("v.mp4", data, "video/mp4")})


def _uploads_left() -> list[Path]:
    d = Path(M._WORK_ROOT) / "uploads"
    return [p for p in d.iterdir()] if d.exists() else []


@needs_ffmpeg
def test_body_upload_without_sound_is_refused_before_the_charge(
        client, enforce, bearer, tmp_path, clean_state, no_r2):
    add_sub(plan="pro", period_start=time.time() - 60)
    silent = _clip(tmp_path / "screen.mp4", audio=False).read_bytes()
    r = _upload_body(client, bearer(), silent)
    assert r.status_code == 400
    assert r.json() == {"detail": "no_audio", "code": "no_audio", "params": {}}
    assert store.list_all() == [] and clean_state == []   # no job, no analysis
    assert _usage_rows() == []                             # 0 minutes
    assert _uploads_left() == []                           # upload deleted
    # The same video with sound goes through and is charged.
    talk = _clip(tmp_path / "talk.mp4", audio=True).read_bytes()
    r = _upload_body(client, bearer(), talk)
    assert r.status_code == 200, r.text
    assert len(_usage_rows()) == 1


@needs_ffmpeg
def test_body_upload_without_sound_refused_with_billing_off(
        client, tmp_path, clean_state, no_r2):
    silent = _clip(tmp_path / "screen.mp4", audio=False).read_bytes()
    r = _upload_body(client, {}, silent)
    assert (r.status_code, r.json()) == (400, {"detail": "no_audio", "code": "no_audio", "params": {}})
    assert store.list_all() == [] and clean_state == []


@needs_ffmpeg
def test_audio_file_and_short_clip_are_refused_before_the_charge(
        client, enforce, bearer, tmp_path, clean_state, no_r2):
    """UX5 (§1.7 rows 2 and 4): an audio file (400 no_video) and a clip
    under CLEO_MIN_SECONDS (400 video_too_short {min_seconds}) — no job,
    0 minutes, the upload deleted."""
    add_sub(plan="pro", period_start=time.time() - 60)
    song = _clip(tmp_path / "song.m4a", audio=True, video=False).read_bytes()
    r = _upload_body(client, bearer(), song)
    assert (r.status_code, r.json()) == (
        400, {"detail": "no_video", "code": "no_video", "params": {}})
    short = _clip(tmp_path / "short.mp4", audio=True, seconds=1.5).read_bytes()
    r = _upload_body(client, bearer(), short)
    assert (r.status_code, r.json()) == (
        400, {"detail": "video_too_short", "min_seconds": 3,
              "code": "video_too_short", "params": {"min_seconds": 3}})
    assert store.list_all() == [] and clean_state == []
    assert _usage_rows() == []
    assert _uploads_left() == []


def test_r2_audio_file_is_refused(client, r2_upload, clean_state):
    r2_upload.update(has_audio=True, has_video=False)
    r = _post_key(client, {})
    assert (r.status_code, r.json()["code"]) == (400, "no_video")
    assert store.find_by_key(KEY) is None and storage.head(KEY) is None


def test_r2_short_clip_is_refused(client, r2, r2_upload, clean_state,
                                  monkeypatch):
    r2_upload.update(has_audio=True, seconds=2.0)
    r = _post_key(client, {})
    assert (r.status_code, r.json()["params"]) == (400, {"min_seconds": 3})
    # CLEO_MIN_SECONDS=0 turns the check off.
    monkeypatch.setenv("CLEO_MIN_SECONDS", "0")
    r2.put_object(Bucket=storage.bucket(), Key=KEY, Body=b"v" * 10)
    assert _post_key(client, {}).status_code == 200


def test_unreadable_body_upload_is_still_accepted(client, clean_state,
                                                  monkeypatch, no_r2):
    """The probe can't tell (junk, an exotic container): accepted — the
    analysis decides (and refunds a no-audio failure, test_no_speech)."""
    monkeypatch.setattr(M, "_probe_duration", lambda p: 10.0)
    r = _upload_body(client, {}, b"x" * 100)
    assert r.status_code == 200, r.text
    assert len(clean_state) == 1


# ── POST /jobs, upload in R2 (the browser's resumable upload) ────────


@pytest.fixture
def r2_upload(r2, monkeypatch):
    r2.put_object(Bucket=storage.bucket(), Key=KEY, Body=b"v" * 10)
    verdict = {"has_audio": False, "seconds": 60.0, "probes": 0}

    def probe(url):
        verdict["probes"] += 1
        return verdict["seconds"], verdict["has_audio"], verdict.get("has_video")
    monkeypatch.setattr(M, "_probe_remote", probe)
    return verdict


def _post_key(client, headers):
    return client.post("/jobs", headers=headers,
                       data={"settings": "{}", "storage_key": KEY})


def test_r2_upload_without_sound_is_refused_before_the_charge(
        client, enforce, bearer, r2_upload, clean_state):
    add_sub(plan="pro", period_start=time.time() - 60)
    r = _post_key(client, bearer())
    assert (r.status_code, r.json()) == (400, {"detail": "no_audio", "code": "no_audio", "params": {}})
    assert r2_upload["probes"] == 1
    assert store.list_all() == [] and clean_state == []
    assert store.find_by_key(KEY) is None                  # never claimed
    assert _usage_rows() == []                             # 0 minutes
    assert storage.head(KEY) is None                       # upload deleted


@pytest.mark.parametrize("has_audio", [True, None])
def test_r2_upload_with_sound_or_unknown_is_accepted(
        client, enforce, bearer, r2_upload, clean_state, has_audio):
    add_sub(plan="pro", period_start=time.time() - 60)
    r2_upload["has_audio"] = has_audio
    r = _post_key(client, bearer())
    assert r.status_code == 200, r.text
    assert accounts.get_usage(r.json()["job_id"])["seconds_billed"] == 60


# ── a file that is no video at all (launch audit 2026-11-30, #18) ────
# What ffprobe 6.1 printed (-v error) over a presigned URL, measured
# against a server that fails or cuts the ranged GETs (the seek to an
# MP4's moov atom at the end) — "URL" stands for the presigned URL.
_NO_FORMAT = "URL: Invalid data found when processing input"
_MOOV_UNREAD = ("[mov,mp4,m4a,3gp,3g2,mj2 @ 0x56135fed9980] moov atom not "
                "found\nURL: Invalid data found when processing input")


@pytest.mark.parametrize("stderr,certain", [
    # a PDF, a text, random bytes: no format matches the first bytes
    (_NO_FORMAT, True),
    (_NO_FORMAT + "\n", True),
    # a valid MP4 whose moov at the end couldn't be fetched (a 500 / 403
    # / dropped ranged GET) — and a cut-off MP4: the demuxer speaks
    (_MOOV_UNREAD, False),
    # the network at offset 0
    ("URL: Server returned 5XX Server Error reply", False),
    ("URL: Server returned 403 Forbidden (access denied)", False),
    ("URL: End of file", False),
    ("[http @ 0x55d1] Stream ends prematurely at 100, should be 650104\n"
     "URL: Input/output error", False),
    ("[http @ 0x55d1] Stream ends prematurely at 0, should be 650104\n"
     + _NO_FORMAT, False),
    ("", False),
    (None, False),
])
def test_only_no_format_at_all_is_proof(stderr, certain):
    assert M._no_media(stderr) is certain


def _ffprobe_answers(monkeypatch, *answers):
    """subprocess.run of the probe: (returncode, stdout, stderr) per call."""
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        rc, out, err = answers[min(len(calls), len(answers)) - 1]
        return subprocess.CompletedProcess(cmd, rc, out, err)
    monkeypatch.setattr(M.subprocess, "run", run)
    return calls


def test_the_remote_probe_says_unreadable_only_twice_in_a_row(monkeypatch):
    calls = _ffprobe_answers(monkeypatch, (1, "", _NO_FORMAT))
    probed = M._probe_remote("https://r2/x?sig")
    assert tuple(probed) == (None, None, None) and probed.unreadable is True
    assert len(calls) == 2
    # a one-off: the second run reads it
    ok = '{"format": {"duration": "6.0"}, "streams": [{"codec_type": "video"}, {"codec_type": "audio"}]}'
    calls = _ffprobe_answers(monkeypatch, (1, "", _NO_FORMAT), (0, ok, ""))
    probed = M._probe_remote("https://r2/x?sig")
    assert tuple(probed) == (6.0, True, True) and probed.unreadable is False
    # the moov at the end not fetched: unknown, never "unreadable"
    calls = _ffprobe_answers(monkeypatch, (1, "", _MOOV_UNREAD))
    probed = M._probe_remote("https://r2/x?sig")
    assert tuple(probed) == (None, None, None) and probed.unreadable is False
    assert len(calls) == 1


@needs_ffmpeg
def test_the_real_ffprobe_on_a_pdf_and_a_video(tmp_path):
    """ffprobe itself: a PDF's bytes (no file name extension, as nothing
    but the bytes may decide) are no media for certain; a clip reads."""
    pdf = tmp_path / "upload"
    pdf.write_bytes(b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n"
                    b"trailer << >>\n%%EOF\n")
    probed = M._probe_remote(str(pdf))
    assert tuple(probed) == (None, None, None) and probed.unreadable is True
    clip = _clip(tmp_path / "talk.mp4", audio=True)
    probed = M._probe_remote(str(clip))
    assert probed.unreadable is False and probed[1:] == (True, True)


def test_r2_upload_that_is_no_video_is_refused_before_a_job(
        client, r2_upload, clean_state, monkeypatch):
    """400 unreadable_video at once, the upload deleted — not three
    minutes of "processing" and two retries for the same answer."""
    monkeypatch.setattr(M, "_probe_remote", lambda url: M._Probed(
        (None, None, None), unreadable=True))
    r = _post_key(client, {})
    assert (r.status_code, r.json()) == (400, {
        "detail": "unreadable_video", "code": "unreadable_video",
        "params": {}})
    assert store.list_all() == [] and clean_state == []
    assert store.find_by_key(KEY) is None and storage.head(KEY) is None


def test_unreadable_refusal_off_for_the_e2e_stub(
        client, r2_upload, clean_state, monkeypatch):
    """CLEO_REFUSE_UNREADABLE_UPLOADS=0 (the e2e stub: its suites upload
    random bytes as videos) takes such an upload as before; on by default."""
    monkeypatch.setattr(M, "_probe_remote", lambda url: M._Probed(
        (None, None, None), unreadable=True))
    monkeypatch.setenv("CLEO_REFUSE_UNREADABLE_UPLOADS", "0")
    r = _post_key(client, {})
    assert r.status_code == 200, r.text
    monkeypatch.delenv("CLEO_REFUSE_UNREADABLE_UPLOADS")
    assert M._refuse_unreadable() is True


def test_r2_upload_the_probe_couldnt_read_goes_on_unprobed(
        client, r2, r2_upload, monkeypatch):
    """Nothing read, nothing certain (a network fault, a cut-off MP4):
    accepted as before, marked "unprobed" for the worker — which then
    doesn't retry an ffmpeg failure that calls it invalid data
    (backend/worker.py _never_readable)."""
    monkeypatch.setenv("CLEO_TASK_QUEUE", "1")
    r2_upload.update(seconds=None, has_audio=None, has_video=None)
    r = _post_key(client, {})
    assert r.status_code == 200, r.text
    [task] = store.tasks.for_job(r.json()["job_id"])
    assert task.payload["unprobed"] is True
    # a probed upload carries no such mark
    other = KEY.replace("00112233", "99887766")
    r2.put_object(Bucket=storage.bucket(), Key=other, Body=b"v" * 10)
    r2_upload.update(seconds=60.0, has_audio=True, has_video=True)
    r = client.post("/jobs", data={"settings": "{}", "storage_key": other})
    assert r.status_code == 200, r.text
    [task] = store.tasks.for_job(r.json()["job_id"])
    assert "unprobed" not in task.payload


def test_empty_r2_upload_is_refused_as_empty(client, r2, clean_state):
    r2.put_object(Bucket=storage.bucket(), Key=KEY, Body=b"")
    r = _post_key(client, {})
    assert (r.status_code, r.json()["code"]) == (400, "empty_file")
    assert store.list_all() == [] and storage.head(KEY) is None
