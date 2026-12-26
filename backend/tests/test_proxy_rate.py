"""The proxy has at most 30 frames a second (pipeline.proxy_step): of a
faster video every n-th frame, frame k at exactly the time of the video's
frame k * n, however the upload was timed; up to 30 fps it is what it
always was. The clips here have their frame's number painted in."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from backend import media, pipeline
from backend.jobs import Job
from src.ffmpeg_utils import get_ffmpeg_path, get_ffprobe_path

FF, FP = get_ffmpeg_path(), get_ffprobe_path()
W, H, BARS = 320, 180, 10


def clip(path: Path, rate: str, n: int, *more: str, vf: str = "null",
         audio: tuple[str, ...] = ("-c:a", "aac")) -> Path:
    """`n` frames at `rate`, frame i with i as BARS black or white bars."""
    bar = W // BARS
    frames = bytearray()
    for i in range(n):
        f = np.full((H, W), 90, np.uint8)
        for b in range(BARS):
            f[:, b * bar:(b + 1) * bar] = 235 if i >> b & 1 else 16
        frames += f.tobytes()
    subprocess.run([
        FF, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray",
        "-s", f"{W}x{H}", "-r", rate, "-i", "pipe:0",
        "-f", "lavfi", "-i", "sine=f=440:r=48000", "-vf", vf,
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        *more, *audio, "-shortest", str(path)],
        input=bytes(frames), check=True)
    return path


def frames_of(path: Path | str) -> list[tuple[float, int]]:
    """[(time, the number painted in)] of every frame."""
    times = json.loads(subprocess.run(
        [FP, "-v", "error", "-select_streams", "v:0", "-show_entries",
         "frame=pts_time", "-of", "json", str(path)],
        capture_output=True, check=True).stdout)["frames"]
    raw = subprocess.run(
        [FF, "-v", "error", "-i", str(path), "-map", "0:v:0", "-fps_mode",
         "passthrough", "-vf",
         f"crop=iw:ih/4:0:ih*3/8,scale={BARS}:1:flags=area,format=gray",
         "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    rows = np.frombuffer(raw, np.uint8).reshape(-1, BARS)
    assert len(rows) == len(times)
    return [(float(t["pts_time"]),
             sum(1 << b for b in range(BARS) if r[b] > 125))
            for t, r in zip(times, rows)]


def _video_s(path: Path) -> float:
    return float(subprocess.run(
        [FP, "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, check=True).stdout)


def packets(path: Path | str) -> list[tuple[str, str]]:
    """The sound's packets: time and checksum."""
    out = json.loads(subprocess.run(
        [FP, "-v", "error", "-select_streams", "a:0", "-show_packets",
         "-show_entries", "packet=pts_time,data_hash", "-show_data_hash",
         "md5", "-of", "json", str(path)],
        capture_output=True, check=True).stdout)["packets"]
    return [(p["pts_time"], p["data_hash"]) for p in out]


def assert_every_nth(proxy: Path | str, mezz: Path | str, n: int) -> None:
    got, want = frames_of(proxy), frames_of(mezz)[::n]
    assert [i for _, i in got] == [i for _, i in want]
    assert [t for t, _ in got] == pytest.approx([t for t, _ in want],
                                                abs=2e-6)


@pytest.fixture(autouse=True)
def playback_on(monkeypatch):
    monkeypatch.setenv("CLEO_PROXY_VIDEO", "direct")


@pytest.mark.parametrize("fps,step,made", [
    (23.976, 1, 23.976), (29.97, 1, 29.97), (30.0, 1, 30.0), (30.03, 1, 30.03),
    (48.0, 2, 24.0), (50.0, 2, 25.0), (59.9401, 2, 29.97), (60.0, 2, 30.0),
    (90.0, 3, 30.0), (120.0, 4, 30.0), (None, 1, None),
])
def test_the_step(fps, step, made):
    assert pipeline.proxy_step(fps) == step
    if made:
        assert fps / step == pytest.approx(made, abs=1e-3)
        assert fps / step <= media.PROXY_MAX_FPS


@pytest.mark.parametrize("rate,n,made", [
    ("50", 2, 25), ("60000/1001", 2, 30000 / 1001), ("60", 2, 30),
])
def test_a_fast_upload(tmp_path, rate, n, made):
    """Out of the normalize's own pass (True), in both ways of asking."""
    src = clip(tmp_path / "in.mp4", rate, 121)
    norm, proxy = tmp_path / "normalized.mp4", tmp_path / "proxy.mp4"
    seen: list[float | None] = []
    assert pipeline._normalize_orientation(
        str(src), str(norm), proxy_path=str(proxy), cfr_rate=rate,
        progress=seen.append)
    assert [i for _, i in frames_of(norm)] == list(range(121))
    assert_every_nth(proxy, norm, n)
    assert pipeline._is_cfr(str(proxy), made)
    # (an odd number of frames: the last one is shown as long as the others)
    assert 0 <= _video_s(proxy) - _video_s(norm) <= (n - 1) / eval(rate) + 1e-5
    assert packets(proxy) == packets(norm) == packets(src)
    # the normalized video is the one made without a proxy
    alone = tmp_path / "alone.mp4"
    pipeline._normalize_orientation(str(src), str(alone), cfr_rate=rate)
    assert alone.read_bytes() == norm.read_bytes()
    # and a pass of its own makes the same proxy frames
    own = tmp_path / "own.mp4"
    assert pipeline._make_proxy(str(norm), str(own))
    assert_every_nth(own, norm, n)
    assert packets(own) == packets(norm)


