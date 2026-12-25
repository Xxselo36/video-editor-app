"""The export's quality (owner, Dec 2026): 720p or 1080p, offered only up
to the video's own; 1080p unless the video is smaller. No 4K: who still
asks for it (an old tab) gets a 1080p export.

  - exports.py: which qualities a job offers (its mezz's size,
    video_size; a job without one: 720p and 1080p), the default, how a
    request is read (capped at the video's own, an unknown value
    refused) and the short side a render scales to.
  - POST /jobs/{id}/render {"quality"}: kept on the job (render_quality),
    the render gets `out_short` only below the mezz's size; the instant
    export only at the mezz's size; render_started_at is written when
    the render leaves the line.
  - The analysis records the sizes; the v2 encode scales in its pass.

Renders are faked at pipeline.render_to_keys (test_ux11_exports'
FakeRender), except the real ffmpeg pass at the end."""
from __future__ import annotations

import inspect
import json
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import backend.main as M
from backend import captions_v2, exports, pipeline
from backend.jobs import store
from test_ux11_exports import (  # noqa: F401  (fixtures)
    _review_job, _settled, _spec_done, render, spec_on)


def _job(size):
    return SimpleNamespace(video_size=size)


# ── exports.py ──────────────────────────────────────────────────────


@pytest.mark.parametrize("size, offered, default", [
    ([1080, 1920], ["720", "1080"], "1080"),         # a phone's 1080p
    ([1920, 1080], ["720", "1080"], "1080"),
    ([2160, 3840], ["720", "1080"], "1080"),         # a 4K mezz of before
    ([1072, 1906], ["720", "1080"], "1080"),         # a little under 1080
    ([720, 1280], ["720"], "720"),                   # a 720p original
    ([360, 640], ["720"], "720"),                    # smaller: its own size
    ([886, 1920], ["720"], "720"),                   # wider than 16:9 (a
    ([1920, 810], ["720"], "720"),                   # phone's screen): 720p
    ([1440, 1080], ["720", "1080"], "1080"),
    (None, ["720", "1080"], "1080"),                 # analysed before the sizes
    ("bad", ["720", "1080"], "1080"),
])
def test_the_qualities_a_job_offers(size, offered, default):
    job = _job(size)
    assert exports.export_qualities(job) == offered
    assert exports.default_quality(job) == default


@pytest.mark.parametrize("size, offered", [
    ([1920, 810], ["720", "1080"]), ([810, 1920], ["720", "1080"]),
    ([1920, 1080], ["720", "1080"]), ([1440, 1080], ["720", "1080"]),
    ([1706, 720], ["720"]), ([1280, 536], ["720"]), ([1024, 576], ["720"]),
    (None, ["720", "1080"]),
])
def test_a_film_whose_pixels_were_made_square(size, offered):
    """Behind a lens that squeezes 1920 x 1080 pixels are 1920 x 810 square
    ones (job.made_square): that is its 1080p still, as it is, and its 720p
    scaled down like any."""
    job = SimpleNamespace(video_size=size, made_square=True)
    assert exports.export_qualities(job) == offered
    assert exports.pick_quality(job, None) == offered[-1]
    if size and min(size) == 810:
        assert exports.out_short_side(job, "1080") is None
        assert exports.is_own_size(job, "1080")
        assert exports.out_short_side(job, "720") == 720


def test_a_request_is_capped_at_the_videos_own():
    phone = _job([1080, 1920])
    assert exports.pick_quality(phone, None) == "1080"
    assert exports.pick_quality(phone, "720") == "720"
    assert exports.pick_quality(_job([720, 1280]), "1080") == "720"
    for bad in ("480", "", "max", 1080.5):
        with pytest.raises(ValueError):
            exports.pick_quality(phone, bad)


@pytest.mark.parametrize("asked", ["2160", 2160, "2160p", "4k", " 4K "])
def test_4k_is_a_1080p_export(asked):
    """No quality any more, and no error for a page that still offers it:
    1080p, also from a 4K mezz (scaled down) — or the video's own."""
    assert "2160" not in exports.QUALITIES
    for size, quality, short in (([1080, 1920], "1080", None),
                                 ([2160, 3840], "1080", 1080),
                                 ([720, 1280], "720", None),
                                 (None, "1080", 1080)):
        job = _job(size)
        assert exports.pick_quality(job, asked) == quality
        assert exports.out_short_side(job, quality) == short


def test_the_render_scales_only_below_the_mezz():
    assert exports.out_short_side(_job([1080, 1920]), "720") == 720
    assert exports.out_short_side(_job([1080, 1920]), "1080") is None
    assert exports.out_short_side(_job([2160, 3840]), "1080") == 1080
    assert exports.out_short_side(_job([720, 1280]), "720") is None
    assert exports.out_short_side(_job(None), "720") == 720
    # a size nobody recorded: at most the quality (it never scales up)
    assert exports.out_short_side(_job(None), "1080") == 1080
    assert exports.out_short_side(_job([1080, 1920]), None) is None


