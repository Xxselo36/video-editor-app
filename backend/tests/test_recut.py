"""An edited preview made from the one before it (backend/recut.py): the
same frames at the same times, and the same sound, as the full pass
(pipeline._ffmpeg_cuts_preview) makes, with next to nothing encoded; and
the full pass whenever that isn't certain."""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest

import backend.main as M
from backend import pipeline, recut, storage
from backend.jobs import store
from src.ffmpeg_utils import get_ffmpeg_path

SEGS = [(0.3, 2.9), (3.3, 5.9), (6.3, 8.9), (9.3, 11.9), (12.3, 14.9)]


def _ffmpeg(*args: str) -> bytes:
    return subprocess.run([get_ffmpeg_path(), "-v", "error", "-y", *args],
                          check=True, capture_output=True).stdout


def _proxy(path: Path, rate: str = "30", vf: str = "", sound: bool = True,
           seconds: int = 16) -> str:
    _ffmpeg("-f", "lavfi", "-i", f"testsrc2=s=640x360:r={rate}:d={seconds}",
            "-f", "lavfi", "-i", f"anoisesrc=d={seconds}:a=0.2:r=48000:seed=1",
            "-map", "0:v", *(["-map", "1:a", "-c:a", "aac"] if sound else []),
            "-vf", f"{vf}format=yuv420p", *pipeline._AT_ITS_TIME,
            *pipeline._proxy_video_args(), str(path))
    return str(path)


@pytest.fixture(scope="module")
def proxy(tmp_path_factory):
    return _proxy(tmp_path_factory.mktemp("recut") / "proxy.mp4")


@pytest.fixture(scope="module")
def old(proxy):
    out = str(Path(proxy).with_name("old.mp4"))
    pipeline._ffmpeg_cuts_preview(proxy, SEGS, out)
    return out


def _pictures(path: str):
    raw = _ffmpeg("-i", path, "-map", "0:v:0", "-vf", "scale=32:18,format=gray",
                  "-fps_mode", "passthrough", "-f", "rawvideo", "-")
    return np.frombuffer(raw, np.uint8).reshape(-1, 32 * 18).astype(np.int16)


def _sound(path: str) -> bytes:
    return _ffmpeg("-i", path, "-map", "0:a:0", "-f", "s16le", "-")


def _same(got: str, want: str) -> None:
    a, b = recut._read_video(got), recut._read_video(want)
    assert (a.tb, a.shape, len(a.pts)) == (b.tb, b.shape, len(b.pts))
    assert max(abs(x - y) for x, y in zip(a.pts, b.pts)) <= recut.MAX_TICKS_OFF
    assert np.abs(_pictures(got) - _pictures(want)).mean(axis=1).max() < 3
    assert _sound(got) == _sound(want)


FADE = {"volume": 1.0, "fadeIn": 0.4, "fadeOut": 0.5, "speed": 1.0}
PLAIN = {"volume": 1.0, "fadeIn": 0.0, "fadeOut": 0.0, "speed": 1.0}


@pytest.mark.parametrize("name,segs,fx", [
    ("a clip goes", SEGS[:2] + SEGS[3:], None),
    ("the first goes", SEGS[1:], None),
    ("starts later", SEGS[:1] + [(4.1, 5.9)] + SEGS[2:], None),
    ("starts earlier", [(0.28, 2.9)] + SEGS[1:], None),
    ("ends earlier", SEGS[:1] + [(3.3, 5.01)] + SEGS[2:], None),
    ("a piece goes from inside", SEGS[:1] + [(3.3, 4.2), (4.9, 5.9)] + SEGS[2:], None),
    ("a cut comes back", SEGS[:1] + [(3.3, 8.9)] + SEGS[3:], None),
    ("moved", [SEGS[4]] + SEGS[:4], None),
    ("doubled", SEGS + [SEGS[0]], None),
    ("on the frames", [(1.0, 2.0), (4.0, 5.0)] + SEGS[2:], None),
    ("quieter", SEGS, [{**PLAIN, "volume": 0.4}] + [PLAIN] * 4),
    ("fades", SEGS, [PLAIN, FADE] + [PLAIN] * 3),
])
def test_an_edit_is_what_the_full_pass_makes(proxy, old, tmp_path, name, segs, fx):
    got, want = str(tmp_path / "got.mp4"), str(tmp_path / "want.mp4")
    done = recut.recut(proxy, old, SEGS, None, segs, fx, got)
    pipeline._ffmpeg_cuts_preview(proxy, segs, want, fx)
    _same(got, want)
    # at most a second a join, but for what the old one hasn't got
    assert done["encoded"] <= {"fades": 110}.get(name, 60)
    assert {p.name for p in tmp_path.iterdir()} == {"got.mp4", "want.mp4"}


