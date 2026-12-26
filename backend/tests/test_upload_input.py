"""An upload is one video file by itself (src/ffmpeg_utils.py
upload_input): ffmpeg and ffprobe open the formats that phones, cameras
and screen recorders write, and read nothing but the upload.

  - Every format the web app and backend/uploads.py VIDEO_EXTS take is
    read by each probe and by the normalize, also under a wrong name.
  - A file of another kind (a song, a photo, a text that lists files) is
    no video: said by the header probe before a job exists, and by the
    analysis once and for all.
  - Every call that may get an upload opens it that way: looked up in the
    sources, and in what an analysis really starts.
"""
from __future__ import annotations

import ast
import functools
import http.server
import subprocess
import threading
from pathlib import Path

import pytest

import backend.main as M
from backend import length_cap, modal_analyze, pipeline, uploads, worker
from src.ffmpeg_utils import UPLOAD_FORMATS, other_format, upload_input
from test_analysis_doc import fake_transcription  # noqa: F401 (fixture)

REPO = Path(__file__).resolve().parents[2]
FF = pipeline.get_ffmpeg_path()


@functools.lru_cache(maxsize=1)
def _encoders() -> frozenset[str]:
    out = subprocess.run([FF, "-hide_banner", "-encoders"],
                         capture_output=True, text=True).stdout
    return frozenset(line.split()[1] for line in out.splitlines()
                     if len(line.split()) > 1)


def _make(path: Path, *args: str, size: str = "160x120", rate: int = 25,
          picture: bool = True, sound: bool = True) -> Path:
    """1 s of test picture and a tone, encoded with `args` into `path`."""
    lacking = {args[i + 1] for i, a in enumerate(args)
               if a in ("-c:v", "-c:a") and args[i + 1] != "copy"} - _encoders()
    if lacking:
        pytest.skip(f"this ffmpeg has no encoder {', '.join(lacking)}")
    src = []
    if picture:
        src += ["-f", "lavfi", "-i", f"testsrc=s={size}:r={rate}:d=1"]
    if sound:
        src += ["-f", "lavfi", "-i", "sine=f=440:r=48000:d=1"]
    subprocess.run([FF, "-v", "error", "-y", *src, *args, str(path)],
                   check=True)
    return path


X264 = ("-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p")
AAC = ("-c:a", "aac")
# (name of the file, how it is made): what phones, cameras and screen
# recorders write, one per format and ending.
VIDEOS: dict[str, tuple[tuple[str, ...], dict]] = {
    "phone.mp4": ((*X264, *AAC), {}),
    "phone.mov": ((*X264, "-c:a", "pcm_s16le"), {}),
    "phone.qt": ((*X264, *AAC, "-f", "mov"), {}),
    "store.m4v": ((*X264, *AAC, "-f", "ipod"), {}),
    "browser.webm": (("-c:v", "libvpx", "-c:a", "libopus"), {}),
    "screen.mkv": ((*X264, "-c:a", "ac3"), {}),
    "camera.avi": (("-c:v", "mjpeg", "-pix_fmt", "yuvj420p",
                    "-c:a", "pcm_s16le"), {}),
    "old.3gp": (("-c:v", "h263", "-c:a", "libopencore_amrnb", "-ar", "8000",
                 "-ac", "1", "-f", "3gp"), {"size": "176x144", "rate": 15}),
    "old.3g2": (("-c:v", "mpeg4", *AAC, "-f", "3g2"), {}),
    "camcorder.mts": ((*X264, "-c:a", "ac3", "-f", "mpegts",
                       "-mpegts_m2ts_mode", "1"), {}),
    "camcorder.m2ts": ((*X264, "-c:a", "ac3", "-f", "mpegts",
                        "-mpegts_m2ts_mode", "1"), {}),
    "tv.ts": ((*X264, *AAC, "-f", "mpegts"), {}),
    "camcorder.mpg": (("-c:v", "mpeg2video", "-c:a", "mp2"), {}),
    "disc.mpeg": (("-c:v", "mpeg2video", "-c:a", "ac3", "-f", "vob"), {}),
    "windows.wmv": (("-c:v", "wmv2", "-c:a", "wmav2"), {}),
    "stream.flv": ((*X264, *AAC), {}),
    "linux.ogv": (("-c:v", "libtheora", "-c:a", "libvorbis"), {}),
    "tape.dv": (("-c:v", "dvvideo", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le",
                 "-ac", "2"), {"size": "720x576"}),
    "studio.mxf": (("-c:v", "mpeg2video", "-c:a", "pcm_s16le"), {}),
    # an iPhone's HDR take: 10-bit HEVC with HLG colours
    "hdr.mov": (("-c:v", "libx265", "-x265-params", "log-level=error",
                 "-pix_fmt", "yuv420p10le", "-tag:v", "hvc1",
                 "-color_primaries", "bt2020", "-color_trc", "arib-std-b67",
                 "-colorspace", "bt2020nc", *AAC), {}),
    # another format than its name says
    "webm-in-truth.mp4": (("-c:v", "libvpx", "-c:a", "libopus",
                           "-f", "webm"), {}),
    "ts-in-truth.mov": ((*X264, *AAC, "-f", "mpegts"), {}),
    "mp4-in-truth.wmv": ((*X264, *AAC, "-f", "mp4"), {}),
}


