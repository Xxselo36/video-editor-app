"""A film that was only copied in part (a stick pulled out, a download that
broke off), with its header complete: the header promises 8 seconds, the
bytes hold three. It used to be cut without a word. The analysis says so
now (audio_warnings "video_incomplete"), and only then: not for a sound
track shorter than the picture, a header without a length, or an upload
the minutes quota cuts short.

Real ffmpeg on small clips; only the transcription is a stand-in.
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import errors, pipeline


def _clip(path: Path, video: float, audio: float | None = None, *extra: str) -> Path:
    codecs = (["-c:v", "libvpx", "-deadline", "realtime", "-c:a", "libvorbis"] if path.suffix in (".webm", ".mkv")
              else ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac"])
    subprocess.run([pipeline.get_ffmpeg_path(), "-v", "error", "-y",
                    "-f", "lavfi", "-i", f"testsrc2=s=320x240:r=25:d={video}",
                    "-f", "lavfi", "-i", f"sine=f=440:d={audio or video}",
                    *codecs, "-b:v", "400k", "-g", "25", *extra, str(path)], check=True)
    return path


def _copied_in_part(path: Path, share: float) -> Path:
    whole = path.read_bytes()
    path.write_bytes(whole[:int(len(whole) * share)])
    return path


@pytest.fixture
def analyse(tmp_path, monkeypatch):
    def analyze_video(video_path, **kw):
        made = pipeline._media_duration(video_path)
        return SimpleNamespace(segments=[(0.0, made)], subtitles=[], duration=made,
                               language="en", scene_events=[])
    monkeypatch.setattr(pipeline, "analyze_video", analyze_video)
    import backend.llm as llm
    monkeypatch.setattr(llm, "cleanup_transcript", lambda subs, language=None: {})

    def run(src: Path, **settings):
        # (as the worker: the upload is gone once the mezz is made)
        res = pipeline.analyze_only(str(src), str(tmp_path / "job"), settings,
                                    on_normalized=lambda: src.unlink())
        return res["duration"], res["audio_warnings"]
    return run


@pytest.mark.parametrize("name,extra", [("film.mp4", ["-movflags", "+faststart"]),
                                        ("film.mov", ["-movflags", "+faststart"]),
                                        ("film.mkv", [])])
def test_a_film_copied_in_part_says_that_its_end_is_missing(analyse, tmp_path, name, extra):
    src = _copied_in_part(_clip(tmp_path / name, 8, None, *extra), 0.4)
    assert pipeline._media_duration(str(src)) == pytest.approx(8, abs=0.2)  # what its header says
    made, warnings = analyse(src)
    assert made < 5
    assert warnings == ["video_incomplete"]


def test_a_whole_film_says_nothing(analyse, tmp_path):
    made, warnings = analyse(_clip(tmp_path / "film.mp4", 8, None, "-movflags", "+faststart"))
    assert (made, warnings) == (pytest.approx(8, abs=0.2), [])


@pytest.mark.parametrize("video,audio", [(6, 2.5), (2.5, 6)])
def test_a_track_that_ends_early_is_no_missing_end(analyse, tmp_path, video, audio):
    made, warnings = analyse(_clip(tmp_path / "film.mp4", video, audio))
    assert (made, warnings) == (pytest.approx(6, abs=0.2), [])


@pytest.mark.parametrize("name,cut", [("film.mov", ["-ss", "5"]), ("part.mkv", ["-output_ts_offset", "30"])])
def test_a_film_that_starts_later_is_whole(analyse, tmp_path, name, cut):
    """Trimmed on the phone (the start hidden by an edit list), or a part of
    a longer recording that kept its times."""
    whole = str(_clip(tmp_path / "whole.mp4", 8, None, "-g", "250"))
    before, after = (cut, []) if cut[0] == "-ss" else ([], cut)
    subprocess.run([pipeline.get_ffmpeg_path(), "-v", "error", "-y", *before, "-i", whole, "-c", "copy",
                    *after, str(tmp_path / name)], check=True)
    made, warnings = analyse(tmp_path / name)
    assert made > 2.5
    assert warnings == []


def test_a_header_without_a_length_and_an_upload_cut_by_the_quota(analyse, tmp_path):
    live = _clip(tmp_path / "live.webm", 5, None, "-live", "1", "-f", "webm")  # MediaRecorder's kind
    assert pipeline._media_duration(str(live)) == 0
    assert analyse(live)[1] == []
    made, warnings = analyse(_clip(tmp_path / "long.mp4", 9), _max_seconds=4)
    assert (made, warnings) == (pytest.approx(4, abs=0.2), [])


@pytest.mark.parametrize("header,made,missing", [
    (4.0, 1.67, True),       # the tester's film
    (4.0, 2.1, False),       # under two seconds: a last frame held, a rounded header
    (600.0, 575.0, False),   # under 5 %
    (600.0, 560.0, True),
    (600.0, 612.0, False),
    (0.0, 30.0, False),      # unknown
    (600.0, 0.0, False),
])
def test_how_much_must_be_missing(header, made, missing):
    assert pipeline.end_is_missing(header, made) is missing


def test_the_old_clients_get_words_and_the_app_the_code():
    assert errors.audio_warning_codes(["audio_quiet", "video_incomplete"]) == ["audio_quiet", "video_incomplete"]
    text, = errors.audio_warning_texts(["video_incomplete"])
    assert "end" in text and "Please" in text
