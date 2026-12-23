"""Web launch P1: the length cap by the source's picture
(backend/length_cap.py). Light sources — the short side at most 1080 px
and at most 30 fps, whichever way the phone was held — get
CLEO_MAX_MINUTES_LIGHT, every other one (and every one whose size or
frame rate isn't known) CLEO_MAX_MINUTES; the light cap is the heavy one
until the variable is set. Checked at every place the cap applies: the
upload starts (presign, multipart init: the browser's reading), POST
/jobs (the header probe of an R2 upload, the probe of a body upload),
the analysis-time length gate (WP1 and the queue's worker, a length
measured here or on Modal), the per-job cap (_max_seconds) and what
follows from it (the queue task's estimate, the Modal deadline, the
timeline guard), GET /admin/capacity and GET /config."""
from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path

import pytest

import backend.main as M
from backend import accounts, executor_modal, length_cap, storage, taskq
from backend import worker as task_worker
from backend.jobs import store
from conftest import add_sub, analysis_result

LIGHT = length_cap.Picture(1080, 30)         # a 1080p30 phone video
HEAVY = length_cap.Picture(2160, 60)         # an iPhone's 4K60 default
KEY = "uploads/user_a/0123456789abcdef0123456789abcdef.mov"
ANON_KEY = "uploads/0123456789abcdef0123456789abcdef.mov"


@pytest.fixture(autouse=True)
def caps(monkeypatch):
    """The defaults, spelled out: 60 minutes for light sources, 30 for
    heavy ones."""
    for k in ("CLEO_MAX_UPLOAD_GB", "CLEO_MAX_QUEUE",
              "CLEO_MAX_ACTIVE_PER_USER", "CLEO_UPLOAD_INITS_PER_HOUR"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("CLEO_MAX_MINUTES", "30")
    monkeypatch.setenv("CLEO_MAX_MINUTES_LIGHT", "60")
    monkeypatch.setenv("CLEO_DISK_FACTOR", "0")
    with M._INFLIGHT._lock:
        M._INFLIGHT._entries.clear()
    yield
    with M._INFLIGHT._lock:
        M._INFLIGHT._entries.clear()


def _too_long(minutes):
    return {"detail": "video_too_long", "max_minutes": minutes,
            "code": "video_too_long", "params": {"max_minutes": minutes}}


# ── the rule ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("side,fps,light", [
    (1080, 30, True), (1080, 30000 / 1001, True), (720, 25, True),
    (480, 15, True), (1080, 24, True),
    # a phone's VFR wobble rounds to 30; 30.5 is a frame more
    (1080, 30.02, True), (1080, 30.49, True), (1080, 30.5, False),
    (1081, 30, False), (1440, 30, False), (2160, 30, False),
    (1080, 50, False), (1080, 60000 / 1001, False), (1080, 60, False),
    (2160, 60, False), (720, 120, False),
    # unknown size or rate: heavy
    (None, 30, False), (1080, None, False), (None, None, False),
])
def test_the_light_rule(side, fps, light):
    assert length_cap.is_light(length_cap.Picture(side, fps)) is light


def test_no_picture_is_heavy():
    assert length_cap.is_light(None) is False


def _video(w=None, h=None, avg=None, real=None, **extra):
    s = {"codec_type": "video", "disposition": {"attached_pic": 0}}
    if w is not None:
        s["width"] = w
    if h is not None:
        s["height"] = h
    if avg is not None:
        s["avg_frame_rate"] = avg
    if real is not None:
        s["r_frame_rate"] = real
    s.update(extra)
    return s


AUDIO = {"codec_type": "audio", "avg_frame_rate": "0/0",
         "r_frame_rate": "0/0", "disposition": {"attached_pic": 0}}
COVER = _video(600, 600, "0/0", "90000/1",
               disposition={"attached_pic": 1})


@pytest.mark.parametrize("streams,picture", [
    ([_video(1920, 1080, "30/1", "30/1"), AUDIO], (1080, 30)),
    # portrait as stored, and as a phone stores it: landscape pixels and
    # a 90° display matrix (or the old rotate tag) — the short side
    # stays, either way
    ([_video(1080, 1920, "30/1", "30/1"), AUDIO], (1080, 30)),
    ([_video(1920, 1080, "30/1", "30/1",
             side_data_list=[{"rotation": -90}]), AUDIO], (1080, 30)),
    ([_video(1920, 1080, "30/1", "30/1", tags={"rotate": "90"})],
     (1080, 30)),
    ([_video(3840, 2160, "60/1", "60/1",
             side_data_list=[{"rotation": 90}]), AUDIO], (2160, 60)),
    ([_video(2160, 3840, "30/1", "30/1")], (2160, 30)),
    ([_video(1920, 1080, "30000/1001", "30000/1001")], (1080, 30000 / 1001)),
    # the average decides (a VFR phone video); the real rate only when
    # there is no average, and never a timebase artefact
    ([_video(1920, 1080, "18000/601", "30/1")], (1080, 18000 / 601)),
    ([_video(1920, 1080, "0/0", "30/1")], (1080, 30)),
    ([_video(1920, 1080, "0/0", "90000/1")], (1080, None)),
    # ... unless the analysis' mezz keeps the source's own timing
    # (backend/pipeline.py cfr_rate_of): bursty VFR, the average more
    # than 20 % off the real rate — a phone's screen recording on a 90 Hz
    # display averaging 28.4 — gets a mezz at the real rate ...
    ([_video(1080, 2400, "540/19", "90/1")], (1080, 90)),
    ([_video(1920, 1080, "3000/113", "60/1")], (1080, 60)),
    # ... and so does an average under 20 fps (never snapped up): ffmpeg
    # writes the real rate, 144 too (it only takes the average for a
    # real rate above 210 next to an average under 70)
    ([_video(1920, 1080, "180/11", "144/1")], (1080, 144)),
    ([_video(1920, 1080, "15/1", "90000/1")], (1080, 15)),
    ([_video(1920, 1080, "4176/281", "72/5")], (1080, 4176 / 281)),
    # within 20 % the average is snapped (29.97, 30, 25 …): it decides
    ([_video(1920, 1080, "27/1", "30/1")], (1080, 27)),
    ([_video(1920, 1080, "30/1", "36/1")], (1080, 30)),        # 16.7 % off
    ([_video(1920, 1080, "28/1", "36/1")], (1080, 36)),        # 22.2 % off
    ([_video(1920, 1080, "49/2", "30/1")], (1080, 24.5)),      # 18.3 % off
    ([_video(1920, 1080, "47/2", "30/1")], (1080, 30)),        # 21.7 % off
    ([_video(1920, 1080)], (1080, None)),
    ([_video(None, None, "30/1", "30/1")], (None, 30)),
    ([_video(1920, 0, "30/1", "30/1")], (None, 30)),
    ([_video(1920, "junk", "30/1", "30/1")], (None, 30)),
    # cover art is no picture of the video; an audio file has none
    ([AUDIO, COVER, _video(1280, 720, "25/1", "25/1")], (720, 25)),
    ([AUDIO, COVER], None),
    ([AUDIO], None),
    ([], None),
    (None, None),
    ("junk", None),
    ([None, 3], None),
    # every picture stream counts: the largest and the fastest decide
    ([_video(1920, 1080, "30/1", "30/1"), _video(3840, 2160, "30/1", "30/1")],
     (2160, 30)),
    ([_video(1920, 1080, "30/1", "30/1"), _video(1280, 720, "60/1", "60/1")],
     (1080, 60)),
    ([_video(1920, 1080, "30/1", "30/1"), _video(None, None, "30/1", "30/1")],
     (None, 30)),
])
def test_picture_of_ffprobe_streams(streams, picture):
    got = length_cap.picture_of(streams)
    if picture is None:
        assert got is None
    else:
        assert (got.short_side, got.fps) == pytest.approx(picture)