def test_a_phones_uneven_timing_and_the_length_cap(tmp_path):
    """60 fps whose frame times wobble, cut at 1.5 s: the normalize holds
    and drops frames to make it even — the proxy follows its result."""
    src = clip(tmp_path / "in.mp4", "60", 120, "-fps_mode", "passthrough",
               "-video_track_timescale", "90000",
               vf="settb=1/90000,setpts='(N/60+if(gt(N,20),0.011*mod(N,4),0))/TB'")
    norm, proxy = tmp_path / "normalized.mp4", tmp_path / "proxy.mp4"
    assert pipeline._normalize_orientation(
        str(src), str(norm), proxy_path=str(proxy), cfr_rate="60",
        max_seconds=1.5)
    numbers = [i for _, i in frames_of(norm)]
    assert len(numbers) == 90 and numbers != list(range(90))
    assert_every_nth(proxy, norm, 2)


def _analyze(monkeypatch, src: Path, job: Path, settings=None) -> dict:
    from types import SimpleNamespace

    import backend.llm as llm
    monkeypatch.setattr(pipeline, "analyze_video", lambda video_path, **kw: SimpleNamespace(
        segments=[(0.35, 0.95), (1.25, 1.9)], subtitles=[], duration=2.0,
        language="en", scene_events=[]))
    monkeypatch.setattr(llm, "cleanup_transcript", lambda subs, language=None: {})
    return pipeline.analyze_only(str(src), str(job), settings or {})


def test_an_upload_without_a_rate_to_trust(tmp_path, monkeypatch):
    """A bursty screen recording on a 60 fps grid (cfr_rate_of: None): its
    mezz is constant at 60, frames held; the proxy is made from that file."""
    keep = "+".join(f"eq(mod(n\\,16)\\,{r})" for r in (0, 2, 4, 5, 8, 10, 12, 15))
    src = clip(tmp_path / "in.mp4", "60", 120, "-fps_mode", "vfr",
               vf=f"select='{keep}'")
    assert pipeline.cfr_rate_of(str(src)) is None
    res = _analyze(monkeypatch, src, tmp_path / "job")
    assert (res["mezz_fps"], res["proxy_fps"]) == (60.0, 30.0)
    assert_every_nth(tmp_path / "job" / "proxy.mp4", res["normalized_path"], 2)


@pytest.mark.parametrize("rate,fps,proxy_fps", [
    ("60000/1001", 59.9401, 29.97), ("60", 60.0, 30.0), ("120", 60.0, 30.0),
    ("30", 30.0, 30.0), ("25", 25.0, 25.0),
])
def test_the_analysis_says_the_proxys_rate(tmp_path, monkeypatch, rate, fps, proxy_fps):
    """… and makes no preview; the job hands it on beside the video's own."""
    res = _analyze(monkeypatch, clip(tmp_path / "in.mp4", rate, int(2.2 * eval(rate))),
                   tmp_path / "job")
    assert (res["mezz_fps"], res["proxy_fps"], res["preview_path"]) == (fps, proxy_fps, None)
    job = Job(id="0123456789ab", input_path="", proxy_key="jobs/0123456789ab/proxy.mp4",
              **{k: v for k, v in pipeline.analysis_fields(res).items()
                 if k in ("mezz_fps", "mezz_cfr", "proxy_fps")})
    d = job.to_dict()
    assert (d["fps"], d["proxy_fps"], d["has_proxy"]) == (fps, proxy_fps, True)
    assert job.plays_proxy()


def test_smartcams_reframed_video(tmp_path, monkeypatch):
    monkeypatch.setenv("CLEO_CACHE_DIR", str(tmp_path / "cache"))
    src = clip(tmp_path / "in.mp4", "60", 125)
    res = _analyze(monkeypatch, src, tmp_path / "job",
                   {"smartcam_enabled": True, "smartcam_format": "portrait"})
    assert res["normalized_path"].endswith("normalized_smartcam.mp4")
    assert (res["mezz_fps"], res["proxy_fps"]) == (60.0, 30.0)
    mezz = frame_times(res["normalized_path"])
    assert frame_times(tmp_path / "job" / "proxy.mp4") == pytest.approx(mezz[::2], abs=2e-6)


def frame_times(path) -> list[float]:
    out = json.loads(subprocess.run(
        [FP, "-v", "error", "-select_streams", "v:0", "-show_entries",
         "frame=pts_time", "-of", "json", str(path)],
        capture_output=True, check=True).stdout)["frames"]
    return [float(f["pts_time"]) for f in out]