@pytest.mark.parametrize("rate,vf,sound", [
    ("60", "", True), ("30000/1001", "", True), ("25", "", False),
    ("30", "select='not(eq(mod(n\\,7)\\,3))',", True)])
def test_edit_after_edit_at_any_rate(tmp_path, rate, vf, sound):
    src = _proxy(tmp_path / "proxy.mp4", rate, vf, sound)
    last, segs, fx = str(tmp_path / "0.mp4"), SEGS, [PLAIN] * 5
    pipeline._ffmpeg_cuts_preview(src, segs, last, fx)
    edits = [
        (SEGS[:1] + [(4.017, 5.9)] + SEGS[2:], [PLAIN] * 5),
        (SEGS[:1] + [(4.017, 5.9)] + SEGS[2:], [PLAIN, FADE] + [PLAIN] * 3),
        ([(4.017, 5.9), SEGS[0]] + SEGS[2:], [FADE] + [PLAIN] * 4),
        ([(4.017, 5.9), (0.3, 1.5), (1.5, 2.9)] + SEGS[2:], [FADE] + [PLAIN] * 5),
        ([(4.017, 5.9), (1.5, 2.9), (6.0, 8.9)] + SEGS[3:], [FADE] + [PLAIN] * 4),
        ([(3.9, 5.9), (1.5, 2.9), (6.0, 8.9)] + SEGS[3:], [PLAIN] * 5)]
    for n, (new, effects) in enumerate(edits, 1):
        got = str(tmp_path / f"{n}.mp4")
        recut.recut(src, last, segs, fx, new, effects, got)
        last, segs, fx = got, new, effects
    want = str(tmp_path / "want.mp4")
    pipeline._ffmpeg_cuts_preview(src, segs, want, fx)
    _same(last, want)


def test_a_fade_leaves_the_clips_beside_it_alone(proxy, tmp_path):
    """The first frame of a faded clip is black and those before and after
    it are not, wherever between two frames the clips begin."""
    video = recut._read_video(proxy)
    for k in range(6):
        d = k * 0.0061
        segs = [(0.3, 1.9 + d), (3.3 - d, 4.9), (6.3, 8.0)]
        out = str(tmp_path / "out.mp4")
        pipeline._ffmpeg_cuts_preview(proxy, segs, out, [PLAIN, FADE, PLAIN])
        parts = [c.i1 - c.i0 for c in recut._layout(
            video.pts, video.tb, 0.0, segs)]
        light = _pictures(out).mean(axis=1)
        first, after = parts[0], parts[0] + parts[1]
        assert light[first] < 12
        assert light[first - 1] > 60 and light[after] > 60, (k, light[after])