@pytest.mark.parametrize("width,height,fps,light", [
    (1080, 1920, 30, True), (1920, 1080, 29.97, True),
    ("1080", "1920", "30", True), (1080.0, 1920.0, 30.0, True),
    (1080, 1920, 60, False), (2160, 3840, 30, False),
    # anything missing or junk: heavy
    (1080, 1920, None, False), (None, 1920, 30, False),
    (1080, None, 30, False), (True, 1920, 30, False),
    (1080, 1920, True, False), (1080, 1920, 0, False),
    (1080, 1920, -30, False), (1080, 1920, float("nan"), False),
    (1080, 1920, float("inf"), False), (-1080, 1920, 30, False),
    (1080, 1e9, 30, False), (1080, 1920, 5000, False),
    (1080, 1920, "fast", False), ([1080], 1920, 30, False),
])
def test_picture_from_the_browsers_reading(width, height, fps, light):
    assert length_cap.is_light(
        length_cap.picture_from(width, height, fps)) is light


def test_no_reading_at_all_is_no_picture():
    assert length_cap.picture_from(None, None, None) is None


# A JSON integer too large for a float: float() raises OverflowError on it
# (its text, "1e400", reads as inf instead).
HUGE = int("9" * 400)


@pytest.mark.parametrize("value", [HUGE, -HUGE], ids=["huge", "-huge"])
def test_a_number_too_large_for_a_float_is_junk(value):
    """Junk, like any other unusable value: unknown for the picture,
    0.0 for the upload start's size and duration."""
    assert length_cap._num(value, 1000) is None
    assert length_cap.picture_from(value, 1920, 30) == length_cap.Picture(None, 30)
    assert length_cap.picture_from(1080, 1920, value) == length_cap.Picture(1080, None)
    assert M._to_float(value) == 0.0
    assert task_worker._to_float(value) == 0.0


def test_the_caps_follow_the_environment(monkeypatch):
    monkeypatch.delenv("CLEO_MAX_MINUTES", raising=False)
    monkeypatch.delenv("CLEO_MAX_MINUTES_LIGHT", raising=False)
    # nothing set: what the plans promise
    assert (length_cap.minutes(False), length_cap.minutes(True)) == (30, 60)
    assert length_cap.too_long(1801.5) and not length_cap.too_long(1801.5, True)
    assert length_cap.too_long(3601.5, True)
    # CLEO_MAX_MINUTES alone: set to its default it changes nothing, above
    # the light one it is for both, below its default it is a brake for both
    for heavy, both in (("30", (30, 60)), ("45.5", (45.5, 60)),
                        ("90", (90, 90)), ("0", (0, 0)), ("20", (20, 20))):
        monkeypatch.setenv("CLEO_MAX_MINUTES", heavy)
        assert (length_cap.minutes(False), length_cap.minutes(True)) == both
    monkeypatch.setenv("CLEO_MAX_MINUTES_LIGHT", "60")
    assert (length_cap.minutes(False), length_cap.minutes(True)) == (20, 60)
    monkeypatch.setenv("CLEO_MAX_MINUTES_LIGHT", "junk")
    assert length_cap.minutes(True) == 20
    monkeypatch.setenv("CLEO_MAX_MINUTES_LIGHT", "0")      # light: no cap
    assert length_cap.too_long(99999.0, True) is False
    assert length_cap.cap_s(True) is None
    assert length_cap.too_long(99999.0) is True


@pytest.mark.parametrize("seconds,light,too_long", [
    # one second of slack, as always
    (1801.0, False, False), (1801.5, False, True),
    (1801.5, True, False), (3601.0, True, False), (3601.5, True, True),
    (None, False, False), (None, True, False),
])
def test_too_long_by_class(seconds, light, too_long):
    assert M._too_long(seconds, light) is too_long
    assert task_worker._too_long(seconds, light) is too_long


