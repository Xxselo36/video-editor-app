"""The largest picture that is taken (backend/length_cap.py
Picture.too_large): everything phones and cameras record goes, 8K at 30
frames a second and 4K at 120 included; more pixels a frame or a second
are refused with 413 picture_too_large - at the upload's start by what the
browser read, at POST /jobs by the header probe, and by the analysis on
its own copy, before the charge and the work."""
from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import backend.main as M
from backend import (accounts, errors, length_cap, modal_analyze, pipeline,
                     storage)
from backend import worker as task_worker
from backend.jobs import store
from conftest import add_sub
from test_length_cap import (  # noqa: F401 (fixtures)
    ANON_KEY, AUDIO, COVER, _post, _start, _video, caps, start_route, upload)

FF = pipeline.get_ffmpeg_path()
REFUSED = {"detail": "picture_too_large", "code": "picture_too_large",
           "params": {}}


def _too_fast(max_fps: int) -> dict:
    """The answer where one frame is small enough: the rate that goes."""
    return {"detail": "picture_too_large", "max_fps": max_fps,
            "code": "picture_too_large", "params": {"max_fps": max_fps}}


# ── the rule ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("w,h,fps", [
    (1080, 1920, 240), (3840, 2160, 60), (3840, 2160, 120), (4096, 2160, 120),
    (5312, 2988, 60), (5312, 4648, 30), (3024, 3024, 60), (7680, 3840, 30),
    (7680, 4320, 30), (8192, 4320, 30),
    (6016, 3384, 60), (3456, 2234, 120),    # recordings of a screen
])
def test_what_phones_and_cameras_record_is_taken(w, h, fps):
    rate = f"{fps}/1"
    for picture in (length_cap.picture_of([_video(w, h, rate, rate), AUDIO]),
                    length_cap.picture_from(w, h, fps)):
        assert picture.too_large is False
        assert picture.pixels == w * h
        assert picture.pixels_per_s == w * h * fps


@pytest.mark.parametrize("w,h,fps", [
    (8192, 8192, 1), (12288, 6480, 24), (4320, 8640, 30),
    (7680, 4320, 60), (3840, 2160, 240), (1920, 1080, 960),
])
def test_more_is_too_large(w, h, fps):
    rate = f"{fps}/1"
    assert length_cap.picture_of([_video(w, h, rate, rate)]).too_large is True
    assert length_cap.picture_from(w, h, fps).too_large is True


@pytest.mark.parametrize("w,h,fps,goes", [
    (1920, 1080, 960, 240), (1080, 1920, 960, 240), (2560, 1440, 480, 240),
    (3840, 2160, 240, 120), (4096, 2160, 240, 120), (5312, 2988, 120, 60),
    (6016, 3384, 120, 60), (7680, 4320, 60, 30), (8192, 4320, 59.94, 30),
    # one frame is too large already: no rate helps
    (8192, 8192, 1, None), (12288, 6480, 60, None),
])
def test_too_many_frames_name_the_rate_that_goes(w, h, fps, goes):
    rate = f"{round(fps * 1001)}/1001"
    for picture in (length_cap.picture_of([_video(w, h, rate, rate), AUDIO]),
                    length_cap.picture_from(w, h, fps)):
        assert picture.too_large is True
        assert picture.too_large_params == ({"max_fps": goes} if goes else {})
    if goes:
        assert length_cap.picture_from(w, h, goes).too_large is False


def test_the_words_name_what_is_too_high():
    """The English text of a job's error (clients from before the codes)."""
    size = errors.job_error("picture_too_large")
    assert size["message"] == errors.public_text("picture_too_large") == (
        "The video's resolution is too high. "
        "Please export it smaller, for example in 4K.")
    rate = errors.job_error("picture_too_large", max_fps=240)
    assert rate == {"error_code": "picture_too_large",
                    "error_params": {"max_fps": 240},
                    "message": errors.public_text("picture_too_large",
                                                  {"max_fps": 240})}
    assert rate["message"] == (
        "The video has too many frames per second for its size. Please "
        "export it with at most 240 fps or in a lower resolution.")


@pytest.mark.parametrize("streams", [
    # a browser's recording (MediaRecorder, as MP4 and as WebM), a DV tape,
    # a phone's timebase: the rate is none
    [_video(3840, 2160, "144000/11581", "30000/1")],
    [_video(3840, 2160, "0/0", "1000/1")],
    [_video(720, 576, "60000/1", "25/1")],
    [_video(3840, 2160, "30/1", "90000/1", nb_frames="900")],
    [_video(3840, 2160, "18000/601", "600/1", nb_frames="900")],
    # nothing known, cover art, no picture
    [_video()], [_video(8192, None, "30/1", "30/1")],
    [_video(1920, 1080, "30/1", "30/1"),
     {**COVER, "width": 9000, "height": 9000}],
    [AUDIO],
])
def test_only_what_is_sure_refuses(streams):
    picture = length_cap.picture_of(streams)
    assert picture is None or picture.too_large is False


