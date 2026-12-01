"""The normalize's own stream choice (pipeline._pick_streams): every
upload with a picture ffmpeg can decode comes out as a mezz — with and
without the proxy pass (SmartCam's path) — whatever else it carries;
one without fails at once as UnusableMediaError (the file's fault: the
worker doesn't retry it, test_wp4_queue.py).

ffmpeg's automatic choice failed these before (the production failure:
"Error opening output file …/normalized.mp4." after a cause line):

  (a) an image grid (HEIF) that outscores the video: -vf refused on the
      grid's complex filtergraph
  (b) a video stream of a codec ffmpeg doesn't know: "Decoding
      requested, but no decoder found for: none"
  (c) nothing to pick: a moov without tracks, a TS cut after its tables
  (d) audio the MP4 muxer refuses when copied (AMR, unsigned 8-bit PCM,
      A-law, mu-law, ADPCM, WMA, Nellymoser, DVD / Blu-ray PCM, MP3 at
      8 kHz, TrueHD, Apple's positional audio next to an iPhone's AAC)

The inputs are tiny files made here with the ffmpeg the normalize runs
(imageio-ffmpeg's, like test_pipeline_media.py), some patched byte by
byte into what a camera or a broken upload delivers. A case whose
encoder this ffmpeg lacks is skipped.
"""
from __future__ import annotations

import functools
import json
import struct
import subprocess
from pathlib import Path

import pytest

from backend import pipeline

FF = pipeline.get_ffmpeg_path()
FP = pipeline.get_ffprobe_path()
SIZE = "160x120"


@functools.lru_cache(maxsize=1)
def _encoders() -> frozenset[str]:
    out = subprocess.run([FF, "-hide_banner", "-encoders"],
                         capture_output=True, text=True).stdout
    return frozenset(line.split()[1] for line in out.splitlines()
                     if len(line.split()) > 1 and len(line.split()[0]) == 6)


def _needs(*encoders: str) -> None:
    missing = [e for e in encoders if e not in _encoders()]
    if missing:
        pytest.skip(f"this ffmpeg has no encoder {', '.join(missing)}")


def _make(path: Path, *args: str, video: str = SIZE, rate: int = 48000,
          seconds: float = 1.0) -> Path:
    """1 s of test picture (`video`, or no picture: "") and a tone at
    `rate` Hz, encoded with `args` into `path`."""
    src = []
    if video:
        src += ["-f", "lavfi", "-i",
                f"testsrc2=s={video}:r=30:d={seconds}"]
    src += ["-f", "lavfi", "-i", f"sine=f=440:r={rate}:d={seconds}"]
    subprocess.run([FF, "-v", "error", "-y", *src, *args, "-shortest",
                    str(path)], check=True)
    return path


H264 = ("-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p")


def _streams(path: Path) -> list[tuple[str, str]]:
    """(codec_type, codec_name) of every stream, in order."""
    r = subprocess.run([FP, "-v", "error", "-show_entries",
                        "stream=codec_type,codec_name", "-of", "json",
                        str(path)], capture_output=True, text=True,
                       check=True)
    return [(s.get("codec_type"), s.get("codec_name"))
            for s in json.loads(r.stdout)["streams"]]


def _chapters(path: Path) -> int:
    r = subprocess.run([FP, "-v", "error", "-show_chapters", "-of", "json",
                        str(path)], capture_output=True, text=True,
                       check=True)
    return len(json.loads(r.stdout).get("chapters") or [])


def _normalize(src: Path, tmp: Path, proxy: bool) -> tuple[Path, Path | None]:
    """The analysis' normalize of `src`: with the proxy pass (`proxy`) or
    the plain one (SmartCam's path); (mezz, proxy or None)."""
    out = tmp / "ws"
    out.mkdir(exist_ok=True)
    mezz, prox = out / "normalized.mp4", out / pipeline.PROXY_NAME
    made = pipeline._normalize_orientation(
        str(src), str(mezz), max_seconds=30.0,
        proxy_path=str(prox) if proxy else None, cfr_rate="30")
    assert made is proxy
    assert mezz.is_file()
    return mezz, (prox if proxy else None)