@pytest.mark.parametrize("settings,cap", [
    ({}, 1801),
    ({"_light": True}, 3601),
    # a lower cap (the charged length) stays, whatever the class
    ({"_light": True, "_max_seconds": 65}, 65),
    ({"_max_seconds": 2500}, 1801),
    ({"_light": True, "_max_seconds": 5000}, 3601),
    # only POST /jobs's own True counts
    ({"_light": "yes"}, 1801), ({"_light": 1}, 1801),
])
def test_cap_settings_by_the_jobs_class(settings, cap):
    for fn in (M._cap_settings, task_worker._cap_settings):
        assert fn(dict(settings))["_max_seconds"] == cap


# ── the probes read it from real files ───────────────────────────────


def _ffmpeg():
    from src.ffmpeg_utils import get_ffmpeg_path
    path = get_ffmpeg_path()
    return path if path and (Path(path).is_file() or shutil.which(path)) else None


needs_ffmpeg = pytest.mark.skipif(
    not _ffmpeg() or not shutil.which("ffprobe"),
    reason="ffmpeg/ffprobe not installed")


def _clip(path: Path, w: int, h: int, fps: int, rotation: int = 0) -> Path:
    """A short clip of w×h at `fps` with sound; `rotation` as a phone
    stores it (a display matrix)."""
    ff = _ffmpeg()
    raw = path.with_suffix(".raw.mp4")
    subprocess.run([ff, "-y", "-v", "error",
                    "-f", "lavfi", "-i",
                    f"testsrc2=size={w}x{h}:rate={fps}:duration=0.2",
                    "-f", "lavfi", "-i", "sine=duration=0.2",
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "51",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                    str(raw)], check=True)
    subprocess.run([ff, "-y", "-v", "error",
                    *(["-display_rotation", str(rotation)] if rotation else []),
                    "-i", str(raw), "-c", "copy", str(path)], check=True)
    return path


@needs_ffmpeg
@pytest.mark.parametrize("w,h,fps,rotation,light", [
    (1920, 1080, 30, 0, True),
    (1920, 1080, 30, 90, True),      # an upright phone: stored landscape
    (1080, 1920, 30, 0, True),
    (1080, 1920, 25, -90, True),
    (1920, 1080, 60, 0, False),
    (2560, 1440, 30, 0, False),
    (3840, 2160, 30, -90, False),
    (3840, 2160, 60, 90, False),
], ids=["1080p30", "1080p30-rot90", "portrait", "portrait-rot-90",
        "1080p60", "1440p30", "4k30-rot", "4k60-rot"])
def test_the_probes_read_size_and_rate(tmp_path, w, h, fps, rotation, light):
    clip = _clip(tmp_path / "clip.mp4", w, h, fps, rotation)
    remote = M._probe_remote(str(clip))          # the header probe
    local = M._probe_streams(str(clip))          # a body upload's
    assert remote[1:] == (True, True) and local == (True, True)
    for probed in (remote, local):
        pic = M._picture(probed)
        assert pic.short_side == min(w, h)
        assert pic.fps == pytest.approx(fps)
        assert length_cap.is_light(pic) is light


def test_the_rate_rule_follows_the_normalize():
    """length_cap mirrors when backend/pipeline.py cfr_rate_of keeps a
    source's own timing (it can't import the pipeline)."""
    from backend import pipeline
    assert length_cap._RATE_SPREAD == pipeline._RATE_SPREAD
    assert length_cap._CFR_MIN_FPS == pipeline.CFR_MIN_FPS
    assert length_cap._MAX_REAL_FPS == pipeline._MAX_REAL_FPS


def _bursty_clip(path: Path, grid: int, keep: int, every: int) -> Path:
    """A VFR clip as a screen recording writes it: frames on a `grid`
    fps grid, `keep` of every `every` of them kept (bursts, then gaps),
    360 × 640 (light by its size)."""
    subprocess.run([_ffmpeg(), "-y", "-v", "error",
                    "-f", "lavfi", "-i",
                    f"testsrc2=size=360x640:rate={grid}:duration=1.5",
                    "-f", "lavfi", "-i", "sine=duration=1.5",
                    "-vf", f"select='lt(mod(n\\,{every})\\,{keep})'",
                    "-fps_mode", "vfr", "-c:v", "libx264",
                    "-preset", "ultrafast", "-crf", "45",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                    str(path)], check=True)
    return path


@needs_ffmpeg
@pytest.mark.parametrize("grid,keep,every", [
    (90, 3, 10), (60, 5, 12), (144, 3, 29)],
    ids=["90Hz-avg27", "60Hz-avg25", "144Hz-avg15"])
def test_a_bursty_source_is_judged_by_the_rate_of_its_mezz(
        tmp_path, grid, keep, every):
    """Light by its average (what a browser reads), but its mezz keeps
    the grid's rate — 2 to 5 times the frames to encode, and the
    editor's high-frame-rate path: heavy."""
    from backend import pipeline
    clip = _bursty_clip(tmp_path / "rec.mp4", grid, keep, every)
    avg, _real = pipeline._video_rates(str(clip))
    assert avg < 30
    assert pipeline.cfr_rate_of(str(clip)) is None
    mezz = tmp_path / "mezz.mp4"
    pipeline._normalize_orientation(str(clip), str(mezz), max_side=1920,
                                    cfr_rate=None)
    assert pipeline._video_rates(str(mezz))[0] == pytest.approx(grid, rel=0.02)
    for probed in (M._probe_remote(str(clip)), M._probe_streams(str(clip))):
        pic = M._picture(probed)
        assert pic.fps == pytest.approx(grid, rel=0.01)
        assert length_cap.is_light(pic) is False


def test_a_stand_in_probe_has_no_picture():
    assert M._picture((60.0, True, True)) is None
    assert M._picture(M._Probed((60.0, True, True))) is None
    assert M._picture(M._Probed((60.0, True, True), picture=LIGHT)) == LIGHT