class _Served:
    """A web server on this machine: the files put there, by ranges, and
    every address asked for."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.asked: list[str] = []
        served = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                name = self.path.split("?")[0].lstrip("/")
                served.asked.append(name)
                body = served.files.get(name)
                if body is None:
                    self.send_error(404)
                    return
                at = int((self.headers.get("Range") or "bytes=0-")
                         .removeprefix("bytes=").split("-")[0])
                self.send_response(206)
                self.send_header("Content-Range",
                                 f"bytes {at}-{len(body) - 1}/{len(body)}")
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(len(body) - at))
                self.end_headers()
                try:
                    self.wfile.write(body[at:])
                except OSError:
                    pass            # ffprobe has what it needs

            def log_message(self, *_a) -> None:
                pass
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0),
                                                      Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever,
                         daemon=True).start()

    def url(self, name: str) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/{name}"

    def put(self, path: Path) -> str:
        """The address of `path`'s bytes, as a presigned one looks."""
        self.files[path.name] = path.read_bytes()
        return self.url(path.name) + "?X-Amz-Signature=abc"


@pytest.fixture
def served(monkeypatch):
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    s = _Served()
    yield s
    s.server.shutdown()
    s.server.server_close()


# ── what an upload may be ────────────────────────────────────────────


def test_every_ending_an_upload_may_have_is_tried():
    """A new ending in backend/uploads.py needs a file here."""
    assert uploads.VIDEO_EXTS - {Path(n).suffix for n in VIDEOS} == {".hevc"}


@pytest.mark.parametrize("name", VIDEOS)
def test_every_real_video_is_read(tmp_path, served, name):
    args, how = VIDEOS[name]
    clip = _make(tmp_path / name, *args, **how)
    remote = M._probe_remote(served.put(clip))
    assert remote[1:] == (True, True) and remote.unreadable is False
    assert remote[0] == pytest.approx(1.0, abs=0.2)
    assert M._probe_streams(str(clip)) == (True, True)
    assert length_cap.picture_of(length_cap.probe_streams(str(clip))) \
        == remote.picture
    for measured in (M._probe_duration(str(clip)),
                     worker.probe_duration(str(clip)),
                     modal_analyze.measure_s(clip)):
        assert measured == pytest.approx(1.0, abs=0.2)
    mezz = tmp_path / "normalized.mp4"
    cfr = pipeline.cfr_rate_of(str(clip))
    pipeline._normalize_orientation(str(clip), str(mezz),
                                    cfr_rate=cfr[0] if cfr else None)
    assert pipeline._media_duration(str(mezz)) == pytest.approx(1.0, abs=0.2)
    assert pipeline._has_audio(str(mezz))


@pytest.mark.parametrize("name,args", [
    ("bare.hevc", ("-c:v", "libx265", "-x265-params", "log-level=error",
                   "-f", "hevc")),
    ("bare.h264", (*X264, "-f", "h264")),
    ("bare.m2v", ("-c:v", "mpeg2video", "-f", "mpeg2video")),
])
def test_a_bare_picture_stream_has_no_sound(tmp_path, served, name, args):
    """Read as what it is: the refusal is "no sound track"."""
    clip = _make(tmp_path / name, *args, sound=False)
    assert M._probe_remote(served.put(clip))[1:] == (False, True)
    assert M._probe_streams(str(clip)) == (False, True)


def test_a_recording_without_a_length_is_measured(tmp_path, served):
    """A browser's recording as a stream: no length in its header."""
    clip = _make(tmp_path / "stream.webm", "-c:v", "libvpx", "-c:a", "libopus",
                 "-f", "webm", "-live", "1")
    assert M._probe_remote(served.put(clip)) == (None, True, True)
    assert modal_analyze.measure_s(clip) == pytest.approx(1.0, abs=0.2)


# ── what is no video ─────────────────────────────────────────────────


