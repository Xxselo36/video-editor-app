"""Films whose pixels aren't square - HDV and AVCHD (1440 x 1080 for 16:9),
DV, a phone behind an anamorphic lens - come out as wide as a player shows
them, at every size: the normalize makes their pixels square, and a render
does so for a project analysed before it did. Films with square pixels go
through the commands they always went through. (Real encodes: a grey
picture with a green square in the middle, squeezed the way the camera
stores it.)"""
from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from backend import captions_v2, exports, pipeline
from src.ffmpeg_utils import scale_to_fit
from test_analysis_doc import UNITS, fake_transcription  # noqa: F401 (fixture)

FF = pipeline.get_ffmpeg_path()
H264 = ("-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p")


def _ff(*args) -> None:
    subprocess.run([FF, "-v", "error", "-y", "-nostdin", *map(str, args)],
                   check=True)


def _film(path: Path, seen: str, stored: str, *codecs: str, shape: str = "",
          seconds: float = 2.4) -> Path:
    """What the camera sees at the size `seen`, kept in `stored` pixels."""
    w, h = (int(x) for x in seen.split("x"))
    _ff("-f", "lavfi", "-i",
        f"color=c=0x404040:s={seen}:r=25:d={seconds},"
        f"drawbox=x=(iw-{h // 2})/2:y=ih/4:w={h // 2}:h=ih/2:color=0x00ff00:t=fill",
        "-f", "lavfi", "-i", f"sine=f=440:r=48000:d={seconds}",
        "-vf", f"scale={stored.replace('x', ':')},{shape or f'setdar={w}/{h}'}",
        *(codecs or (*H264, "-c:a", "aac")), "-shortest", path)
    return path


def _hdv(tmp: Path) -> Path:
    return _film(tmp / "in.m2t", "1920x1080", "1440x1080", "-c:v", "mpeg2video",
                 "-b:v", "25M", "-c:a", "mp2", "-f", "mpegts")


def _avchd(tmp: Path) -> Path:
    return _film(tmp / "in.mts", "1920x1080", "1440x1080", *H264, "-flags",
                 "+ildct+ilme", "-c:a", "ac3", "-f", "mpegts")


def _dv_wide(tmp: Path) -> Path:
    return _film(tmp / "in.avi", "1024x576", "720x576", "-c:v", "dvvideo",
                 "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le", "-ac", "2")


def _dv_ntsc(tmp: Path) -> Path:
    """4:3 in 720 x 480: pixels higher than wide."""
    return _film(tmp / "in.mov", "640x480", "720x480", "-r", "30000/1001",
                 "-c:v", "dvvideo", "-pix_fmt", "yuv411p", "-c:a", "pcm_s16le",
                 "-ac", "2")


def _lens(tmp: Path) -> Path:
    """A phone's: the container says it, H.264's own header says square."""
    plain = _film(tmp / "plain.mp4", "2560x1080", "1920x1080", *H264, "-c:a",
                  "aac", shape="setsar=1")
    _ff("-i", plain, "-c", "copy", "-aspect", "2560:1080", tmp / "in.mp4")
    return tmp / "in.mp4"


def _upright(film: Path) -> Path:
    """The same film from a phone held upright."""
    up = film.with_name("upright.mov")
    _ff("-display_rotation", "90", "-i", film, "-c", "copy", up)
    return up


FILMS = {   # the upload, as it is seen, the mezz
    "hdv": (_hdv, [1920, 1080], [1920, 1080]),
    "avchd": (_avchd, [1920, 1080], [1920, 1080]),
    "dv 16:9": (_dv_wide, [1024, 576], [1024, 576]),
    "dv ntsc 4:3": (_dv_ntsc, [640, 480], [640, 480]),
    "lens": (_lens, [2560, 1080], [1920, 810]),
    "lens, upright": (lambda tmp: _upright(_lens(tmp)), [1080, 2560], [810, 1920]),
}