def test_with_playback_off_the_proxy_keeps_every_frame(tmp_path, monkeypatch):
    """Without direct playback the previews cut from the proxy are all
    anybody sees, so it stays as fast as the video — and the first one is
    made."""
    monkeypatch.delenv("CLEO_PROXY_VIDEO")
    res = _analyze(monkeypatch, clip(tmp_path / "in.mp4", "60", 125), tmp_path / "job")
    assert (res["mezz_fps"], res["proxy_fps"]) == (60.0, 60.0)
    assert_every_nth(tmp_path / "job" / "proxy.mp4", res["normalized_path"], 1)
    assert Path(res["preview_path"]).is_file()
    job = Job(id="0123456789ab", input_path="", mezz_fps=60.0, proxy_fps=60.0,
              proxy_key="jobs/0123456789ab/proxy.mp4")
    assert not job.plays_proxy() and not job.to_dict()["has_proxy"]


def test_a_preview_cut_from_it(tmp_path):
    """The way out for a player without the proxy. Parts that begin and
    end on odd frames of a 60 fps video: each begins at the sum of the
    lengths before it, shows only frames of its own part, at the time of
    that frame, and has the sound of a preview cut from the full video."""
    src = clip(tmp_path / "in.mp4", "60", 240)
    norm, proxy = tmp_path / "normalized.mp4", tmp_path / "proxy.mp4"
    assert pipeline._normalize_orientation(
        str(src), str(norm), proxy_path=str(proxy), cfr_rate="60")
    parts = [(21 / 60, 57 / 60), (91 / 60, 131 / 60), (180 / 60, 235 / 60)]
    out, full = tmp_path / "preview.mp4", tmp_path / "full.mp4"
    assert pipeline.preview_source(str(norm)) == str(proxy)
    pipeline._ffmpeg_cuts_preview(pipeline.preview_source(str(norm)), parts, str(out))
    pipeline._ffmpeg_cuts_preview(str(norm), parts, str(full))
    frames = frames_of(out)
    begins = 0.0
    for a, b in parts:
        own = [(t, i) for t, i in frames if begins - 1e-6 <= t < begins + b - a - 1e-6]
        # its first picture (every clip is shown a hair late)
        assert own[0][0] - begins < 1 / 60 + pipeline._PREVIEW_LATE_S + 4e-5
        for t, i in own:
            assert a - 1e-6 <= i / 60 < b - 1e-6         # nothing that was cut
            assert t - begins == pytest.approx(i / 60 - a, abs=1.2e-4)
        assert len(own) >= round((b - a) * 30) - 1
        begins += b - a
    assert packets(out) == packets(full)


def test_a_fast_upload_from_the_analysis_to_the_way_out(client, tmp_path, monkeypatch):
    """The real analysis and the real preview build: the project says both
    rates and has a proxy to play; three saved cuts encode nothing; a tab
    that knows no proxy_fps asks for the preview and gets the saved cut."""
    from types import SimpleNamespace

    import backend.main as M
    from backend.jobs import store
    monkeypatch.setattr(pipeline, "analyze_video", lambda video_path, **kw: SimpleNamespace(
        segments=[(0.0, 2.0)], subtitles=[], duration=2.0, language="en",
        scene_events=[]))
    built = []
    real = pipeline._ffmpeg_cuts_preview
    monkeypatch.setattr(pipeline, "_ffmpeg_cuts_preview",
                        lambda *a, **kw: (built.append(a[1]), real(*a, **kw))[1])
    job_id = store.create(str(clip(tmp_path / "v.mp4", "60", 122)), {}).id
    M._run_analyze_inner(job_id)
    j = client.get(f"/jobs/{job_id}").json()
    assert (j["fps"], j["proxy_fps"], j["has_proxy"], j["preview_version"]) == (
        60.0, 30.0, True, 0)
    job = store.get(job_id)
    here = {k: tmp_path / f"{k}.mp4" for k in ("mezz", "proxy", "preview")}
    for name, key in (("mezz", job.mezz_key), ("proxy", job.proxy_key)):
        media.get_file(key, here[name], store=media.store_of(job))
    assert_every_nth(here["proxy"], here["mezz"], 2)
    rev = j["edit_rev"]
    for last in (50, 60, 71):
        r = client.post(f"/jobs/{job_id}/edit-segments", json={
            "segments": [{"start": 21 / 60, "end": last / 60}], "base_rev": rev,
            "rev": rev + 1})
        assert (r.status_code, r.json()["proxy_fps"]) == (200, 30.0), r.text
        rev += 1
    assert M._settle_preview_builds(10) and built == []
    assert client.post(f"/jobs/{job_id}/preview").json()["preview_status"] == "building"
    assert M._settle_preview_builds(60) and len(built) == 1
    job = store.get(job_id)
    media.get_file(job.preview_key, here["preview"], store=media.store_of(job))
    shown = frames_of(here["preview"])
    assert [i for _, i in shown] == list(range(22, 71, 2))
    assert [t for t, _ in shown] == pytest.approx(
        [(i - 21) / 60 for i in range(22, 71, 2)], abs=1e-4)