def _packets(path: Path, spec: str = "0:a:0") -> list[str]:
    """The payload hashes of one stream's packets (stream copy)."""
    r = subprocess.run([FF, "-v", "error", "-i", str(path), "-map", spec,
                        "-c", "copy", "-f", "framemd5", "-"],
                       capture_output=True, text=True, check=True)
    return [ln.rsplit(",", 1)[-1].strip() for ln in r.stdout.splitlines()
            if ln and not ln.startswith("#")]


# ── byte patches: what cameras and broken uploads deliver ───────────


def _sample_entries(data: bytes, fourcc: bytes) -> list[int]:
    """Offsets of the sample entries of type `fourcc` (an 'stsd' box's
    first entry: size, version/flags, entry count, entry size, type)."""
    out, i = [], 0
    while (i := data.find(b"stsd", i)) >= 0:
        if data[i + 16:i + 20] == fourcc:
            out.append(i + 16)
        i += 4
    return out


def _retag(src: Path, dst: Path, old: bytes, new: bytes) -> Path:
    """`src` with the sample entry `old` renamed `new` (a codec of
    another name — one ffmpeg doesn't know, or one it can't decode)."""
    data = bytearray(src.read_bytes())
    offsets = _sample_entries(bytes(data), old)
    assert offsets, old
    for at in offsets:
        data[at:at + 4] = new
    dst.write_bytes(bytes(data))
    return dst


def _without_tracks(src: Path, dst: Path) -> Path:
    """`src` with every track box renamed 'free': a moov without
    tracks (sizes unchanged, a well-formed file)."""
    data = bytearray(src.read_bytes())
    i = 0
    while (i := data.find(b"trak", i)) >= 0:
        data[i:i + 4] = b"free"
        i += 4
    dst.write_bytes(bytes(data))
    return dst


def _box(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(payload), kind) + payload


def _full_box(kind: bytes, payload: bytes, version: int = 0,
              flags: int = 0) -> bytes:
    return _box(kind, struct.pack(">I", version << 24 | flags) + payload)


def _child(data: bytes, start: int, end: int, kind: bytes) -> tuple[int, int]:
    """(offset, size) of the first `kind` box in data[start:end]."""
    i = start
    while i + 8 <= end:
        size, typ = struct.unpack(">I4s", data[i:i + 8])
        if typ == kind:
            return i, size
        i += size
    raise KeyError(kind)


def _hevc_tile(tmp: Path, n: int, side: int) -> tuple[bytes, bytes]:
    """(hvcC box, the frame) of one side x side HEVC picture."""
    mp4 = tmp / f"tile{n}.mp4"
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc2=s={side}x{side}:d=1,hue=h={90 * n}",
                    "-frames:v", "1", "-c:v", "libx265", "-preset",
                    "ultrafast", "-x265-params", "log-level=error",
                    "-pix_fmt", "yuv420p", "-tag:v", "hvc1", str(mp4)],
                   check=True)
    d = mp4.read_bytes()
    stbl = (0, len(d))          # moov > trak > mdia > minf > stbl
    for kind in (b"moov", b"trak", b"mdia", b"minf", b"stbl"):
        off, size = _child(d, *stbl, kind)
        stbl = (off + 8, off + size)
    stsd, _ = _child(d, *stbl, b"stsd")
    entry = stsd + 16                       # the hvc1 sample entry
    esize = struct.unpack(">I", d[entry:entry + 4])[0]
    hoff, hsize = _child(d, entry + 86, entry + esize, b"hvcC")
    stco, _ = _child(d, *stbl, b"stco")
    chunk = struct.unpack(">I", d[stco + 16:stco + 20])[0]
    stsz, _ = _child(d, *stbl, b"stsz")
    size = (struct.unpack(">I", d[stsz + 12:stsz + 16])[0]
            or struct.unpack(">I", d[stsz + 20:stsz + 24])[0])
    return d[hoff:hoff + hsize], d[chunk:chunk + size]