def test_scaled_size_is_even_and_never_larger():
    assert pipeline.scaled_size(1080, 1920, 720) == (720, 1280)
    assert pipeline.scaled_size(1920, 1080, 720) == (1280, 720)
    assert pipeline.scaled_size(3840, 2160, 1080) == (1920, 1080)
    assert pipeline.scaled_size(1080, 1350, 720) == (720, 900)
    assert pipeline.scaled_size(1081, 1921, 720) == (720, 1280)
    assert pipeline.scaled_size(640, 360, 720) == (640, 360)


# ── POST /render ────────────────────────────────────────────────────


def _export(client, job_id, **body):
    r = client.post(f"/jobs/{job_id}/render",
                    json={"subtitles": [], "client": "v2", **body})
    assert r.status_code == 200, r.text
    return r.json()


def test_the_job_says_what_it_offers(client):
    job = _review_job(video_size=[1080, 1920])
    out = client.get(f"/jobs/{job.id}").json()
    assert out["export_qualities"] == ["720", "1080"]
    assert out["export_quality_default"] == "1080"
    assert out["render_quality"] is None and out["render_started_at"] is None


def test_720p_scales_the_render_down(client, render):
    job = _review_job(video_size=[1080, 1920])
    before = time.time()
    out = _export(client, job.id, quality="720")
    assert out["render_quality"] == "720"
    assert _settled(job.id, "done")
    [call] = render.calls
    assert call["out_short"] == 720
    cur = store.get(job.id)
    assert cur.render_quality == "720"
    assert cur.render_started_at is not None and cur.render_started_at >= before
    assert client.get(f"/jobs/{job.id}").json()["render_quality"] == "720"


@pytest.mark.parametrize("quality", [None, "1080", "2160"])
def test_1080p_and_above_render_at_the_mezz_size(client, render, quality):
    job = _review_job(video_size=[1080, 1920])
    _export(client, job.id, **({"quality": quality} if quality else {}))
    assert _settled(job.id, "done")
    [call] = render.calls
    assert "out_short" not in call
    assert store.get(job.id).render_quality == "1080"     # no 4K


def test_an_unknown_quality_is_refused(client, render):
    job = _review_job(video_size=[1080, 1920])
    r = client.post(f"/jobs/{job.id}/render",
                    json={"subtitles": [], "client": "v2", "quality": "8k"})
    assert r.status_code == 400
    assert store.get(job.id).status == "awaiting_review" and not render.calls


def test_a_new_export_forgets_the_last_start(client, render):
    job = _review_job(video_size=[1080, 1920], render_started_at=123.0)
    _export(client, job.id, quality="720")
    assert _settled(job.id, "done")
    assert store.get(job.id).render_started_at > 123.0


def test_instant_export_only_at_the_mezz_size(client, render, spec_on):
    job = _review_job(video_size=[1080, 1920])
    assert M._maybe_speculate(job.id) and _spec_done(job.id)
    units = exports.analysis_units(store.get(job.id))
    out = _export(client, job.id, subtitles=units, quality="720")
    assert out["instant"] is False
    assert _settled(job.id, "done")
    assert render.calls[-1]["out_short"] == 720


def test_instant_export_keeps_the_quality(client, render, spec_on):
    job = _review_job(video_size=[1080, 1920])
    assert M._maybe_speculate(job.id) and _spec_done(job.id)
    units = exports.analysis_units(store.get(job.id))
    out = _export(client, job.id, subtitles=units, quality="1080")
    assert out["instant"] is True and out["render_quality"] == "1080"
    assert len(render.calls) == 1                         # the speculative one


# ── the analysis and the encode ─────────────────────────────────────


def test_the_analysis_fields_carry_the_sizes():
    res = {"mezz_fps": 30.0, "source_size": [3840, 2160], "video_size": [1920, 1080],
           "made_square": True}
    out = pipeline.analysis_fields(res)
    assert out["source_size"] == [3840, 2160] and out["video_size"] == [1920, 1080]
    assert out["made_square"] is True


def test_a_job_that_asked_for_4k_is_analysed_at_1080p(tmp_path,
                                                      monkeypatch):
    """POST /jobs stores 1080 whatever was asked for (test_wp1_api.py);
    one stored before that gets a 1080p mezz too."""
    biggest = inspect.signature(
        pipeline._normalize_orientation).parameters["max_side"].default
    asked: list[int] = []

    class Enough(Exception):
        pass

    def normalize(src, dst, max_side=biggest, **kw):
        asked.append(max_side)
        raise Enough
    monkeypatch.setattr(pipeline, "_streams_for",
                        lambda p: SimpleNamespace(audio=None))
    monkeypatch.setattr(pipeline, "_precheck_audio", lambda *a, **k: {})
    monkeypatch.setattr(pipeline, "cfr_rate_of", lambda p: None)
    monkeypatch.setattr(pipeline, "_normalize_orientation", normalize)
    for resolution in ("1080", "2160", "4k", None):
        with pytest.raises(Enough):
            pipeline.analyze_only("in.mp4", str(tmp_path),
                                  {"resolution": resolution})
    assert asked == [1920] * 4