@needs_ffmpeg
def test_a_file_ffprobe_cant_read_has_no_picture(tmp_path):
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"not a video")
    assert M._picture(M._probe_remote(str(junk))) is None
    assert M._picture(M._probe_streams(str(junk))) is None


# ── GET /config ──────────────────────────────────────────────────────


def test_config_tells_both_caps_and_the_rule(client, monkeypatch):
    limits = client.get("/config").json()["limits"]
    # max_seconds stays the heavy cap: web builds from before read it
    assert limits["max_seconds"] == 1800
    assert limits["light"] == {"max_seconds": 3600, "max_short_side": 1080,
                               "max_fps": 30}
    monkeypatch.setenv("CLEO_MAX_MINUTES_LIGHT", "30")
    limits = client.get("/config").json()["limits"]
    assert limits["max_seconds"] == limits["light"]["max_seconds"] == 1800
    monkeypatch.setenv("CLEO_MAX_MINUTES_LIGHT", "0")
    monkeypatch.setenv("CLEO_MAX_MINUTES", "45.5")
    limits = client.get("/config").json()["limits"]
    assert limits["max_seconds"] == 2730
    assert limits["light"]["max_seconds"] is None


def test_capacity_lists_both_caps(monkeypatch):
    limits = M.limits_in_effect()
    assert (limits["CLEO_MAX_MINUTES"], limits["CLEO_MAX_MINUTES_LIGHT"]) == (30, 60)
    monkeypatch.delenv("CLEO_MAX_MINUTES_LIGHT")
    assert M.limits_in_effect()["CLEO_MAX_MINUTES_LIGHT"] == 60


# ── the upload starts: the browser's reading ─────────────────────────

LIGHT_READING = {"width": 1080, "height": 1920, "fps": 30}


def _start(client, route, duration, **reading):
    body = {"filename": "IMG_0001.MOV", "content_type": "video/quicktime",
            "size": 1_000_000, "duration": duration, **reading}
    return client.post(route, json=body)


@pytest.fixture(params=["/uploads/presign", "/uploads/multipart/init"])
def start_route(request, r2, monkeypatch):
    if request.param.endswith("init"):
        monkeypatch.setenv("CLEO_UPLOAD_MODE", "multipart")
    return request.param


def test_upload_start_gives_a_light_source_its_cap(client, start_route):
    r = _start(client, start_route, 45 * 60, **LIGHT_READING)
    assert r.status_code == 200, r.text
    assert r.json()["storage_key"].startswith("uploads/")
    r = _start(client, start_route, 61 * 60, **LIGHT_READING)
    assert (r.status_code, r.json()) == (413, _too_long(60))


@pytest.mark.parametrize("reading", [
    {"width": 2160, "height": 3840, "fps": 30},
    {"width": 1080, "height": 1920, "fps": 60},
    {"width": 1080, "height": 1920, "fps": 59.94},
    # the browser couldn't tell the frame rate / the size: heavy
    {"width": 1080, "height": 1920},
    {"fps": 30},
    {},
], ids=["4k30", "1080p60", "1080p59.94", "no-fps", "no-size", "none"])
def test_upload_start_holds_others_to_the_heavy_cap(client, start_route,
                                                    reading):
    r = _start(client, start_route, 31 * 60, **reading)
    assert (r.status_code, r.json()) == (413, _too_long(30))
    r = _start(client, start_route, 29 * 60, **reading)
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("field", ["width", "height", "fps"])
def test_upload_start_takes_a_huge_reading_for_junk(client, start_route,
                                                    field):
    """A picture field too large for a float is junk, never a 500: the
    picture isn't known, the heavy cap applies."""
    reading = {**LIGHT_READING, field: HUGE}
    r = _start(client, start_route, 45 * 60, **reading)
    assert (r.status_code, r.json()) == (413, _too_long(30))
    r = _start(client, start_route, 29 * 60, **reading)
    assert r.status_code == 200, r.text


def test_upload_start_takes_a_huge_duration_or_size_for_junk(client,
                                                             start_route):
    """The same for the length and the size (0: not known / no file)."""
    r = _start(client, start_route, HUGE, **LIGHT_READING)
    assert r.status_code == 200, r.text
    r = client.post(start_route, json={
        "filename": "IMG_0001.MOV", "content_type": "video/quicktime",
        "size": HUGE, "duration": 60, **LIGHT_READING})
    assert (r.status_code, r.json()["detail"]) == (400, "empty_file")


def test_upload_start_with_one_cap_for_both(client, start_route, monkeypatch):
    monkeypatch.setenv("CLEO_MAX_MINUTES_LIGHT", "30")
    for reading in (LIGHT_READING, {}):
        r = _start(client, start_route, 31 * 60, **reading)
        assert (r.status_code, r.json()) == (413, _too_long(30))


# ── POST /jobs: the header probe of the upload ───────────────────────


@pytest.fixture
def upload(r2, monkeypatch):
    """The finished upload in R2; the header probe answers
    probe.seconds and probe.picture (None: a probe that read no
    picture)."""
    for key in (KEY, ANON_KEY):
        r2.put_object(Bucket=storage.bucket(), Key=key, Body=b"v" * 10)

    def probe(url):
        return M._Probed((probe.seconds, True, True), picture=probe.picture)
    probe.seconds, probe.picture = 45 * 60.0, LIGHT
    monkeypatch.setattr(M, "_probe_remote", probe)
    return probe


def _post(client, key=ANON_KEY, headers=None, **form):
    return client.post("/jobs", headers=headers or {},
                       data={"settings": "{}", "storage_key": key, **form})


def test_post_jobs_accepts_a_long_light_upload(client, upload):
    r = _post(client)
    assert r.status_code == 200, r.text
    job = store.get(r.json()["job_id"])
    # the class goes with the job; the analysis stops at the length
    assert job.settings[length_cap.LIGHT_KEY] is True
    assert job.settings["_max_seconds"] == 2700 + accounts.TRUE_UP_TOLERANCE_S
    assert storage.head(ANON_KEY) == 10