def _grid_meta(tiles: list[tuple[bytes, bytes]], side: int,
               data_at: int) -> tuple[bytes, bytes]:
    """(meta box, its item data) of a 1 x n grid of HEVC `tiles` — what
    an iPhone's HEIC photo is — the data placed at file offset
    `data_at`."""
    n = len(tiles)
    grid = struct.pack(">BBBBHH", 0, 0, 0, n - 1, side * n, side)
    items = [grid] + [t[1] for t in tiles]
    offsets, pos = [], data_at
    for item in items:
        offsets.append(pos)
        pos += len(item)
    infe = [_full_box(b"infe", struct.pack(">HH4s", 1, 0, b"grid") + b"\0",
                      version=2)]
    infe += [_full_box(b"infe", struct.pack(">HH4s", 2 + i, 0, b"hvc1")
                       + b"\0", version=2, flags=1) for i in range(n)]
    props = [t[0] for t in tiles] + [
        _full_box(b"ispe", struct.pack(">II", side, side)),
        _full_box(b"ispe", struct.pack(">II", side * n, side))]
    assoc = [struct.pack(">HBB", 1, 1, n + 2)] + [
        struct.pack(">HBBB", 2 + i, 2, 0x80 | (1 + i), n + 1)
        for i in range(n)]
    meta = _full_box(b"meta", b"".join([
        _full_box(b"hdlr", struct.pack(">I4s12s", 0, b"pict", b"\0" * 12)
                  + b"\0"),
        _full_box(b"pitm", struct.pack(">H", 1)),
        _full_box(b"iinf", struct.pack(">H", len(infe)) + b"".join(infe)),
        _full_box(b"iref", _box(b"dimg", struct.pack(">HH", 1, n) + b"".join(
            struct.pack(">H", 2 + i) for i in range(n)))),
        _box(b"iprp", _box(b"ipco", b"".join(props)) + _full_box(
            b"ipma", struct.pack(">I", len(assoc)) + b"".join(assoc))),
        _full_box(b"iloc", struct.pack(">BBH", 0x44, 0, len(items)) + b"".join(
            struct.pack(">HHHII", i + 1, 0, 1, off, len(item))
            for i, (off, item) in enumerate(zip(offsets, items)))),
    ]))
    return meta, b"".join(items)


def _with_grid(src: Path, dst: Path, tmp: Path, side: int = 128) -> Path:
    """`src` (an MP4 with its moov first) plus an image grid bigger than
    its video, in a top-level meta box and a second mdat."""
    tiles = [_hevc_tile(tmp, i, side) for i in (1, 2)]
    base = src.read_bytes()
    meta, _ = _grid_meta(tiles, side, 0)
    meta, data = _grid_meta(tiles, side, len(base) + len(meta) + 8)
    dst.write_bytes(base + meta + _box(b"mdat", data))
    return dst


def _heic_photo(dst: Path, tmp: Path, side: int = 128) -> Path:
    """A HEIC photo: the grid alone (no tracks)."""
    tiles = [_hevc_tile(tmp, i, side) for i in (1, 2)]
    ftyp = _box(b"ftyp", b"heic" + struct.pack(">I", 0) + b"mif1heic")
    meta, _ = _grid_meta(tiles, side, 0)
    meta, data = _grid_meta(tiles, side, len(ftyp) + len(meta) + 8)
    dst.write_bytes(ftyp + meta + _box(b"mdat", data))
    return dst


# ── (d) audio the MP4 refuses as it is: AAC now ─────────────────────

# (name, encoders needed, ffmpeg arguments, file name, tone rate)
REFUSED_AUDIO = [
    ("amr_nb", ("libopencore_amrnb",), (*H264, "-c:a", "libopencore_amrnb",
                                        "-ar", "8000", "-ac", "1",
                                        "-b:a", "12.2k"), "in.3gp", 8000),
    ("pcm_u8", (), (*H264, "-c:a", "pcm_u8"), "in.mov", 48000),
    ("pcm_alaw", (), (*H264, "-c:a", "pcm_alaw", "-ar", "8000"), "in.mov",
     8000),
    ("pcm_mulaw", (), (*H264, "-c:a", "pcm_mulaw", "-ar", "8000"), "in.mov",
     8000),
    ("adpcm_ima_qt", (), (*H264, "-c:a", "adpcm_ima_qt"), "in.mov", 48000),
    ("wmav2", ("wmv2", "wmav2"), ("-c:v", "wmv2", "-c:a", "wmav2"), "in.wmv",
     44100),
    ("nellymoser", ("flv", "nellymoser"), ("-c:v", "flv", "-c:a",
                                           "nellymoser", "-ac", "1"),
     "in.flv", 44100),
    ("pcm_dvd", ("mpeg2video", "pcm_dvd"), ("-c:v", "mpeg2video", "-c:a",
                                            "pcm_dvd", "-f", "vob"),
     "in.mpg", 48000),
    ("pcm_bluray", ("pcm_bluray",), (*H264, "-c:a", "pcm_bluray"), "in.m2ts",
     48000),
    ("mp3_8k", ("libmp3lame",), (*H264, "-c:a", "libmp3lame", "-ar", "8000",
                                 "-b:a", "16k"), "in.mov", 8000),
    ("truehd", ("truehd",), (*H264, "-c:a", "truehd", "-strict", "-2"),
     "in.mp4", 48000),
    ("speex", ("libspeex",), ("-c:v", "flv", "-c:a", "libspeex", "-ac", "1"),
     "in.flv", 16000),
]