def test_every_picture_track_counts():
    small = _video(1920, 1080, "30/1", "30/1")
    big = _video(7680, 4320, "60/1", "60/1")
    assert length_cap.picture_of([small, big]).too_large is True
    # each by itself: the largest and the fastest aren't one track
    fast = _video(1280, 720, "240/1", "240/1")
    slow = _video(7680, 4320, "24/1", "24/1")
    assert length_cap.picture_of([fast, slow]).too_large is False


# ffprobe 6.1 and 7.1, -v error -max_pixels 37000000
_UNDECODED = ("[h264 @ 0x55a1] [IMGUTILS @ 0x7ffc] Picture size 8192x8192 "
              "exceeds specified max pixel count 37000000, see the "
              "documentation if you wish to increase it\n"
              "[h264 @ 0x55a1] get_buffer() failed\n")


def _answer(rc: int, stdout: str, stderr: str) -> SimpleNamespace:
    return SimpleNamespace(returncode=rc, stdout=stdout, stderr=stderr)


def test_a_picture_that_isnt_decoded_still_has_its_size():
    """ffprobe leaves it out of the list, or reads no list at all."""
    listed = ('{"streams": [{"codec_type": "video", "width": 0, "height": 0},'
              ' {"codec_type": "audio"}]}')
    for r in (_answer(1, "{}", _UNDECODED), _answer(0, listed, _UNDECODED)):
        streams = length_cap.streams_of(r)
        picture = length_cap.picture_of(streams)
        assert picture.pixels == 8192 * 8192 and picture.too_large is True
    assert [s["codec_type"] for s in streams] == ["video", "audio"]
    # a cover's size says nothing of the video next to it
    covered = ('{"streams": [{"codec_type": "video", "width": 320, "height": '
               '240}, {"codec_type": "video", "width": 0, "height": 0, '
               '"disposition": {"attached_pic": 1}}]}')
    streams = length_cap.streams_of(_answer(0, covered, _UNDECODED))
    assert length_cap.picture_of(streams).pixels == 320 * 240
    for r in (_answer(1, "", "x: Input/output error"), _answer(0, "junk", ""),
              _answer(0, "[]", None)):
        assert length_cap.streams_of(r) is None


# ── real files ───────────────────────────────────────────────────────


def _clip(path: Path, size: str, *codec: str, rate: int = 30,
          frames: int = 2) -> Path:
    """`frames` frames of one colour (quick to encode at any size), sound."""
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"color=navy:s={size}:r={rate}", "-f", "lavfi", "-i",
                    "anullsrc=r=48000:cl=mono", "-frames:v", str(frames),
                    "-t", str(frames / rate),
                    *(codec or ("-c:v", "libx264", "-preset", "ultrafast",
                                "-pix_fmt", "yuv420p")),
                    "-c:a", "aac", str(path)], check=True)
    return path


@pytest.mark.parametrize("size,rate,too_large", [
    ("7680x4320", 30, False), ("3840x2160", 120, False),
    ("7680x4320", 60, True), ("6000x6002", 30, True), ("8192x8192", 30, True)])
def test_the_header_of_a_real_file(tmp_path, size, rate, too_large):
    clip = _clip(tmp_path / "clip.mp4", size, rate=rate)
    for picture in (M._probe_remote(str(clip)).picture,
                    M._probe_streams(str(clip)).picture,
                    length_cap.picture_of(length_cap.probe_streams(str(clip)))):
        assert picture.too_large is too_large
    if too_large:
        with pytest.raises(pipeline.PictureTooLargeError) as e:
            pipeline._pick_streams(str(clip))
        assert e.value.code == "picture_too_large"
    else:
        assert pipeline._pick_streams(str(clip)).video == "0:0"


@pytest.mark.parametrize("name,codec", [
    ("still.mov", ("-c:v", "mjpeg", "-pix_fmt", "yuvj420p")),
    ("still.mkv", ("-c:v", "png")),
])
def test_a_picture_no_header_describes(tmp_path, name, codec):
    """A codec whose size only its frames tell."""
    clip = _clip(tmp_path / name, "8000x8000", *codec)
    assert M._probe_remote(str(clip)).picture.too_large is True
    with pytest.raises(pipeline.PictureTooLargeError):
        pipeline._pick_streams(str(clip))