def test_post_jobs_refuses_a_light_upload_over_the_light_cap(client, upload):
    upload.seconds = 61 * 60.0
    r = _post(client)
    assert (r.status_code, r.json()) == (413, _too_long(60))
    assert storage.head(ANON_KEY) is None        # retrying can't help
    assert store.list_all() == []


@pytest.mark.parametrize("picture", [
    HEAVY, length_cap.Picture(1080, 60), length_cap.Picture(1440, 30),
    # what the probe couldn't read: heavy
    length_cap.Picture(1080, None), length_cap.Picture(None, 30), None,
], ids=["4k60", "1080p60", "1440p30", "no-fps", "no-size", "no-picture"])
def test_post_jobs_holds_others_to_the_heavy_cap(client, upload, r2,
                                                 picture):
    upload.picture = picture
    r = _post(client)
    assert (r.status_code, r.json()) == (413, _too_long(30))
    assert storage.head(ANON_KEY) is None
    upload.seconds = 29 * 60.0
    key = "uploads/fedcba9876543210fedcba9876543210.mov"
    r2.put_object(Bucket=storage.bucket(), Key=key, Body=b"v" * 10)
    r = _post(client, key=key)
    assert r.status_code == 200, r.text
    assert length_cap.LIGHT_KEY not in store.get(r.json()["job_id"]).settings


def test_a_stand_in_probe_is_held_to_the_heavy_cap(client, upload,
                                                   monkeypatch):
    """A probe answering the plain tuple it always did (no picture)."""
    monkeypatch.setattr(M, "_probe_remote",
                        lambda url: (45 * 60.0, True, True))
    r = _post(client)
    assert (r.status_code, r.json()) == (413, _too_long(30))


def test_the_client_cannot_claim_the_light_class(client, upload):
    upload.picture = HEAVY
    upload.seconds = 10.0
    r = client.post("/jobs", data={
        "settings": '{"_light": true, "_max_seconds": 99999}',
        "storage_key": ANON_KEY})
    assert r.status_code == 200, r.text
    settings = store.get(r.json()["job_id"]).settings
    assert length_cap.LIGHT_KEY not in settings
    assert settings["_max_seconds"] == 10 + accounts.TRUE_UP_TOLERANCE_S


@pytest.mark.parametrize("picture,cap", [(LIGHT, 3601), (HEAVY, 1801),
                                         (None, 1801)])
def test_an_unmeasured_upload_is_capped_by_its_class(client, upload,
                                                     monkeypatch, picture,
                                                     cap):
    """No length in the header nor from the browser: the analysis stops
    at the class's cap (the worker measures it first), and the queue's
    task carries that cap — the Groq estimate and, on Modal, the
    deadline follow from it."""
    monkeypatch.setenv("CLEO_TASK_QUEUE", "1")
    upload.seconds, upload.picture = None, picture
    r = _post(client)
    assert r.status_code == 200, r.text
    job = store.get(r.json()["job_id"])
    assert job.settings["_measure_length"] is True
    assert job.settings["_max_seconds"] == cap
    assert (job.settings.get(length_cap.LIGHT_KEY) is True) is (picture is LIGHT)
    payload = M._tasks().active_task(job.id, "ingest").payload
    assert payload["charged_s"] is None
    assert payload["max_seconds"] == cap
    assert payload["est_audio_s"] == taskq.est_audio_s(cap)


def test_post_jobs_charges_a_long_light_upload(client, enforce, bearer,
                                               upload):
    add_sub(plan="pro", period_start=time.time() - 60)
    upload.seconds = 40 * 60.0
    r = _post(client, KEY, bearer())
    assert r.status_code == 200, r.text
    job = store.get(r.json()["job_id"])
    assert accounts.get_usage(job.id)["seconds_billed"] == 2400
    assert job.settings[length_cap.LIGHT_KEY] is True


# ── POST /jobs: a header probe that read nothing ─────────────────────
# (A timeout or a network fault.) The upload's class isn't known there —
# not heavy: it is decided on the analysis' own copy of the file, and
# until then the looser cap holds. Never refused, and its upload never
# deleted, for a picture nobody read.

UNDECIDED = "_class_undecided"
NOTHING = M._Probed((None, None, None))


def test_the_undecided_key():
    assert length_cap.UNDECIDED_KEY == UNDECIDED


@pytest.mark.parametrize("heavy,light,loose,differ", [
    ("30", "30", 1801, False),      # one cap for both
    ("30", None, 3601, True),       # the defaults
    # a light cap below the heavy one: unknown (heavy) is the looser
    ("30", "12.5", 1801, False),
    ("30", "0", None, True),        # no cap for light sources
    ("0", "60", None, False),       # none for heavy ones: nothing to lose
], ids=["one-cap", "defaults", "light-below", "light-none", "heavy-none"])
def test_the_looser_cap(monkeypatch, heavy, light, loose, differ):
    """Only a light class that admits more than the heavy one leaves an
    unread class open; until it is read the looser cap holds."""
    monkeypatch.setenv("CLEO_MAX_MINUTES", heavy)
    if light is None:
        monkeypatch.delenv("CLEO_MAX_MINUTES_LIGHT")
    else:
        monkeypatch.setenv("CLEO_MAX_MINUTES_LIGHT", light)
    assert length_cap.loose_cap_s() == loose
    assert length_cap.classes_differ() is differ
    assert length_cap.cap_settings({UNDECIDED: True}).get(
        "_max_seconds") == loose


@pytest.fixture
def unprobed(upload, monkeypatch):
    monkeypatch.setattr(M, "_probe_remote", lambda url: NOTHING)
    return upload


