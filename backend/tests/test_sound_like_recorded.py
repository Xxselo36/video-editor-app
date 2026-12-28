"""The preview and the export sound like the recording (the owner, Dec 28:
"the sound is different"): the highs, where a voice has its "s" and its
air, were joined to one channel and partly made up by the AAC encoder."""
import subprocess

import numpy as np
import pytest

from backend import captions_v2, pipeline
from src.ffmpeg_utils import get_ffmpeg_path

FF = get_ffmpeg_path()
SR = 48000


@pytest.fixture(scope="module")
def recording(tmp_path_factory):
    """12 s with a voice's highs: a noise that comes and goes, another in
    each channel, over a hum; its sound kept as it is (PCM)."""
    d = tmp_path_factory.mktemp("rec")
    rng = np.random.default_rng(1)
    t = np.arange(12 * SR) / SR
    x = np.stack([rng.normal(0, 1, len(t)) for _ in range(2)], 1)
    f = np.fft.rfftfreq(len(t), 1 / SR)
    shape = np.where(f < 200, 0, 1 / np.maximum(f, 200) ** 0.5)
    x = np.fft.irfft(np.fft.rfft(x, axis=0) * shape[:, None], len(t), axis=0)
    x = x / x.std() * 2500 * (0.15 + np.abs(np.sin(2 * np.pi * 2.3 * t)))[:, None]
    x += (3000 * np.sin(2 * np.pi * 180 * t))[:, None]
    wav = np.clip(x, -32768, 32767).astype("<i2")
    path = d / "normalized.mp4"
    subprocess.run(
        [FF, "-v", "error", "-y", "-f", "lavfi", "-i",
         "testsrc2=s=360x640:r=30:d=12", "-f", "s16le", "-ar", str(SR), "-ac",
         "2", "-i", "pipe:0", "-pix_fmt", "yuv420p", "-c:v", "libx264",
         "-preset", "ultrafast", "-c:a", "pcm_s16le", str(path)],
        input=wav.tobytes(), check=True)
    return path, wav.astype(float)


def _clean_db(made, wav, segments, lo, hi):
    """How far the error in the band lies under the sound."""
    raw = subprocess.run([FF, "-v", "error", "-i", str(made), "-map", "0:a:0",
                          "-ac", "2", "-ar", str(SR), "-f", "s16le", "-"],
                         check=True, capture_output=True).stdout
    b = np.frombuffer(raw, "<i2").astype(float).reshape(-1, 2)
    a = np.concatenate([wav[int(s * SR):int(e * SR)] for s, e in segments])
    n, w = min(len(a), len(b)), 2048
    k = n // w
    cut = lambda z: np.fft.rfft(  # noqa: E731
        z[:k * w].reshape(k, w, 2) * np.hanning(w)[:, None], axis=1)
    f = np.fft.rfftfreq(w, 1 / SR)
    band = (f >= lo) & (f < hi)
    A, B = cut(a)[:, band], cut(b)[:, band]
    return 10 * np.log10((abs(A) ** 2).sum() / (abs(B - A) ** 2).sum())


SEGMENTS = [(1.0, 4.0), (5.0, 8.0), (8.5, 11.5)]


@pytest.mark.parametrize("what", ["preview", "export"])
def test_the_highs_are_the_recordings_own(recording, tmp_path, what):
    path, wav = recording
    out = tmp_path / "out.mp4"
    if what == "preview":
        pipeline._ffmpeg_cuts_preview(str(path), SEGMENTS, str(out))
    else:
        captions_v2.render_primary(
            str(path), str(out), SEGMENTS, None,
            {"style": {"presetId": "none"}, "words": []}, tmp_path / "w")
    got = {band: _clean_db(out, wav, SEGMENTS, *band)
           for band in ((300, 4000), (4000, 8000), (8000, 12000))}
    print({k: round(float(v), 1) for k, v in got.items()})
    assert min(got.values()) > 10, got   # (2 before)