def test_the_normalize_says_it_when_the_probe_cannot(tmp_path, monkeypatch):
    clip = _clip(tmp_path / "clip.mp4", "8192x8192")
    monkeypatch.setattr(pipeline, "_pick_streams", lambda p: (_ for _ in ())
                        .throw(RuntimeError("ffprobe failed")))
    with pytest.raises(pipeline.PictureTooLargeError):
        pipeline._normalize_orientation(str(clip), str(tmp_path / "n.mp4"))


# ── at the upload's start, by what the browser read ──────────────────


@pytest.mark.parametrize("reading,refused", [
    ({"width": 4320, "height": 7680, "fps": 30}, None),
    ({"width": 2160, "height": 3840, "fps": 119.88}, None),
    ({"width": 4320, "height": 7680, "fps": 59.94}, _too_fast(30)),
    ({"width": 1920, "height": 1080, "fps": 960}, _too_fast(240)),
    ({"width": 8192, "height": 8192, "fps": 30}, REFUSED),
    ({"width": 8192, "height": 8192}, REFUSED),     # the size is enough
])
def test_the_start_of_an_upload(client, start_route, reading,  # noqa: F811
                                refused):
    r = _start(client, start_route, 60, **reading)
    assert r.status_code == (413 if refused else 200), r.text
    if refused:
        assert r.json() == refused


# ── POST /jobs ───────────────────────────────────────────────────────

LARGE = length_cap.picture_from(8192, 8192, 30)
FAST = length_cap.picture_from(1920, 1080, 960)


@pytest.mark.parametrize("picture,answer", [(LARGE, REFUSED),
                                            (FAST, _too_fast(240))])
def test_an_upload_in_r2_goes_before_the_charge(client, enforce, bearer, r2,
                                                upload, picture,  # noqa: F811
                                                answer):
    from test_length_cap import KEY
    from test_no_audio_refused_before_charge import _usage_rows
    add_sub(plan="pro")
    upload.seconds, upload.picture = 60.0, picture
    r = _post(client, key=KEY, headers=bearer())
    assert (r.status_code, r.json()) == (413, answer)
    assert storage.head(KEY) is None                # retrying can't help
    assert store.list_all() == [] and _usage_rows() == []


def test_a_form_upload_is_looked_at_too(client, tmp_path, clean_state, no_r2):
    clip = _clip(tmp_path / "v.mov", "8000x8000", "-c:v", "mjpeg",
                 "-pix_fmt", "yuvj420p").read_bytes()
    r = client.post("/jobs", data={"settings": "{}"},
                    files={"file": ("v.mov", clip, "video/quicktime")})
    assert (r.status_code, r.json()) == (413, REFUSED)
    assert store.list_all() == [] and clean_state == []


def test_the_web_app_knows_the_limits(client):
    assert client.get("/config").json()["limits"]["picture"] == {
        "max_pixels": 36_000_000, "max_pixels_per_second": 1_300_000_000}


# ── the analysis, on its own copy ────────────────────────────────────


@pytest.mark.parametrize("w,h,fps,params", [
    (8192, 8192, 30, {}), (1920, 1080, 960, {"max_fps": 240})])
def test_both_length_gates_refuse_before_the_charge(monkeypatch, w, h, fps,
                                                    params):
    """The WP1 gate, the queue worker's on a local copy, and on what the
    Modal container measured."""
    picture = length_cap.picture_from(w, h, fps)
    job = store.create(None, {"_measure_length": True, "_charge": "enforce"},
                       source_key=ANON_KEY, owner_id="user_a")
    monkeypatch.setattr(accounts, "charge", lambda *a, **kw: pytest.fail(
        "charged"))
    monkeypatch.setattr(M, "_probe_duration", lambda p: 60.0)
    monkeypatch.setattr(M, "_probe_streams", lambda p: M._Streams(
        (True, True), picture=picture))
    real_get = task_worker._get
    monkeypatch.setattr(task_worker, "_get", lambda name: (
        {"probe_duration": lambda p: 60.0, "probe_picture": lambda p: picture}
        .get(name) or real_get(name)))
    streams = [_video(w, h, f"{fps}/1", f"{fps}/1"), AUDIO]
    for gate in (lambda: M._length_gate(job, "in.mov", lambda *a: None),
                 lambda: task_worker._length_gate(None, job, "in.mov",
                                                  lambda *a: None),
                 lambda: task_worker._length_gate(
                     None, job, "", lambda *a: None, measured=(60.0, streams))):
        with pytest.raises((M.AnalysisRefused, task_worker.AnalysisRefused)
                           ) as e:
            gate()
        assert (e.value.code, e.value.params) == ("picture_too_large", params)


def test_the_container_hands_over_the_size(tmp_path):
    clip = _clip(tmp_path / "clip.mp4", "8192x8192")
    assert length_cap.picture_of(
        length_cap.probe_streams(str(clip))).too_large is True
    assert modal_analyze.measure_s(clip) is None