def test_a_light_upload_whose_probe_read_nothing_is_kept(client, r2,
                                                         unprobed):
    """The review's case: the browser read 45 minutes of 1080p30 (the
    light cap admits it at the upload start), POST /jobs's probe reads
    nothing — accepted with the browser's length, the class left to the
    analysis, the upload kept; it used to be refused with the heavy cap
    and deleted after an upload of hours."""
    r = _start(client, "/uploads/presign", 45 * 60, **LIGHT_READING)
    assert r.status_code == 200, r.text
    key = r.json()["storage_key"]
    r2.put_object(Bucket=storage.bucket(), Key=key, Body=b"v" * 10)
    r = _post(client, key=key, duration=str(45 * 60))
    assert r.status_code == 200, r.text
    assert storage.head(key) == 10
    settings = store.get(r.json()["job_id"]).settings
    assert settings[UNDECIDED] is True
    assert length_cap.LIGHT_KEY not in settings
    assert settings["_max_seconds"] == 2700 + accounts.TRUE_UP_TOLERANCE_S


@pytest.mark.parametrize("minutes", [10, 45])
def test_an_unprobed_upload_is_held_to_the_looser_cap(client, unprobed,
                                                      minutes):
    r = _post(client, duration=str(minutes * 60))
    assert r.status_code == 200, r.text
    settings = store.get(r.json()["job_id"]).settings
    assert settings[UNDECIDED] is True
    assert settings["_max_seconds"] == (minutes * 60
                                        + accounts.TRUE_UP_TOLERANCE_S)


def test_an_unprobed_upload_too_long_for_either_class_goes(client, unprobed):
    r = _post(client, duration=str(61 * 60))
    assert (r.status_code, r.json()) == (413, _too_long(30))
    assert storage.head(ANON_KEY) is None
    assert store.list_all() == []


def test_an_unprobed_upload_of_unknown_length(client, unprobed,
                                              monkeypatch):
    """Neither the probe nor the browser knows the length: measured on
    the analysis' copy, as before — and its class read there too; the
    queue's task carries the looser cap until then."""
    monkeypatch.setenv("CLEO_TASK_QUEUE", "1")
    r = _post(client)
    assert r.status_code == 200, r.text
    job = store.get(r.json()["job_id"])
    assert job.settings["_measure_length"] is True
    assert job.settings[UNDECIDED] is True
    assert job.settings["_max_seconds"] == 3601
    payload = M._tasks().active_task(job.id, "ingest").payload
    assert payload["max_seconds"] == 3601
    assert payload["est_audio_s"] == taskq.est_audio_s(3601)


def test_with_one_cap_an_unprobed_upload_is_as_before(client, unprobed,
                                                      monkeypatch):
    """One cap for both: the class can't matter, nothing is left undecided —
    refused over the cap (the upload goes) and accepted under it, exactly
    as before there were two."""
    monkeypatch.setenv("CLEO_MAX_MINUTES_LIGHT", "30")
    r = _post(client, duration=str(31 * 60))
    assert (r.status_code, r.json()) == (413, _too_long(30))
    assert storage.head(ANON_KEY) is None
    r = _post(client, key=KEY, duration=str(29 * 60))
    assert r.status_code == 200, r.text
    settings = store.get(r.json()["job_id"]).settings
    assert UNDECIDED not in settings
    assert settings["_max_seconds"] == 29 * 60 + accounts.TRUE_UP_TOLERANCE_S


@pytest.mark.parametrize("picture", [LIGHT, HEAVY, None],
                         ids=["light", "heavy", "no-picture"])
def test_a_probe_that_read_the_file_decides_at_once(client, upload, picture):
    """Only a probe that read nothing leaves the class open — one that
    read no picture (an audio-less clip's header, say) is heavy."""
    upload.seconds, upload.picture = 10 * 60.0, picture
    r = _post(client)
    assert r.status_code == 200, r.text
    assert UNDECIDED not in store.get(r.json()["job_id"]).settings


def test_the_client_cannot_leave_the_class_open(client, upload):
    upload.seconds, upload.picture = 45 * 60.0, HEAVY
    r = client.post("/jobs", data={"settings": '{"%s": true}' % UNDECIDED,
                                   "storage_key": ANON_KEY})
    assert (r.status_code, r.json()) == (413, _too_long(30))


def _undecided_job(monkeypatch, seconds, picture, measure=False,
                   duration=0.0):
    """A job POST /jobs left undecided, its local copy `seconds` long
    with this picture (the WP1 and the worker's probes)."""
    settings = {UNDECIDED: True, **({"_measure_length": True}
                                    if measure else {})}
    job = store.create(None, settings, source_key=ANON_KEY,
                       duration=duration)
    monkeypatch.setattr(M, "_probe_duration", lambda p: seconds)
    monkeypatch.setattr(M, "_probe_streams", lambda p: M._Streams(
        (True, True), picture=picture))
    return job


def _streams_of(picture):
    """ffprobe's stream list of a file with this picture (what the
    Modal container reports with the length it measured)."""
    if picture is None:
        return [AUDIO]
    return [_video(1920, picture.short_side,
                   f"{picture.fps}/1", f"{picture.fps}/1"), AUDIO]


def _undecided_gates(job, seconds, picture, monkeypatch):
    """The WP1 gate, the queue worker's on a local copy, and on a length
    and picture measured on Modal: each one's settings, or its
    refusal."""
    real_get = task_worker._get
    monkeypatch.setattr(task_worker, "_get", lambda name: (
        (lambda p: seconds) if name == "probe_duration" else real_get(name)))
    out = []
    for gate in (lambda: M._length_gate(job, "in.mov", lambda *a: None),
                 lambda: task_worker._length_gate(None, job, "in.mov",
                                                  lambda *a: None),
                 lambda: task_worker._length_gate(
                     None, job, "", lambda *a: None,
                     measured=(seconds, _streams_of(picture)))):
        try:
            out.append(gate())
        except (M.AnalysisRefused, task_worker.AnalysisRefused) as e:
            out.append((e.code, e.params))
    return out