@pytest.mark.parametrize("proxy", [True, False], ids=["proxy", "plain"])
@pytest.mark.parametrize("name,encoders,args,fname,rate", REFUSED_AUDIO,
                         ids=[c[0] for c in REFUSED_AUDIO])
def test_audio_the_mp4_refuses_becomes_aac(tmp_path, proxy, name, encoders,
                                           args, fname, rate):
    _needs(*encoders)
    src = _make(tmp_path / fname, *args, rate=rate)
    mezz, prox = _normalize(src, tmp_path, proxy)
    assert _streams(mezz) == [("video", "h264"), ("audio", "aac")], name
    if prox:
        assert _streams(prox) == [("video", "h264"), ("audio", "aac")]


@pytest.mark.parametrize("proxy", [True, False], ids=["proxy", "plain"])
def test_positional_audio_next_to_aac_keeps_the_aac(tmp_path, proxy):
    """An iPhone's spatial audio: a 4-channel track of a codec this
    ffmpeg can't decode (Apple's APAC, flagged default) next to the AAC.
    ffmpeg's own choice (most channels) copied the APAC — the MP4 muxer
    refused it; the normalize keeps the AAC, bit for bit."""
    base = _make(tmp_path / "base.mov", *H264, "-map", "0:v", "-map", "1:a",
                 "-map", "1:a", "-c:a:0", "pcm_s16le", "-ac:a:0", "4",
                 "-c:a:1", "aac", "-disposition:a:0", "default",
                 "-disposition:a:1", "default")
    # (4-channel PCM is an 'lpcm' entry in a MOV)
    src = _retag(base, tmp_path / "in.mov", b"lpcm", b"apac")
    picked = pipeline._pick_streams(str(src))
    assert (picked.audio, picked.audio_codec) == (2, "aac")
    mezz, prox = _normalize(src, tmp_path, proxy)
    assert _streams(mezz) == [("video", "h264"), ("audio", "aac")]
    assert _packets(mezz) == _packets(src, "0:2")
    if prox:
        assert _packets(prox) == _packets(src, "0:2")
    # the pre-check measures that stream, not the one it can't decode
    level = pipeline._precheck_audio(str(src), audio=picked.audio)
    assert level["mean_db"] is not None
    assert "audio_silent" not in level["warnings"]


# ── what the MP4 holds as it is: copied, the proxy plays it ─────────


@pytest.mark.parametrize("proxy", [True, False], ids=["proxy", "plain"])
def test_aac_stays_bit_identical(tmp_path, proxy):
    src = _make(tmp_path / "in.mp4", *H264, "-c:a", "aac", "-b:a", "96k")
    mezz, prox = _normalize(src, tmp_path, proxy)
    assert _packets(mezz) == _packets(src)
    if prox:
        assert _packets(prox) == _packets(src)


def test_pcm_is_kept_in_the_mezz_and_aac_in_the_proxy(tmp_path):
    """PCM the MP4 holds as it is stays PCM in the mezz (lossless, the
    render reads it); the proxy — what the browser plays — gets AAC,
    as does the proxy SmartCam's path makes from the mezz."""
    src = _make(tmp_path / "in.mov", *H264, "-c:a", "pcm_s16le")
    mezz, prox = _normalize(src, tmp_path, True)
    assert _streams(mezz) == [("video", "h264"), ("audio", "pcm_s16le")]
    assert _streams(prox) == [("video", "h264"), ("audio", "aac")]
    again = tmp_path / "again.mp4"
    assert pipeline._make_proxy(str(mezz), str(again))
    assert _streams(again) == [("video", "h264"), ("audio", "aac")]