@pytest.mark.parametrize("why,change", [
    ("other_frames", {"old_segments": SEGS[:4]}),
    ("other_times", {"old_segments": [(1.3, 3.9)] + SEGS[1:4] + [(12.35, 14.95)]}),
    ("too_much_new", {"segments": [(2.9, 3.3), (5.9, 6.3), (8.9, 9.3)]}),
    ("nothing_shown", {"old_segments": []}),
])
def test_on_any_doubt_the_full_pass(proxy, old, tmp_path, why, change):
    args = {"old_segments": SEGS, "segments": SEGS[1:], **change}
    out = tmp_path / "out.mp4"
    try:
        recut.recut(proxy, old, args["old_segments"], None, args["segments"],
                    None, str(out))
    except recut.FullPass as e:
        assert str(e) == why
    else:
        assert why == "other_times"   # (the same frames at the same times)
    if why != "other_times":
        assert not list(tmp_path.iterdir())


def test_another_encoders_preview_is_made_whole(proxy, tmp_path):
    other = str(tmp_path / "old.mp4")
    _ffmpeg("-i", proxy, "-c:v", "libx264", "-preset", "medium", "-c:a", "copy",
            other)
    with pytest.raises(recut.FullPass, match="other_encode"):
        recut.recut(proxy, other, [(0.0, 16.0)], None, SEGS, None,
                    str(tmp_path / "out.mp4"))


# ── in the rebuild ───────────────────────────────────────────────────


@pytest.fixture
def project(proxy, old, r2):
    job = store.create(None, {})
    p = f"jobs/{job.id}/"
    for name, path in (("proxy.mp4", proxy), ("preview/v1.mp4", old)):
        r2.put_object(Bucket=storage.bucket(), Key=p + name,
                      Body=Path(path).read_bytes())
    store.update(job.id, status="awaiting_review", mezz_key=p + "mezz.mp4",
                 proxy_key=p + "proxy.mp4", preview_key=p + "preview/v1.mp4",
                 preview_version=1, preview_segments=[list(s) for s in SEGS],
                 duration=16.0, segments=SEGS)
    return job.id


def test_a_rebuild_starts_from_the_stored_preview(project, monkeypatch):
    whole, fetched = [], []
    real_cut, real_get = pipeline._ffmpeg_cuts_preview, M.media.get_file
    monkeypatch.setattr(pipeline, "_ffmpeg_cuts_preview",
                        lambda *a: (whole.append(a), real_cut(*a)))
    monkeypatch.setattr(M.media, "get_file", lambda key, path, **kw: (
        fetched.append(key.split("/", 2)[2]), real_get(key, path, **kw))[1])
    M._rebuild_preview(project, None, SEGS[1:])
    M._rebuild_preview(project, None, SEGS[2:])
    got = store.get(project)
    assert (got.preview_version, got.preview_segments) == (
        3, [list(s) for s in SEGS[2:]])
    assert whole == []
    # The second starts from the file the first left here, the only one.
    assert fetched == ["proxy.mp4", "preview/v1.mp4"]
    kept = M._cached_preview_path(project, got.preview_key)
    cache = M._proxy_cache_dir()
    assert {p.name for p in cache.glob(f"{project}.*")} == {
        f"{project}.mp4", kept.name}
    assert kept.stat().st_size == storage.head(got.preview_key)
    assert not M._workspace(project).exists()
    with M._proxy_in_use(project):
        assert M._proxy_busy(kept)
    M._proxy_cache_drop(project)
    assert not list(cache.glob(f"{project}*"))


@pytest.mark.parametrize("trouble", ["gone", "fails", "off"])
def test_a_rebuild_makes_it_whole_otherwise(project, monkeypatch, trouble, capsys):
    if trouble == "gone":
        store.update(project, preview_key=f"jobs/{project}/preview/v9.mp4")
    elif trouble == "off":
        monkeypatch.setenv("CLEO_RECUT", "0")
    else:
        def broken(*a, **k):
            raise RuntimeError("no")
        monkeypatch.setattr(recut, "_picture", broken)
    M._rebuild_preview(project, None, SEGS[1:])
    got = store.get(project)
    assert got.preview_segments == [list(s) for s in SEGS[1:]]
    assert storage.head(got.preview_key) > 1000
    assert ("made whole" in capsys.readouterr().out) == (trouble != "off")