@pytest.mark.parametrize("measure", [False, True], ids=["known", "measured"])
def test_the_gate_decides_an_undecided_class_light(monkeypatch, measure):
    job = _undecided_job(monkeypatch, 45 * 60.0, LIGHT, measure,
                         duration=0.0 if measure else 45 * 60.0)
    for got in _undecided_gates(job, 45 * 60.0, LIGHT, monkeypatch):
        assert got[length_cap.LIGHT_KEY] is True
        assert UNDECIDED not in got
        assert got["_max_seconds"] == (2700 + accounts.TRUE_UP_TOLERANCE_S
                                       if measure else 3601)


@pytest.mark.parametrize("picture,seconds,minutes", [
    (HEAVY, 45 * 60.0, 30), (None, 45 * 60.0, 30), (LIGHT, 61 * 60.0, 60)],
    ids=["heavy", "no-picture", "light-too-long"])
@pytest.mark.parametrize("measure", [False, True], ids=["known", "measured"])
def test_the_gate_refuses_an_undecided_upload_by_its_class(
        monkeypatch, picture, seconds, minutes, measure):
    job = _undecided_job(monkeypatch, seconds, picture, measure,
                         duration=0.0 if measure else seconds)
    assert _undecided_gates(job, seconds, picture, monkeypatch) == [
        ("video_too_long", {"max_minutes": minutes})] * 3


def test_the_gate_takes_the_admitted_length_when_it_cant_measure(
        monkeypatch):
    """The local copy's length can't be read: the length POST /jobs
    admitted (the browser's) is judged by the class instead."""
    job = _undecided_job(monkeypatch, None, HEAVY, duration=45 * 60.0)
    with pytest.raises(M.AnalysisRefused) as e:
        M._length_gate(job, "in.mov", lambda *a: None)
    assert e.value.params == {"max_minutes": 30}
    real_get = task_worker._get
    monkeypatch.setattr(task_worker, "_get", lambda name: (
        (lambda p: None) if name == "probe_duration" else real_get(name)))
    with pytest.raises(task_worker.AnalysisRefused) as e:
        task_worker._length_gate(None, job, "in.mov", lambda *a: None)
    assert e.value.params == {"max_minutes": 30}


def test_wp1_analysis_of_an_unprobed_light_upload(client, unprobed, r2,
                                                  monkeypatch):
    """End to end on the WP1 path: POST /jobs's probe reads nothing, the
    browser said 45 minutes; the analysis reads a light picture on its
    copy and analyses it all."""
    r = _post(client, duration=str(45 * 60))
    job_id = r.json()["job_id"]
    monkeypatch.setattr(M, "_probe_duration", lambda p: 45 * 60.0)
    monkeypatch.setattr(M, "_probe_streams", lambda p: M._Streams(
        (True, True), picture=LIGHT))
    analysed = []

    def analyze(input_path, output_dir, settings, **kw):
        analysed.append(dict(settings))
        return analysis_result(output_dir, 30.0)
    monkeypatch.setattr(M, "analyze_only", analyze)
    monkeypatch.setattr(M.media, "get_file",
                        lambda key, path, **kw: Path(path).write_bytes(b"v"))
    M._run_analyze_inner(job_id)
    assert store.get(job_id).status == "awaiting_review"
    assert analysed == [{length_cap.LIGHT_KEY: True,
                         "_max_seconds": 2700 + accounts.TRUE_UP_TOLERANCE_S}]
    assert store.get(job_id).settings[length_cap.LIGHT_KEY] is True


def test_wp1_refuses_an_unprobed_heavy_upload_after_reading_it(
        client, unprobed, r2, monkeypatch):
    r = _post(client, duration=str(45 * 60))
    job_id = r.json()["job_id"]
    monkeypatch.setattr(M, "_probe_duration", lambda p: 45 * 60.0)
    monkeypatch.setattr(M, "_probe_streams", lambda p: M._Streams(
        (True, True), picture=HEAVY))
    monkeypatch.setattr(M, "analyze_only", lambda **kw: pytest.fail(
        "analysed"))
    monkeypatch.setattr(M.media, "get_file",
                        lambda key, path, **kw: Path(path).write_bytes(b"v"))
    M._run_analyze_inner(job_id)
    job = store.get(job_id)
    assert (job.status, job.error_code, job.error_params) == (
        "error", "video_too_long", {"max_minutes": 30})


def test_the_container_reports_the_picture_of_its_copy(tmp_path):
    """What the Modal container hands the gate with the length:
    ffprobe's streams of its copy, read like the header probe's."""
    if not _ffmpeg() or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg/ffprobe not installed")
    clip = _clip(tmp_path / "clip.mp4", 1920, 1080, 30, 90)
    pic = length_cap.picture_of(length_cap.probe_streams(str(clip)))
    assert (pic.short_side, pic.fps) == pytest.approx((1080, 30))
    assert length_cap.probe_streams(str(tmp_path / "gone.mp4")) is None
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"not a video")
    assert length_cap.picture_of(length_cap.probe_streams(str(junk))) is None


# ── POST /jobs: a body upload (probed here) ──────────────────────────


@pytest.mark.parametrize("picture,status", [(LIGHT, 200), (HEAVY, 413),
                                            (None, 413)])
def test_a_body_upload_is_judged_by_its_probe(client, monkeypatch, picture,
                                              status):
    monkeypatch.setattr(M, "_probe_duration", lambda p: 40 * 60.0)
    monkeypatch.setattr(M, "_probe_streams", lambda p: M._Streams(
        (True, True), picture=picture))
    r = client.post("/jobs", data={"settings": "{}"},
                    files={"file": ("a.mp4", b"v" * 64, "video/mp4")})
    assert r.status_code == status, r.text
    if status == 413:
        assert r.json() == _too_long(30)
        assert store.list_all() == []
    else:
        assert store.get(r.json()["job_id"]).settings[
            length_cap.LIGHT_KEY] is True


# ── the analysis-time length gate ────────────────────────────────────