def _clip(path, size="320x180", seconds=2.0):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc2=size={size}:rate=30:duration={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-shortest", str(path)], check=True)
    return path


def _size(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                        "-show_entries", "stream=width,height", "-of", "json",
                        str(path)], capture_output=True, text=True, check=True)
    s = json.loads(r.stdout)["streams"][0]
    return s["width"], s["height"]


SPEC = {"v": 1, "engine": "v2", "style": {"presetId": "none", "overrides": {}},
        "language": "en", "words": [], "fonts": []}


def test_the_v2_encode_scales_in_its_pass(tmp_path):
    src = _clip(tmp_path / "in.mp4")
    out = tmp_path / "q.mp4"
    info = captions_v2.render_primary(str(src), str(out), [(0.0, 1.0)], None, SPEC,
                                      tmp_path / "w", out_short=90)
    assert _size(out) == (160, 90) and info["size"] == [160, 90]
    same = tmp_path / "same.mp4"
    captions_v2.render_primary(str(src), str(same), [(0.0, 1.0)], None, SPEC,
                               tmp_path / "w2", out_short=720)   # never up
    assert _size(same) == (320, 180)


def test_the_v1_primary_is_scaled_after(tmp_path):
    src = _clip(tmp_path / "in.mp4")
    pipeline._scale_down(src, 90)
    assert _size(src) == (160, 90)
    pipeline._scale_down(src, 720)                      # already smaller
    assert _size(src) == (160, 90)


@pytest.mark.parametrize("fmt, short, size", [
    ("9:16", 720, (720, 1280)), ("16:9", 720, (1280, 720)),
    ("1:1", 720, (720, 720)), ("9:16", None, (1080, 1920)),
    ("16:9", 2160, (1920, 1080)),                       # never larger
])
def test_an_extra_format_follows_the_export_quality(fmt, short, size):
    assert pipeline.format_size(fmt, short) == size


def test_a_small_export_never_scales_its_extra_formats_up(tmp_path):
    """A 720p export with output_formats: each extra format is made at
    720p too, not re-encoded up to the 1080 baseline (here at 90 px)."""
    out = tmp_path / "out"
    out.mkdir()
    primary = _clip(out / "primary.mp4", size="160x90")     # as scaled
    files = pipeline._finish_render(out, primary, ["9:16", "16:9"], [],
                                    lambda *a: None, lambda name: None,
                                    out_short=90)
    assert files["formats"]["16:9"] == str(primary)         # same size: alias
    assert _size(files["formats"]["9:16"]) == (90, 160)


def test_the_volume_path_scales_every_file_it_made(tmp_path, monkeypatch):
    """render_only (the volume path, a local v1) makes the extra formats
    and hook clips at the mezz's size: at a 720p export each one is
    scaled down too, the primary's aliases once."""
    from backend import media
    monkeypatch.setattr(pipeline, "_modal_configured", lambda: False)
    monkeypatch.setattr(pipeline, "detect_hooks", lambda *a, **k: [])
    monkeypatch.setattr(media, "get_file", lambda key, path, store=None: (
        open(path, "wb").write(b"mezz")))
    monkeypatch.setattr(media, "put_file", lambda path, key, **kw: 1)
    scaled = []
    monkeypatch.setattr(pipeline, "_scale_down",
                        lambda path, short: scaled.append((path.name, short)))

    def render_only(**kw):
        out = Path(kw["output_dir"])
        out.mkdir(parents=True, exist_ok=True)
        for name in ("cleo_output.mp4", "cleo_output_1-1.mp4", "cleo_hook_1.mp4"):
            (out / name).write_bytes(b"x")
        p = str(out / "cleo_output.mp4")
        return {"outputs": {"primary": p, "9:16": p,
                            "1:1": str(out / "cleo_output_1-1.mp4"),
                            "hook_1": str(out / "cleo_hook_1.mp4")},
                "hook_clips": [{"key": "hook_1", "title": "A", "reason": "",
                                "start": 0.0, "end": 1.0,
                                "path": str(out / "cleo_hook_1.mp4")}]}
    monkeypatch.setattr(pipeline, "render_only", render_only)
    pipeline.render_to_keys(
        job_id="0123456789ab", gen=1, mezz_key="jobs/0123456789ab/mezz.mp4",
        out_prefix="jobs/0123456789ab/r1/", segments=[(0.0, 1.0)],
        subtitles=[], settings={"output_formats": ["9:16", "1:1"]},
        language="en", cut_ranges=None, disabled_cuts=None, duration=1.0,
        workspace=str(tmp_path / "ws"), out_short=720)
    assert scaled == [("cleo_output.mp4", 720), ("cleo_output_1-1.mp4", 720),
                      ("cleo_hook_1.mp4", 720)]
