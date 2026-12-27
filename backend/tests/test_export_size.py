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


def test_the_render_uses_it():
    args = captions_v2._encoder_args((1080, 1920), 30.0)
    assert args[args.index("-crf") + 1] == "17"
    assert args[args.index("-maxrate") + 1] == "10000k"
