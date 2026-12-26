"""A square video is scaled like any other: at most 1920 px a side for the
normalized file, 720 for the editor's proxy and preview, and an export is
as large as its quality says - also for a project analysed when a square
one was kept as large as it came. (Real encodes; the big sizes last a few
frames.)"""
from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import exports, pipeline
from src.ffmpeg_utils import scale_to_fit
from test_analysis_doc import UNITS, fake_transcription  # noqa: F401 (fixture)

FF = pipeline.get_ffmpeg_path()


def _clip(path: Path, size: str, seconds: float = 3.0, rate: int = 10) -> Path:
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc2=s={size}:r={rate}:d={seconds}", "-f", "lavfi",
                    "-i", f"sine=f=440:d={seconds}", "-c:v", "libx264",
                    "-preset", "ultrafast", "-c:a", "aac", "-shortest",
                    str(path)], check=True)
    return path


@pytest.mark.parametrize("size,fits", [
    ((320, 320), (160, 160)),
    ((160, 160), (160, 160)),
    ((120, 120), (120, 120)),               # never up
    ((320, 180), (160, 90)), ((180, 320), (90, 160)),
    ((320, 240), (160, 120)),
    # both sides even, also of a screen recording cut out by hand
    ((121, 121), (120, 120)), ((121, 90), (120, 90)), ((90, 121), (90, 120)),
    ((320, 181), (160, 90)),
])
def test_the_long_side_fits(tmp_path, size, fits):
    """Encoded as every upload is: 4:2:0, which takes no odd side."""
    out = tmp_path / "out.mp4"
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc=s={size[0]}x{size[1]}:d=0.2", "-vf",
                    f"{scale_to_fit(160)},format=yuv420p", "-c:v", "libx264",
                    "-preset", "ultrafast", str(out)], check=True)
    assert pipeline._video_size(str(out)) == fits


@pytest.mark.parametrize("side,mezz", [(1080, 1080), (2160, 1920)])
def test_a_square_video_through_the_analysis(tmp_path, monkeypatch, side, mezz,
                                             fake_transcription):  # noqa: F811
    job = tmp_path / "job"
    res = pipeline.analyze_only(
        str(_clip(tmp_path / "in.mp4", f"{side}x{side}", rate=5)), str(job),
        {"target_aspect": "original"})
    assert res["video_size"] == [mezz, mezz]
    assert pipeline._video_size(res["normalized_path"]) == (mezz, mezz)
    for small in (job / pipeline.PROXY_NAME, res["preview_path"]):
        assert pipeline._video_size(str(small)) == (720, 720)
    # ... and without a proxy (its encode failed): cut from the mezz
    again = tmp_path / "again.mp4"
    pipeline._ffmpeg_cuts_preview(res["normalized_path"], res["segments"],
                                  str(again))
    assert pipeline._video_size(str(again)) == (720, 720)
    made = SimpleNamespace(video_size=res["video_size"])
    assert exports.export_qualities(made) == ["720", "1080"]


@pytest.mark.parametrize("recorded", [True, False],
                         ids=["size recorded", "size unknown"])
@pytest.mark.parametrize("quality", ["720", "1080"])
def test_an_export_of_an_older_square_project(tmp_path, recorded, quality):
    """Its mezz is as large as the upload was, and from before December
    2026 the job doesn't say how large."""
    mezz = _clip(tmp_path / "mezz.mp4", "2160x2160", seconds=1.0)
    job = SimpleNamespace(video_size=[2160, 2160] if recorded else None)
    assert quality in exports.export_qualities(job)
    files = pipeline.render_to_dir(
        str(mezz), str(tmp_path / "out"), [(0.0, 1.0)], [{}], UNITS, "none",
        "tight", "en", ["9:16"], [], parallelism=1,
        out_short=exports.out_short_side(job, quality))
    side = int(quality)
    assert pipeline._video_size(files["primary"]) == (side, side)
    assert pipeline._video_size(files["formats"]["9:16"]) \
        == pipeline.scaled_size(1080, 1920, side)


def test_the_desktop_app_scales_a_square_video_too(tmp_path):
    from src.editor import VideoEditor
    clip = _clip(tmp_path / "in.mp4", "2000x2000", seconds=0.5)
    editor = VideoEditor(str(clip), str(tmp_path / "out"))
    try:
        assert tuple(editor.size) == (1920, 1920)
    finally:
        editor.original_clip.close()
        Path(editor._temp_normalized).unlink(missing_ok=True)