@pytest.mark.parametrize("proxy", [True, False], ids=["proxy", "plain"])
def test_only_one_video_and_one_audio_are_kept(tmp_path, proxy):
    """Subtitles, a data track, cover art and chapters stay behind."""
    srt = tmp_path / "subs.srt"
    srt.write_text("1\n00:00:00,100 --> 00:00:00,800\nline\n")
    chapters = tmp_path / "chapters.txt"
    chapters.write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\n"
                        "START=0\nEND=500\ntitle=one\n[CHAPTER]\n"
                        "TIMEBASE=1/1000\nSTART=500\nEND=1000\ntitle=two\n")
    cover = _make(tmp_path / "cover.png", "-frames:v", "1", video="320x320")
    src = tmp_path / "in.mp4"
    subprocess.run([FF, "-v", "error", "-y",
                    "-f", "lavfi", "-i", f"testsrc2=s={SIZE}:r=30:d=1",
                    "-f", "lavfi", "-i", "sine=f=440:r=48000:d=1",
                    "-i", str(srt), "-i", str(cover), "-i", str(chapters),
                    "-map", "0:v", "-map", "1:a", "-map", "2:s",
                    "-map", "3:v", "-map_chapters", "4", *H264,
                    "-c:v:1", "png", "-disposition:v:1", "attached_pic",
                    "-c:a", "aac", "-c:s", "mov_text", str(src)],
                   check=True)
    # (the chapters are a text track of their own, too)
    assert {("subtitle", "mov_text"), ("video", "png"),
            ("data", "bin_data")} <= set(_streams(src))
    assert _chapters(src) == 2
    mezz, prox = _normalize(src, tmp_path, proxy)
    for out in (mezz, prox) if prox else (mezz,):
        assert _streams(out) == [("video", "h264"), ("audio", "aac")]
        assert _chapters(out) == 0


@pytest.mark.parametrize("proxy", [True, False], ids=["proxy", "plain"])
def test_a_codec_older_ffprobes_dont_know_is_decoded_first(tmp_path, proxy):
    """Samsung's APV: "unknown" to ffprobe up to 7.1, decoded by the
    ffmpeg the normalize runs — taken once ffmpeg decoded a picture."""
    _needs("liboapv")
    src = _make(tmp_path / "in.mp4", "-c:v", "liboapv", "-c:a", "aac",
                video="256x144")
    mezz, prox = _normalize(src, tmp_path, proxy)
    assert _streams(mezz) == [("video", "h264"), ("audio", "aac")]


# ── (a) an image grid bigger than the video ──────────────────────────


@pytest.mark.parametrize("proxy", [True, False], ids=["proxy", "plain"])
def test_an_image_grid_never_replaces_the_video(tmp_path, proxy):
    """An MP4 that also carries a HEIF tile grid (an iPhone photo's
    layout) bigger than its video: ffmpeg's own choice took the grid —
    a complex filtergraph's output, where -vf is refused; the normalize
    keeps the video."""
    _needs("libx265")
    base = _make(tmp_path / "base.mp4", *H264, "-c:a", "aac",
                 "-movflags", "+faststart")
    src = _with_grid(base, tmp_path / "in.mp4", tmp_path)
    mezz, prox = _normalize(src, tmp_path, proxy)
    assert _streams(mezz) == [("video", "h264"), ("audio", "aac")]
    r = subprocess.run([FP, "-v", "error", "-select_streams", "v:0",
                        "-show_entries", "stream=width,height", "-of",
                        "csv=p=0", str(mezz)], capture_output=True,
                       text=True, check=True)
    assert r.stdout.strip() == SIZE.replace("x", ",")


