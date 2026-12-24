"""An HDR upload's normalize resizes first and tone-maps after (the
tonemap used to run on every pixel of a 4K frame before the resize: a 4K
60 fps HLG take 13.7 CPU-s per video second on ffmpeg 9, now 8.9). The
frames and their times stay the same, and so do the colours: the
tonemap's float RGB still goes to YUV through swscale, which clips a
colour outside BT.709 as before (zscale's own YUV would keep it as
out-of-range codes: mean Y 5 levels higher on these bars).

The clip is an iPhone take in small: 10-bit HEVC tagged BT.2020 / HLG,
60 fps, a portrait recording stored as landscape frames plus a rotation
flag (.github/scripts/cost_test.py, iphone4k60loop), testsrc2's
saturated colours and sharp edges.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from backend import pipeline

FF = pipeline.get_ffmpeg_path()
FP = pipeline.get_ffprobe_path()
HLG = ["-c:v", "libx265", "-pix_fmt", "yuv420p10le", "-x265-params",
       "log-level=error:colorprim=bt2020:transfer=arib-std-b67:"
       "colormatrix=bt2020nc", "-color_primaries", "bt2020",
       "-color_trc", "arib-std-b67", "-colorspace", "bt2020nc"]
SCALE = "SCALE"
TV = "TV"


def _today(scale_filter: str, is_hdr: bool, to_tv: str) -> str:
    """The filter before this change: the tonemap at full size first."""
    return ((f"{pipeline._HDR_TONEMAP_CHAIN},{scale_filter}" if is_hdr
             else scale_filter) + f",{to_tv}")


@pytest.fixture(scope="module")
def hlg(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("hdr")
    raw, out = d / "raw.mp4", d / "hlg.mp4"
    subprocess.run([FF, "-y", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=1280x720:rate=60", "-f", "lavfi", "-i",
                    "sine=frequency=440:sample_rate=48000", "-t", "1", *HLG,
                    "-preset", "ultrafast", "-c:a", "aac", "-shortest",
                    str(raw)], check=True)
    subprocess.run([FF, "-y", "-v", "error", "-display_rotation:v:0", "90",
                    "-i", str(raw), "-c", "copy", str(out)], check=True)
    assert pipeline._probe_hdr(str(out))
    return out


def _normalize(src: Path, d: Path, name: str) -> tuple[Path, Path]:
    mezz, proxy = d / f"{name}.mp4", d / f"{name}.proxy.mp4"
    assert pipeline._normalize_orientation(
        str(src), str(mezz), max_side=640, proxy_path=str(proxy),
        cfr_rate="60")
    return mezz, proxy


def _timing(path: Path) -> list[tuple[str, ...]]:
    """(stream, dts, pts, duration) of every frame decoded."""
    r = subprocess.run([FF, "-v", "error", "-i", str(path), "-map", "0",
                        "-f", "framemd5", "-"], capture_output=True,
                       text=True, check=True)
    return [tuple(c.strip() for c in ln.split(",")[:4])
            for ln in r.stdout.splitlines() if not ln.startswith("#")]


def _mean_yuv(path: Path) -> list[float]:
    r = subprocess.run([FF, "-v", "error", "-i", str(path), "-vf",
                        "signalstats,metadata=print:file=-", "-f", "null",
                        "-"], capture_output=True, text=True, check=True)
    out = []
    for key in ("YAVG", "UAVG", "VAVG"):
        vals = [float(v) for v in re.findall(rf"{key}=([\d.]+)", r.stdout)]
        out.append(sum(vals) / len(vals))
    return out


def _ssim_psnr(a: Path, b: Path) -> tuple[float, float]:
    r = subprocess.run([FF, "-hide_banner", "-i", str(a), "-i", str(b),
                        "-lavfi", "[0:v][1:v]ssim;[0:v][1:v]psnr", "-f",
                        "null", "-"], capture_output=True, text=True,
                       check=True)
    ssim = float(re.search(r"SSIM .*All:([\d.]+)", r.stderr)[1])
    psnr = re.search(r"PSNR y:([\d.]+|inf)", r.stderr)[1]
    return ssim, float(psnr)


def _props(path: Path) -> dict:
    import json
    r = subprocess.run([FP, "-v", "error", "-select_streams", "v:0",
                        "-show_entries", "stream=width,height,r_frame_rate,"
                        "pix_fmt,color_range,color_space,color_transfer,"
                        "color_primaries", "-of", "json", str(path)],
                       capture_output=True, text=True, check=True)
    return json.loads(r.stdout)["streams"][0]


def test_hdr_is_resized_before_the_tonemap():
    assert pipeline._normalize_vf(SCALE, True, TV) == (
        f"SCALE,{pipeline._HDR_TONEMAP_CHAIN},format=gbrpf32le,TV")
    # SDR as before: the resize, then limited BT.709
    assert pipeline._normalize_vf(SCALE, False, TV) == "SCALE,TV"
    assert pipeline._normalize_vf(SCALE, False, TV) == _today(SCALE, False, TV)


def test_the_normalize_runs_the_tonemap_on_the_small_frame(hlg, tmp_path,
                                                           monkeypatch):
    """The command ffmpeg gets: the resize comes first in its graph, the
    tonemap's zscale after it (both passes: normalize+proxy and plain)."""
    seen: list[str] = []
    real = subprocess.run

    def spy(cmd, *a, **kw):
        if cmd and cmd[0] == FF and "libx264" in cmd:
            flag = "-filter_complex" if "-filter_complex" in cmd else "-vf"
            seen.append(cmd[cmd.index(flag) + 1])
        return real(cmd, *a, **kw)
    monkeypatch.setattr(pipeline.subprocess, "run", spy)
    pipeline._normalize_orientation(str(hlg), str(tmp_path / "a.mp4"),
                                    max_side=640,
                                    proxy_path=str(tmp_path / "p.mp4"))
    pipeline._normalize_orientation(str(hlg), str(tmp_path / "b.mp4"),
                                    max_side=640)
    assert len(seen) == 2
    for graph in seen:
        assert graph.index("scale=w='if(gte(iw,ih)") < graph.index("zscale=")
        assert graph.index("tonemap=") < graph.index("format=gbrpf32le")


def test_the_same_frames_times_and_colours_as_before(hlg, tmp_path,
                                                     monkeypatch):
    """Against today's order: every frame at the same time (mezz and
    proxy), the same size, rate and tags; the colours within a level on
    average (zscale's own YUV: 5) and the picture as close as two encodes
    of it can be (SSIM 0.98 the bar of a visible change)."""
    monkeypatch.setattr(pipeline, "_normalize_vf", _today)
    old = _normalize(hlg, tmp_path, "today")
    monkeypatch.undo()
    new = _normalize(hlg, tmp_path, "new")
    for o, n in zip(old, new):
        assert _timing(n) == _timing(o), n.name
        assert _props(n) == _props(o), n.name
        for a, b in zip(_mean_yuv(o), _mean_yuv(n)):
            assert abs(a - b) < 1.0, (n.name, _mean_yuv(o), _mean_yuv(n))
    p = _props(new[0])
    assert (p["width"], p["height"], p["r_frame_rate"]) == (360, 640, "60/1")
    assert (p["color_transfer"], p["color_primaries"]) == ("bt709", "bt709")
    ssim, psnr = _ssim_psnr(old[0], new[0])
    assert ssim >= 0.98 and psnr >= 34, (ssim, psnr)
    ssim, psnr = _ssim_psnr(old[1], new[1])
    assert ssim >= 0.975 and psnr >= 34, (ssim, psnr)