def _measured_job(light: bool, seconds: float, monkeypatch):
    settings = {"_measure_length": True,
                **({length_cap.LIGHT_KEY: True} if light else {})}
    job = store.create(None, settings, source_key=ANON_KEY)
    monkeypatch.setattr(M, "_probe_duration", lambda p: seconds)
    return job


def _gates(job, seconds, monkeypatch):
    """The WP1 gate, the queue worker's on a local copy and on a length
    measured on Modal: each one's settings, or its refusal."""
    real_get = task_worker._get
    monkeypatch.setattr(task_worker, "_get", lambda name: (
        (lambda p: seconds) if name == "probe_duration" else real_get(name)))
    out = []
    for gate in (lambda: M._length_gate(job, "in.mov", lambda *a: None),
                 lambda: task_worker._length_gate(None, job, "in.mov",
                                                  lambda *a: None),
                 lambda: task_worker._length_gate(None, job, "",
                                                  lambda *a: None,
                                                  measured=(seconds,))):
        try:
            out.append(gate())
        except (M.AnalysisRefused, task_worker.AnalysisRefused) as e:
            out.append((e.code, e.params))
    return out


def test_the_gate_lets_a_long_light_upload_through(monkeypatch):
    job = _measured_job(True, 45 * 60.0, monkeypatch)
    for got in _gates(job, 45 * 60.0, monkeypatch):
        assert got == {length_cap.LIGHT_KEY: True,
                       "_max_seconds": 2700 + accounts.TRUE_UP_TOLERANCE_S}


@pytest.mark.parametrize("light,seconds,minutes", [
    (True, 61 * 60.0, 60), (False, 31 * 60.0, 30), (False, 45 * 60.0, 30)])
def test_the_gate_refuses_with_the_cap_that_applied(monkeypatch, light,
                                                    seconds, minutes):
    job = _measured_job(light, seconds, monkeypatch)
    assert _gates(job, seconds, monkeypatch) == [
        ("video_too_long", {"max_minutes": minutes})] * 3


@pytest.mark.parametrize("light,cap", [(True, 3601), (False, 1801)])
def test_the_gate_caps_every_job_by_its_class(monkeypatch, light, cap):
    """A job whose length POST /jobs knew: no measuring, the cap of its
    class (a job from before the cap: no _max_seconds yet)."""
    job = store.create(None, {length_cap.LIGHT_KEY: True} if light else {},
                       source_key=ANON_KEY)
    for got in _gates(job, 99999.0, monkeypatch):
        assert got["_max_seconds"] == cap


def test_wp1_analysis_of_a_long_light_upload(client, upload, r2,
                                             monkeypatch):
    """End to end on the WP1 path: unknown length at POST /jobs, the
    worker measures 45 minutes of a light source and analyses it."""
    upload.seconds = None
    r = _post(client)
    job_id = r.json()["job_id"]
    monkeypatch.setattr(M, "_probe_duration", lambda p: 45 * 60.0)
    analysed = []

    def analyze(input_path, output_dir, settings, **kw):
        analysed.append(dict(settings))
        return analysis_result(output_dir, 30.0)
    monkeypatch.setattr(M, "analyze_only", analyze)
    monkeypatch.setattr(M.media, "get_file",
                        lambda key, path, **kw: Path(path).write_bytes(b"v"))
    M._run_analyze_inner(job_id)
    assert store.get(job_id).status == "awaiting_review"
    assert analysed == [{length_cap.LIGHT_KEY: True,
                         "_max_seconds": 2700 + accounts.TRUE_UP_TOLERANCE_S}]


# ── what follows from the per-job cap ────────────────────────────────


@pytest.mark.parametrize("light,cap", [(True, 3601.0), (False, 1801.0)])
def test_the_modal_deadline_of_an_unmeasured_job(monkeypatch, light, cap):
    """CLEO_EXECUTOR_INGEST=modal: without a charged length the call's
    deadline is reckoned from the job's cap — its class's."""
    seen = {}

    def analyze(**kw):
        seen.update(kw)
        seen["deadline"] = executor_modal.deadline_s(kw["seconds"],
                                                     kw["size"])
        raise RuntimeError("stop here")
    monkeypatch.setattr(executor_modal, "analyze", analyze)
    settings = {"_measure_length": True,
                **({length_cap.LIGHT_KEY: True} if light else {})}
    job = store.create(None, settings, source_key=ANON_KEY)

    class Task:
        payload = {"size": 2e9}
        id, attempts = 1, 1

    class Ctx:
        task = Task()

        @staticmethod
        def cancelled():
            return False
    with pytest.raises(RuntimeError, match="stop here"):
        task_worker._analyze_remote(Ctx(), job, ANON_KEY, "r2",
                                    lambda *a: None, None, False)
    assert seen["seconds"] == cap
    assert seen["settings"]["_max_seconds"] == cap
    # 900 s + 3 × the length + 120 s per GB, at most Modal's 2 h + 5 min
    assert seen["deadline"] == min(900 + 3 * cap + 120 * 2, 7500)
    assert seen["deadline"] == (7500 if light else 6543)


@pytest.mark.parametrize("settings,limit", [
    ({length_cap.LIGHT_KEY: True}, 2 * 3600 + 60),
    ({}, 2 * 1800 + 60),
])
def test_the_timeline_guard_of_an_unknown_length(settings, limit):
    """A source of unknown length counts as long as its class's cap."""
    M._check_timeline_length([(0.0, limit - 1.0)], 0.0, settings)
    with pytest.raises(M.ApiRefusal) as e:
        M._check_timeline_length([(0.0, limit + 1.0)], 0.0, settings)
    assert e.value.extra == {"max_seconds": limit}
    # a known length decides as before: 2 × 60 s + 60 s
    M._check_timeline_length([(0.0, 179.0)], 60.0, settings)
    with pytest.raises(M.ApiRefusal):
        M._check_timeline_length([(0.0, 181.0)], 60.0, settings)