@pytest.mark.parametrize("proxy", [True, False], ids=["proxy", "plain"])
def test_a_heic_photo_comes_out_as_a_picture(tmp_path, proxy):
    """The grid alone (the production failure's other shape): ffmpeg's
    own choice took the grid's filtergraph and refused -vf on it. An
    older ffprobe can't read HEIF at all (ffmpeg's first picture is
    mapped then), a newer one lists the tiles as dependent streams: the
    first tile comes out — a photo is no video, the analysis then says
    so (no audio)."""
    _needs("libx265")
    src = _heic_photo(tmp_path / "in.heic", tmp_path)
    mezz, prox = _normalize(src, tmp_path, proxy)
    assert _streams(mezz) == [("video", "h264")]
    if prox:
        assert _streams(prox) == [("video", "h264")]


# ── (b) / (c) no picture ffmpeg can decode: the file's fault ─────────


def _unknown_codec(tmp: Path) -> Path:
    base = _make(tmp / "base.mp4", *H264, "-c:a", "aac")
    return _retag(base, tmp / "in.mp4", b"avc1", b"zzzz")


def _no_tracks(tmp: Path) -> Path:
    base = _make(tmp / "base.mp4", *H264, "-c:a", "aac")
    return _without_tracks(base, tmp / "in.mp4")


def _ts_tables_only(tmp: Path) -> Path:
    """A TS cut right after its tables: streams declared, no packets."""
    full = _make(tmp / "full.ts", *H264, "-c:a", "aac", "-f", "mpegts")
    cut = tmp / "in.ts"
    cut.write_bytes(full.read_bytes()[:188 * 3])
    return cut


@pytest.mark.parametrize("proxy", [True, False], ids=["proxy", "plain"])
@pytest.mark.parametrize("make", [_unknown_codec, _no_tracks, _ts_tables_only],
                         ids=["unknown_codec", "no_tracks", "ts_tables_only"])
def test_no_decodable_picture_is_unusable_media(tmp_path, proxy, make):
    src = make(tmp_path)
    with pytest.raises(pipeline.UnusableMediaError) as e:
        _normalize(src, tmp_path, proxy)
    assert type(e.value) is pipeline.UnusableMediaError
    assert e.value.code == "unreadable_video"
    # the job code every normalize failure gets, and nothing else
    assert str(e.value).startswith("ffmpeg orientation-normalize")
    assert not (tmp_path / "ws" / "normalized.mp4").exists()


@pytest.mark.parametrize("proxy", [True, False], ids=["proxy", "plain"])
def test_an_audio_file_is_no_video(tmp_path, proxy):
    src = _make(tmp_path / "in.m4a", "-c:a", "aac", video="")
    with pytest.raises(pipeline.NoVideoError) as e:
        _normalize(src, tmp_path, proxy)
    assert e.value.code == "no_video"


def test_a_codec_this_ffmpeg_cant_decode_is_ours(tmp_path):
    """A codec ffmpeg knows but this build has no decoder for (EVC):
    the same on every attempt, but a build that lost a decoder is ours
    — NoDecoderError (the worker: failed at once, counted as ours)."""
    base = _make(tmp_path / "base.mp4", *H264, "-c:a", "aac")
    src = _retag(base, tmp_path / "in.mp4", b"avc1", b"evc1")
    if "evc" not in pipeline._without_decoder(FF):
        pytest.skip("this ffmpeg decodes EVC")
    with pytest.raises(pipeline.NoDecoderError) as e:
        _normalize(src, tmp_path, True)
    assert e.value.code == "no_decoder"
    assert "evc" in str(e.value)


def test_unreadable_input_still_maps_the_first_streams(tmp_path, monkeypatch):
    """ffprobe can't read it: ffmpeg's first picture and first sound
    (as AAC) — the normalize itself says what's wrong, if anything."""
    src = _make(tmp_path / "in.mov", *H264, "-c:a", "pcm_u8")
    monkeypatch.setattr(pipeline, "get_ffprobe_path", lambda: "/nonexistent")
    streams = pipeline._streams_for(str(src))
    assert streams.probed is False
    monkeypatch.undo()
    out = tmp_path / "plain.mp4"
    pipeline._normalize_orientation(str(src), str(out), streams=streams)
    assert _streams(out) == [("video", "h264"), ("audio", "aac")]


def test_without_decoder_lists_known_codecs_only():
    names = pipeline._without_decoder(FF)
    assert "h264" not in names and "aac" not in names
    assert "=" not in names and "" not in names
    assert pipeline._without_decoder("/nonexistent/ffmpeg") == frozenset()