@pytest.mark.parametrize("name,args", [
    ("song.mp3", ("-c:a", "libmp3lame")), ("song.wav", ()),
    ("song.flac", ("-c:a", "flac")), ("song.aac", (*AAC, "-f", "adts")),
    ("song.ogg", ("-c:a", "libvorbis")), ("song.m4a", AAC),
])
def test_a_song_is_told_from_a_video(tmp_path, served, name, args):
    """Sound and no picture: 400 no_video (this is an audio file)."""
    song = _make(tmp_path / name, *args, picture=False)
    assert M._probe_remote(served.put(song))[1:] == (True, False)
    assert M._probe_streams(str(song)) == (True, False)
    with pytest.raises(pipeline.NoVideoError):
        pipeline._pick_streams(str(song))


def _lists_of_files(url: str) -> dict[str, str]:
    """Texts that name other files: a player's way to a video in parts."""
    return {
        "manifest": '<?xml version="1.0"?>\n<MPD '
                    'xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" '
                    'profiles="urn:mpeg:dash:profile:isoff-on-demand:2011" '
                    'mediaPresentationDuration="PT1S"><Period><AdaptationSet '
                    'mimeType="video/mp4"><Representation id="1" '
                    f'bandwidth="1"><BaseURL>{url}</BaseURL></Representation>'
                    "</AdaptationSet></Period></MPD>\n",
        "playlist.m3u8": "#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1.0,\n"
                         f"{url}\n#EXT-X-ENDLIST\n",
        "parts": f"ffconcat version 1.0\nfile '{url}'\n",
        "session": "v=0\no=- 0 0 IN IP4 127.0.0.1\ns=x\n"
                   "c=IN IP4 127.0.0.1\nt=0 0\nm=video 5004 RTP/AVP 96\n"
                   "a=rtpmap:96 H264/90000\n",
    }


@pytest.mark.parametrize("ending", ["", ".mp4"])
@pytest.mark.parametrize("name", list(_lists_of_files("")))
def test_a_list_of_files_is_no_video(tmp_path, served, name, ending):
    """None of the calls that open an upload reads anything else."""
    part = _make(tmp_path / "part.mp4", *X264, *AAC)
    served.put(part)
    upload = tmp_path / (name + ending)
    upload.write_text(_lists_of_files(served.url("part.mp4"))[name])
    probed = M._probe_remote(served.put(upload))
    assert tuple(probed) == (None, None, None) and probed.picture is None
    assert M._probe_streams(str(upload)) == (None, None)
    assert length_cap.probe_streams(str(upload)) is None
    for measure in (M._probe_duration, worker.probe_duration):
        assert measure(str(upload)) is None
    assert modal_analyze.measure_s(upload) is None
    with pytest.raises(RuntimeError):
        pipeline._normalize_orientation(str(upload),
                                        str(tmp_path / "normalized.mp4"))
    assert set(served.asked) == {upload.name}


def test_another_kind_of_file_is_refused_for_certain(tmp_path, served):
    """A photo, a manifest: `unreadable`, so POST /jobs answers 400
    unreadable_video, and an analysis isn't tried again."""
    photo = _make(tmp_path / "photo.jpg", "-frames:v", "1", sound=False)
    manifest = tmp_path / "manifest.mp4"
    manifest.write_text(_lists_of_files(served.url("part.mp4"))["manifest"])
    for upload in (photo, manifest):
        assert M._probe_remote(served.put(upload)).unreadable is True
        with pytest.raises(pipeline.UnusableMediaError) as e:
            pipeline._pick_streams(str(upload))
        assert e.value.code == "unreadable_video"


# ffprobe 6.1 and 7.1, -v error, a song and a video behind a presigned URL
_A_SONG = ("[mp3 @ 0x55d1] Format not on whitelist 'mov,avi'\n"
           "https://r2/x?sig: Invalid argument")


@pytest.mark.parametrize("stderr,kind,certain", [
    (_A_SONG, "mp3", True),
    # the network's word next to it: nothing is certain
    ("[https @ 0x55d0] Stream ends prematurely at 100, should be 900\n"
     + _A_SONG, "mp3", False),
    ("[mov,mp4,m4a,3gp,3g2,mj2 @ 0x55d1] moov atom not found\n"
     "https://r2/x?sig: Invalid data found when processing input",
     None, False),
    ("https://r2/x?sig: Invalid data found when processing input", None, True),
    ("", None, False), (None, None, False),
])
def test_what_ffprobe_says_of_another_kind(stderr, kind, certain):
    assert other_format(stderr) == kind
    assert M._no_media(stderr) is certain


# ── every call opens an upload that way ──────────────────────────────


