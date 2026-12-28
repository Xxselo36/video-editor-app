"""An export is never needlessly big: a grainy phone video of four minutes
was 560 MB, too big for the phone's share sheet (and so for its Photos)."""
import pytest

from backend import captions_v2
from src.ffmpeg_utils import export_rate_cap


def _kbit(args):
    assert args[0] == "-maxrate" and args[2] == "-bufsize"
    assert int(args[3][:-1]) == 2 * int(args[1][:-1])
    return int(args[1][:-1])


def test_the_ceiling_goes_with_the_shape():
    assert _kbit(export_rate_cap(1080, 1920, 30)) == 10_000
    assert _kbit(export_rate_cap(1920, 1080, 30)) == 10_000
    assert _kbit(export_rate_cap(720, 1280, 30)) == 4444
    assert 14_000 < _kbit(export_rate_cap(1080, 1920, 60)) < 14_200


@pytest.mark.parametrize("value, want", [("0", None), ("6", 6000), ("x", 10_000)])
def test_the_switch(monkeypatch, value, want):
    monkeypatch.setenv("CLEO_EXPORT_MAX_MBIT", value)
    args = export_rate_cap(1080, 1920, 30)
    assert args == [] if want is None else _kbit(args) == want


def test_a_video_of_four_minutes_fits_the_iphones_share_sheet():
    for seconds in (60, 110, 180, 224, 240):
        k = _kbit(export_rate_cap(1080, 1920, 30, seconds))
        # (140 MB of 2**20: what the web app offers for Photos, share.ts)
        assert (k + 256) * 1000 * seconds / 8 < 138 * 2**20, seconds
    assert _kbit(export_rate_cap(1080, 1920, 30, 60)) == 10_000
    # too long to fit anyway: never under what looks good
    assert _kbit(export_rate_cap(1080, 1920, 30, 600)) == 4500
    assert _kbit(export_rate_cap(720, 1280, 30, 600)) == 2000


def test_the_render_uses_it():
    args = captions_v2._encoder_args((1080, 1920), 30.0)
    assert args[args.index("-crf") + 1] == "17"
    assert args[args.index("-maxrate") + 1] == "10000k"
    long = captions_v2._encoder_args((1080, 1920), 30.0, 224.0)
    assert 4500 < int(long[long.index("-maxrate") + 1][:-1]) < 4700