def _shape(path) -> float:
    """Width / height of the green square in the first picture of `path`,
    counted in pixels - and those are square: so every player shows it."""
    sar = subprocess.run(
        [pipeline.get_ffprobe_path(), "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=sample_aspect_ratio", "-of", "csv=p=0",
         str(path)], capture_output=True, text=True).stdout.strip()
    n, d = (int(x) for x in (sar if ":" in sar else "1:1").split(":"))
    assert abs(n / d - 1) < 0.01, f"{path}: pixels of {sar}"
    w, h = pipeline._video_size(str(path))
    raw = subprocess.run([FF, "-v", "error", "-i", str(path), "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    rgb = np.frombuffer(raw, np.uint8).reshape(h, w, 3).astype(int)
    green = (rgb[..., 1] > 150) & (rgb[..., 0] < 110) & (rgb[..., 2] < 110)
    across, down = green.sum(0), green.sum(1)
    return ((across > across.max() / 2).sum() / (down > down.max() / 2).sum())


def _is_square(path) -> bool:
    return _shape(path) == pytest.approx(1, abs=0.03)


def _spec(style: str = "none") -> dict:
    """A v2 render without captions: no caption layer needed."""
    return {"v": 1, "engine": "v2", "words": [], "breaks": [], "language": "en",
            "style": {"presetId": style, "overrides": {}}, "fonts": []}


CLIPS = [(0.2, 1.0), (1.2, 2.0)]


def _render(mezz, out: Path, job, quality: str, *, captions=None, effects=None,
            formats=(), hooks=()) -> dict:
    return pipeline.render_to_dir(
        str(mezz), str(out), CLIPS, effects or [{}, {}], [], "none", "fast", "en",
        list(formats), list(hooks), parallelism=1, captions=captions,
        out_short=exports.out_short_side(job, quality))


@pytest.mark.parametrize("film", FILMS)
def test_the_mezz_and_the_proxy_are_as_wide_as_the_film_is_seen(tmp_path, film):
    make, seen, mezz = FILMS[film]
    upload = str(make(tmp_path))
    out, proxy = tmp_path / "mezz.mp4", tmp_path / "proxy.mp4"
    assert pipeline._normalize_orientation(upload, str(out), proxy_path=str(proxy))
    assert list(pipeline._video_size(str(out))) == mezz
    assert _is_square(out) and _is_square(proxy)
    shape = pipeline._streams_for(upload).shape
    assert list(pipeline._display_size(upload, shape)) == seen


@pytest.mark.parametrize("film", ["hdv", "lens, upright"])
def test_a_film_from_the_upload_to_its_exports(tmp_path, film,
                                               fake_transcription):  # noqa: F811
    make, seen, mezz = FILMS[film]
    res = pipeline.analyze_only(str(make(tmp_path)), str(tmp_path / "job"),
                                {"target_aspect": "original"})
    assert (res["source_size"], res["video_size"]) == (seen, mezz)
    for path in (res["normalized_path"], tmp_path / "job" / pipeline.PROXY_NAME,
                 res["preview_path"], res["poster_path"]):
        assert _is_square(path), path
    strip = res["filmstrip_meta"]
    assert strip["tileW"] / strip["tileH"] == pytest.approx(
        mezz[0] / mezz[1], abs=0.03)

    job = SimpleNamespace(**pipeline.analysis_fields(res))
    assert exports.export_qualities(job) == ["720", "1080"]
    for quality, formats in (("720", ["9:16", "1:1", "16:9"]), ("1080", ["9:16"])):
        files = _render(res["normalized_path"], tmp_path / quality, job, quality,
                        captions=_spec(), formats=formats,
                        hooks=[{"start": 0.1, "end": 1.0}])
        w, h = pipeline._video_size(files["primary"])
        assert w / h == pytest.approx(seen[0] / seen[1], abs=0.01)
        assert min(w, h) == min(*mezz, int(quality))
        for path in (files["primary"], files["thumb"], files["hooks"][0]["path"],
                     *files["formats"].values()):
            assert _is_square(path), path
        for fmt in formats:
            assert pipeline._video_size(files["formats"][fmt]) == pipeline.format_size(
                fmt, exports.out_short_side(job, quality))


def test_smartcam_goes_by_what_is_seen(tmp_path, monkeypatch, fake_transcription):  # noqa: F811
    """An upright film of 1440 x 1080 pixels is 9:16 as it is seen (not
    3:4, as its pixels are): kept as recorded, no reframe."""
    film = _upright(_film(tmp_path / "in.mp4", "1920x1080", "1440x1080"))
    monkeypatch.setattr(pipeline, "_smartcam_reframe",
                        lambda *a, **k: pytest.fail("reframed"))
    res = pipeline.analyze_only(str(film), str(tmp_path / "job"),
                                {"target_aspect": "9:16"})
    assert res["source_size"] == res["video_size"] == [1080, 1920]
    assert _is_square(res["normalized_path"])


# ── a project analysed before ───────────────────────────────────────


@pytest.fixture(scope="module")
def old_mezz(tmp_path_factory) -> Path:
    """An HDV film's mezz from before: its pixels as the camera kept them."""
    return _film(tmp_path_factory.mktemp("old") / "normalized.mp4", "1920x1080",
                 "1440x1080")


@pytest.mark.parametrize("engine,quality,size", [
    ("v2", "720", (1280, 720)), ("v2", "1080", (1920, 1080)),
    ("v2, clip by clip", "720", (1280, 720)), ("v1", "720", (1280, 720)),
])
def test_an_export_of_a_project_analysed_before(tmp_path, old_mezz, engine,
                                                quality, size):
    job = SimpleNamespace(video_size=[1440, 1080])
    files = _render(old_mezz, tmp_path / "out", job, quality, formats=["1:1"],
                    captions=None if engine == "v1" else _spec(),
                    effects=[{"speed": 2.0}, {}] if "clip" in engine else None)
    assert pipeline._video_size(files["primary"]) == size
    for path in (files["primary"], files["thumb"], files["formats"]["1:1"]):
        assert _is_square(path), path


def test_its_captions_are_laid_out_on_the_picture_the_editor_shows(old_mezz):
    """The editor's player shows it 16:9: so many pixels has the layer."""
    src = captions_v2.probe(str(old_mezz))
    assert (src["W"], src["H"]) == (1920, 1080)
    layer = captions_v2._layer_input(_spec("clean"), {"words": [], "breaks": []},
                                     src, 10, [])
    assert (layer["W"], layer["H"]) == (1920, 1080)


def test_the_volume_paths_render_of_it(tmp_path, old_mezz):
    res = pipeline.render_only(str(old_mezz), str(tmp_path / "out"), CLIPS, UNITS,
                               {"caption_preset": "none"}, language="en", hooks=[],
                               use_modal=False)
    assert pipeline._video_size(res["outputs"]["primary"]) == (1920, 1080)
    assert _is_square(res["outputs"]["primary"])


# ── square pixels: nothing changes ──────────────────────────────────


@pytest.fixture
def commands(monkeypatch):
    seen: list[list[str]] = []
    real = subprocess.run

    def run(cmd, *a, **k):
        seen.append([str(x) for x in cmd])
        return real(cmd, *a, **k)
    monkeypatch.setattr(pipeline.subprocess, "run", run)
    return seen


@pytest.mark.parametrize("shape", ["setsar=1", "setsar=0", "setsar=r=406/405:max=999"],
                         ids=["said", "not said", "what rounding leaves"])
def test_square_pixels_take_the_commands_of_always(tmp_path, commands, shape):
    film = _film(tmp_path / "in.mp4", "640x360", "640x360", shape=shape)
    mezz = tmp_path / "mezz.mp4"
    commands.clear()
    assert pipeline._normalize_orientation(str(film), str(mezz),
                                           proxy_path=str(tmp_path / "proxy.mp4"))
    encode, = (c for c in commands if "-filter_complex" in c)
    graph = encode[encode.index("-filter_complex") + 1]
    assert graph.startswith(f"[0:0]{scale_to_fit(1920)},")
    assert "setsar" not in graph

    # ... and in the render: no filter more, the mezz itself
    src = captions_v2.probe(str(mezz))
    assert (src["W"], src["H"]) == (640, 360)
    _inputs, graph, _audio = captions_v2.build_graph(
        captions_v2.clip_plan([(0.0, 0.4)], None, src["fps"]), src, layer=None)
    assert "scale" not in graph and "setsar" not in graph
    commands.clear()
    _render(mezz, tmp_path / "v1", SimpleNamespace(video_size=[640, 360]), "720")
    assert not any("setsar" in " ".join(c) for c in commands)
    assert not list(tmp_path.rglob("mezz_square*"))


# ── the helpers ─────────────────────────────────────────────────────


@pytest.mark.parametrize("said,shape", [
    ("4:3", 4 / 3), ("64:45", 64 / 45), ("16:15", 16 / 15), ("8:9", 8 / 9),
    ("12:11", 12 / 11), ("2:1", 2.0),
    ("1:1", 1.0), (None, 1.0), ("", 1.0), ("N/A", 1.0), ("0:1", 1.0), ("1:0", 1.0),
    # what rounding a side leaves, and what no camera writes
    ("406:405", 1.0), ("136:135", 1.0), ("640:639", 1.0), ("1:1000", 1.0),
])
def test_pixel_shape(said, shape):
    from src.ffmpeg_utils import pixel_shape
    assert pixel_shape(said) == pytest.approx(shape)


@pytest.mark.parametrize("stored,sar,fits", [
    ("1440x1080", "4/3", (1920, 1080)),
    ("720x576", "64/45", (1024, 576)), ("720x576", "16/15", (768, 576)),
    ("720x480", "32/27", (854, 480)), ("720x480", "8/9", (640, 480)),
    ("1920x1080", "4/3", (1920, 810)), ("1080x1920", "3/4", (810, 1920)),
    # shown lying though it has more rows than columns; and standing
    ("352x480", "80/33", (854, 480)), ("480x576", "8/5", (768, 576)),
    ("1080x1440", "3/4", (1080, 1920)), ("720x1280", "3/4", (720, 1706)),
])
def test_the_filter_and_its_size_in_numbers(tmp_path, stored, sar, fits):
    from src.ffmpeg_utils import square_size, square_to_fit
    out = tmp_path / "out.mp4"
    _ff("-f", "lavfi", "-i", f"color=c=red:s={stored}:d=0.1,setsar={sar}",
        "-vf", square_to_fit(1920), *H264, out)
    assert pipeline._video_size(str(out)) == fits
    w, h = (int(x) for x in stored.split("x"))
    n, d = (int(x) for x in sar.split("/"))
    assert square_size(w, h, n / d) == fits