@pytest.mark.parametrize("src,protocols", [
    ("https://account.r2.cloudflarestorage.com/b/k?X=1", "https,tls,tcp"),
    ("http://127.0.0.1:9000/b/k", "http,tcp"),
    ("/tmp/jobs/x/source.mp4", "file"),
    (Path("/tmp/jobs/x/source.mp4"), "file"),
    ("concat:/tmp/a.ts|/tmp/b.ts", "file"),
])
def test_the_options_of_an_upload(src, protocols):
    assert upload_input(src) == [
        "-protocol_whitelist", protocols,
        "-format_whitelist", ",".join(UPLOAD_FORMATS),
        "-max_pixels", "37000000", "-i", str(src)]


# The functions that open only files we made ourselves (the normalized
# video and what comes of it: proxy, preview, clips, exports, the sound cut
# out of it), never an upload.
OUR_OWN = {
    "backend/audio_analysis.py": {"analyze_audio"},
    "backend/captions_v2.py": {"probe", "render_primary"},
    "backend/ears.py": {"_flac"},
    "backend/pipeline.py": {
        "_apply_segment_effects", "_audio_decode_cmd", "_concat_frame_exact",
        "_concat_preview", "_export_format", "_extract_hook_clip",
        "_ffmpeg_cuts_preview", "_first_audio", "_generate_thumbnail",
        "_grab_thumbnail", "_has_audio", "_image_size", "_make_proxy",
        "_mezz_through", "_pick_best_frame", "_scale_down", "_square_mezz",
        "_start_time", "_video_size", "make_filmstrip", "make_poster"},
    "backend/recut.py": {"_encode", "_picture", "_read_video", "recut",
                         "sound"},
    "backend/span_transcribe.py": {"extract_audio"},
    "backend/whisper_groq.py": {"_extract_chunk", "_probe_duration"},
}
# ... and those that open no file at all.
NO_FILE = {"_ffmpeg", "ensure_ffmpeg_in_path", "filter_complex_args",
           "get_ffmpeg_path", "get_ffprobe_path", "upload_input"}
_FINDERS = {"get_ffmpeg_path", "get_ffprobe_path", "_ffmpeg"}


def _ffmpeg_calls() -> dict[str, dict[str, bool]]:
    """file -> {function that starts ffmpeg or ffprobe, or names an input
    (-i): does it open it with upload_input alone?}"""
    out: dict[str, dict[str, bool]] = {}
    files = [p for p in sorted((REPO / "backend").rglob("*.py"))
             if not {"tests", "node_modules"} & set(p.parts)]
    for path in [*files, REPO / "src/ffmpeg_utils.py"]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            called = {getattr(c.func, "id", getattr(c.func, "attr", None))
                      for c in ast.walk(fn) if isinstance(c, ast.Call)}
            words = {e.value for a in ast.walk(fn) if isinstance(a, ast.List)
                     for e in a.elts if isinstance(e, ast.Constant)}
            if (called & _FINDERS or words & {"ffmpeg", "ffprobe", "-i"}):
                out.setdefault(str(path.relative_to(REPO)), {})[fn.name] = (
                    "upload_input" in called and "-i" not in words)
    return out


def test_every_ffmpeg_call_is_known():
    """A new call of ffmpeg or ffprobe opens what it reads with
    upload_input - or belongs in OUR_OWN, if no upload can ever reach it."""
    calls = _ffmpeg_calls()
    unknown = [f"{file}: {fn}" for file, fns in calls.items()
               for fn, helped in fns.items()
               if not helped and fn not in NO_FILE
               and fn not in OUR_OWN.get(file, ())]
    assert unknown == []
    gone = [f"{file}: {fn}" for file, fns in OUR_OWN.items() for fn in fns
            if calls.get(file, {}).get(fn, True)]
    assert gone == []


def test_an_analysis_opens_its_upload_that_way(tmp_path, monkeypatch,
                                               fake_transcription):  # noqa: F811
    """Every process a whole analysis starts with the upload's path."""
    started: list[list[str]] = []

    class Popen(subprocess.Popen):
        def __init__(self, args, *a, **kw):
            if isinstance(args, (list, tuple)):
                started.append([str(x) for x in args])
            super().__init__(args, *a, **kw)
    upload = _make(tmp_path / "upload.mp4", *X264, *AAC)
    monkeypatch.setattr(subprocess, "Popen", Popen)
    pipeline.analyze_only(str(upload), str(tmp_path / "job"),
                          {"target_aspect": "9:16"})
    opened = [argv for argv in started if str(upload) in argv]
    assert len(opened) >= 8
    want = upload_input(upload)
    for argv in opened:
        at = argv.index(str(upload))
        assert argv[at + 1 - len(want):at + 1] == want, argv
