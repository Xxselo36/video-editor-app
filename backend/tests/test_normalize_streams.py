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

and the normalize's own choice must not lose what ffmpeg's took: a
stream ffprobe can't size that starts mid-GOP (a cut TS), the track
with the frames or the sound next to one the header declares but that
holds no sample.

The inputs are tiny files made here with the ffmpeg the normalize runs
(imageio-ffmpeg's, like test_pipeline_media.py), some patched byte by
byte into what a camera or a broken upload delivers. A case whose
encoder this ffmpeg lacks is skipped.
"""
from __future__ import annotations

import errno
import functools
import json
import struct
import subprocess
from pathlib import Path

import pytest

from backend import errors, pipeline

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


def _empty_track(src: Path, dst: Path, n: int) -> Path:
    """`src` with its `n`-th track (from 1) holding no sample: the counts
    of its sample tables zeroed, its sample description (codec, size,
    channels) kept — what a recorder that never wrote to a track
    leaves."""
    d = bytearray(src.read_bytes())
    moov, size = _child(d, 0, len(d), b"moov")
    traks, i = [], moov + 8
    while i + 8 <= moov + size:
        box, kind = struct.unpack(">I4s", d[i:i + 8])
        if kind == b"trak":
            traks.append((i + 8, i + box))
        i += box
    span = traks[n - 1]
    for kind in (b"mdia", b"minf", b"stbl"):
        at, box = _child(d, *span, kind)
        span = (at + 8, at + box)
    i = span[0]
    while i + 8 <= span[1]:
        box, kind = struct.unpack(">I4s", d[i:i + 8])
        if kind in (b"stts", b"ctts", b"stss", b"stsc", b"stco", b"co64"):
            struct.pack_into(">I", d, i + 12, 0)          # entries
        elif kind == b"stsz":
            struct.pack_into(">II", d, i + 12, 0, 0)      # size, samples
        i += box
    dst.write_bytes(bytes(d))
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


def _grid_first(src: Path, dst: Path, tmp: Path, side: int = 128) -> Path:
    """`src` (an MP4 with its moov first) with an image grid bigger than
    its video in a top-level meta box BEFORE the moov, the grid's data
    right after it (an animated AVIF's / a HEIF sequence's layout): the
    ffmpeg the normalize runs numbers the grid's tiles first, an older
    ffprobe doesn't see them (its 0 is the video, ffmpeg's 0 a tile)."""
    tiles = [_hevc_tile(tmp, i, side) for i in (1, 2)]
    base = src.read_bytes()
    boxes, i = {}, 0
    while i + 8 <= len(base):
        size, kind = struct.unpack(">I4s", base[i:i + 8])
        boxes.setdefault(kind, (i, size))
        i += size
    (ftyp_at, ftyp_size), (moov_at, moov_size) = boxes[b"ftyp"], boxes[b"moov"]
    assert ftyp_at == 0 and moov_at == ftyp_size, "moov must follow ftyp"
    meta, _ = _grid_meta(tiles, side, 0)
    meta, data = _grid_meta(tiles, side, ftyp_size + len(meta) + 8)
    grid = meta + _box(b"mdat", data)
    moov = bytearray(base[moov_at:moov_at + moov_size])
    k = 0                       # the chunk offsets move by the grid's size
    while (k := moov.find(b"stco", k)) >= 0:
        n = struct.unpack(">I", moov[k + 8:k + 12])[0]
        for e in range(n):
            q = k + 12 + 4 * e
            moov[q:q + 4] = struct.pack(
                ">I", struct.unpack(">I", moov[q:q + 4])[0] + len(grid))
        k += 4
    dst.write_bytes(base[:ftyp_size] + grid + bytes(moov)
                    + base[moov_at + moov_size:])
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


@pytest.mark.parametrize("tag", [b"zzzz", b"apac"],
                         ids=["unknown_codec", "positional_only"])
def test_sound_only_in_a_codec_ffmpeg_cant_decode_is_unusable(tmp_path,
                                                              tag):
    """The only sound is in a codec ffmpeg doesn't know, or one it can't
    decode (Apple's positional audio alone): a mezz without it made the
    analysis say "This video has no audio track" — wrong, and nothing
    to act on. It fails at once as a video ffmpeg can't read (export it
    again); a codec this ffmpeg knows but can't decode is ours, as for
    the picture (NoDecoderError)."""
    base = _make(tmp_path / "base.mov", *H264, "-c:a", "pcm_s16le")
    src = _retag(base, tmp_path / "in.mov", b"sowt", tag)
    with pytest.raises(pipeline.UnusableMediaError) as e:
        _normalize(src, tmp_path, True)
    assert errors.analysis_error_code(e.value, str(e.value)) == (
        "unreadable_video")
    assert not (tmp_path / "ws" / "normalized.mp4").exists()
    if tag == b"apac" and "apple_apac" in pipeline._without_decoder(FF):
        assert type(e.value) is pipeline.NoDecoderError
        assert "audio codec apple_apac" in str(e.value)
    else:
        assert type(e.value) is pipeline.UnusableMediaError
        assert "the only sound" in str(e.value)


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


def _ts_cut_mid_gop(tmp: Path) -> Path:
    """An H.264 TS that starts 1 s into a 10 s GOP (a recording cut
    without re-encoding): no SPS within the 7 s ffprobe reads of a TS
    (its size: 0x0), 270 packets that don't decode before the first
    IDR, then 16 s that do."""
    full = tmp / "full.ts"
    subprocess.run([FF, "-v", "error", "-y",
                    "-f", "lavfi", "-i", f"testsrc2=s={SIZE}:r=30:d=26",
                    "-f", "lavfi", "-i", "sine=f=440:r=48000:d=26",
                    *H264, "-g", "300", "-keyint_min", "300",
                    "-sc_threshold", "0", "-bf", "0", "-c:a", "aac",
                    "-f", "mpegts", str(full)], check=True)
    r = subprocess.run([FP, "-v", "error", "-select_streams", "v",
                        "-show_entries", "packet=pts_time,pos", "-of",
                        "csv=p=0", str(full)], capture_output=True,
                       text=True, check=True)
    rows = [line.split(",")[:2] for line in r.stdout.split()]
    start = float(rows[0][0])
    at = next(int(pos) for t, pos in rows if float(t) >= start + 1.0)
    cut = tmp / "in.ts"
    cut.write_bytes(full.read_bytes()[at:])
    return cut


@pytest.mark.parametrize("proxy", [True, False], ids=["proxy", "plain"])
def test_a_ts_cut_mid_gop_is_normalized(tmp_path, proxy):
    """ffprobe can't size the stream, so a picture is decoded first —
    and ffmpeg 9 exits 69 there (more than 2/3 of the packets before it
    failed to decode) with the picture written: a picture all the same,
    never "no video ffmpeg can decode". The whole file decodes (the
    normalize's error rate stays under 2/3), as ffmpeg's own choice
    did."""
    src = _ts_cut_mid_gop(tmp_path)
    r = subprocess.run([FP, "-v", "quiet", "-select_streams", "v",
                        "-show_entries", "stream=width", "-of", "csv=p=0",
                        str(src)], capture_output=True, text=True)
    assert set(r.stdout.split()) == {"0"}       # not sized
    assert pipeline._pick_streams(str(src)).video == "0:0"
    mezz, prox = _normalize(src, tmp_path, proxy)
    for out in filter(None, (mezz, prox)):
        assert _streams(out) == [("video", "h264"), ("audio", "aac")]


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
def test_an_image_grid_numbered_first_never_replaces_the_video(tmp_path,
                                                               proxy):
    """The grid's tiles come first in the ffmpeg the normalize runs, an
    older ffprobe doesn't list them: its "0:0" (the video) is a tile to
    ffmpeg, its "0:1" (the AAC) another — mapped as they were, the mezz
    held two one-frame tiles and no sound, without an error. The picks
    are checked against ffmpeg's own listing (_ffmpeg_index)."""
    _needs("libx265")
    base = _make(tmp_path / "base.mp4", *H264, "-c:a", "aac",
                 "-movflags", "+faststart")
    src = _grid_first(base, tmp_path / "in.mp4", tmp_path)
    mezz, prox = _normalize(src, tmp_path, proxy)
    for out in filter(None, (mezz, prox)):
        assert _streams(out) == [("video", "h264"), ("audio", "aac")]
    r = subprocess.run([FP, "-v", "error", "-count_frames", "-select_streams",
                        "v:0", "-show_entries",
                        "stream=width,height,nb_read_frames", "-of",
                        "csv=p=0", str(mezz)], capture_output=True,
                       text=True, check=True)
    assert r.stdout.strip() == SIZE.replace("x", ",") + ",30"
    assert _packets(mezz) == _packets(base)        # the AAC, bit for bit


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


# ── a track the header declares that holds no sample ────────────────
# An MP4's sample description names the codec, the size, the channels,
# whether or not the track holds a sample; ffmpeg's own choice ranks
# the streams that had packets first, and so does the normalize's.


@pytest.mark.parametrize("proxy", [True, False], ids=["proxy", "plain"])
def test_an_empty_video_track_never_replaces_the_video(tmp_path, proxy):
    """A bigger video track (the default one) without a sample next to
    the one with the frames: ffmpeg's own choice took the frames; mapped
    instead, the empty one failed the normalize ("Nothing was written
    into output file") — retried as ours until its attempts ran out."""
    base = tmp_path / "base.mp4"
    subprocess.run([FF, "-v", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=1",
                    "-f", "lavfi", "-i", f"testsrc2=s={SIZE}:r=30:d=1",
                    "-f", "lavfi", "-i", "sine=f=440:r=48000:d=1",
                    "-map", "0:v", "-map", "1:v", "-map", "2:a", *H264,
                    "-c:a", "aac", str(base)], check=True)
    src = _empty_track(base, tmp_path / "in.mp4", 1)
    assert pipeline._pick_streams(str(src)).video == "0:1"
    mezz, prox = _normalize(src, tmp_path, proxy)
    for out in filter(None, (mezz, prox)):
        assert _streams(out) == [("video", "h264"), ("audio", "aac")]
    r = subprocess.run([FP, "-v", "error", "-select_streams", "v:0",
                        "-show_entries", "stream=width,height", "-of",
                        "csv=p=0", str(mezz)], capture_output=True,
                       text=True, check=True)
    assert r.stdout.strip() == SIZE.replace("x", ",")


def test_an_only_video_track_without_samples_is_unusable(tmp_path):
    """No video track holds a sample: no picture — failed once, the
    file's (unreadable_video), never a normalize failure retried as
    ours."""
    base = _make(tmp_path / "base.mp4", *H264, "-c:a", "aac")
    src = _empty_track(base, tmp_path / "in.mp4", 1)
    with pytest.raises(pipeline.UnusableMediaError) as e:
        _normalize(src, tmp_path, False)
    assert type(e.value) is pipeline.UnusableMediaError
    assert e.value.code == "unreadable_video"
    assert not (tmp_path / "ws" / "normalized.mp4").exists()


@pytest.mark.parametrize("channels", [2, 6], ids=["stereo", "5.1"])
@pytest.mark.parametrize("proxy", [True, False], ids=["proxy", "plain"])
def test_an_empty_audio_track_never_replaces_the_sound(tmp_path, proxy,
                                                       channels):
    """An audio track without a sample ahead of the one with the sound
    (the default one, as many channels or more): mapped, it gave a mezz
    without sound — "This video has no audio track" for a video that
    has one. The sound comes through, bit for bit, and the pre-check
    measures it."""
    base = tmp_path / "base.mp4"
    subprocess.run([FF, "-v", "error", "-y",
                    "-f", "lavfi", "-i", f"testsrc2=s={SIZE}:r=30:d=1",
                    "-f", "lavfi", "-i", "sine=f=300:r=48000:d=1",
                    "-f", "lavfi", "-i", "sine=f=880:r=48000:d=1",
                    "-map", "0:v", "-map", "1:a", "-map", "2:a", *H264,
                    "-c:a", "aac", "-ac:a:0", str(channels), "-ac:a:1", "2",
                    str(base)], check=True)
    src = _empty_track(base, tmp_path / "in.mp4", 2)
    picked = pipeline._pick_streams(str(src))
    assert (picked.audio, picked.audio_channels) == (2, 2)
    mezz, prox = _normalize(src, tmp_path, proxy)
    for out in filter(None, (mezz, prox)):
        assert _streams(out) == [("video", "h264"), ("audio", "aac")]
        assert _packets(out) == _packets(src, "0:2")
    level = pipeline._precheck_audio(str(src), audio=picked.audio)
    assert level["mean_db"] is not None
    assert "audio_silent" not in level["warnings"]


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


def test_a_failed_codec_listing_is_asked_again(tmp_path, monkeypatch):
    """`ffmpeg -codecs` failing once (no process to spare: EAGAIN) says
    nothing about this ffmpeg, so it isn't kept for the process' life:
    kept, every later upload in a codec it can't decode (EVC) mapped
    that stream and failed the normalize — retried as ours until its
    attempts ran out — instead of failing once as NoDecoderError."""
    if "evc" not in pipeline._without_decoder(FF):
        pytest.skip("this ffmpeg decodes EVC")
    base = _make(tmp_path / "base.mp4", *H264, "-c:a", "aac")
    src = _retag(base, tmp_path / "in.mp4", b"avc1", b"evc1")
    ff = tmp_path / "ffmpeg"            # a path never asked before
    ff.symlink_to(FF)
    monkeypatch.setattr(pipeline, "get_ffmpeg_path", lambda: str(ff))
    run, failed = subprocess.run, []

    def eagain_once(cmd, *args, **kwargs):
        if "-codecs" in cmd and not failed:
            failed.append(cmd[0])
            raise BlockingIOError(errno.EAGAIN,
                                  "Resource temporarily unavailable")
        return run(cmd, *args, **kwargs)
    monkeypatch.setattr(pipeline.subprocess, "run", eagain_once)
    assert pipeline._without_decoder(str(ff)) == frozenset()
    assert failed == [str(ff)]
    with pytest.raises(pipeline.NoDecoderError) as e:
        _normalize(src, tmp_path, True)
    assert e.value.code == "no_decoder"
    assert "evc" in pipeline._without_decoder(str(ff))


# ── the first-frame check: the file's answer, or ours ───────────────


def _stub_ffmpeg(tmp: Path, rc: int, stderr: str = "",
                 stdout: str = "") -> str:
    """An "ffmpeg" that answers every call with `stderr`, `stdout` and
    exit code `rc` (what ffmpeg 9 says in these cases)."""
    (tmp / "err.txt").write_text(stderr)
    (tmp / "out.txt").write_text(stdout)
    stub = tmp / "ffmpeg"
    stub.write_text(f"#!/bin/sh\ncat '{tmp / 'out.txt'}'\n"
                    f"cat '{tmp / 'err.txt'}' >&2\nexit {rc}\n")
    stub.chmod(0o755)
    return str(stub)


EAGAIN = ("[vist#0:0/apv @ 0x55b9] [dec:apv @ 0x55ba] Error while opening "
          "decoder: Resource temporarily unavailable\nError opening output "
          "file -.\nError opening output files: Resource temporarily "
          "unavailable\n")
# ffmpeg 9 on a stream that starts mid-GOP: every packet before the
# first IDR fails to decode, then it exits 69 (more than 2/3 failed).
ERROR_RATE = ("[vist#0:0/h264 @ 0x1] [dec:h264 @ 0x2] Decoding error: "
              "Invalid data found when processing input\n" * 4
              + "[vist#0:0/h264 @ 0x1] [dec:h264 @ 0x2] Decode error rate "
                "0.8 exceeds maximum 0.666667\n")


@pytest.mark.parametrize("rc,stderr", [
    (245, EAGAIN),
    (1, "[vist#0:0/apv @ 0x1] Error allocating memory: Cannot allocate "
        "memory\n"),
    (251, "[in#0 @ 0x1] Error during demuxing: Input/output error\n"),
    (255, ""),                       # stopped by a signal it caught
    (-9, ""),                        # killed
    (1, "[vost#0:0 @ 0x1] Something nobody expected\n"),
], ids=["eagain", "enomem", "eio", "signal", "killed", "unnamed"])
def test_a_first_frame_check_that_failed_on_our_side_raises(
        tmp_path, monkeypatch, rc, stderr):
    """Out of memory or threads, I/O, a signal, a cause ffmpeg didn't
    name: no answer about the file — RuntimeError (ours: _streams_for
    maps ffmpeg's first streams then, a failing normalize is retried),
    never "this stream gives no picture"."""
    if rc < 0:
        stub = tmp_path / "ffmpeg"
        stub.write_text(f"#!/bin/sh\nkill -{-rc} $$\n")
        stub.chmod(0o755)
        stub = str(stub)
    else:
        stub = _stub_ffmpeg(tmp_path, rc, stderr)
    monkeypatch.setattr(pipeline, "get_ffmpeg_path", lambda: stub)
    with pytest.raises(RuntimeError) as e:
        pipeline._first_frame(str(tmp_path / "in.mp4"), "0:0")
    assert not isinstance(e.value, pipeline.UnusableMediaError)
    assert str(e.value).startswith("ffmpeg first-frame check")


@pytest.mark.parametrize("rc,stderr,stdout,want", [
    (234, "[vist#0:0/none @ 0x1] Decoding requested, but no decoder found "
          "for: none\nError opening output file -.\n", "", (False, "none")),
    (1, "Decoder (codec evc) not found for input stream #0:0\n", "",
     (False, "evc")),
    (234, "Stream map '' matches no streams.\nTo ignore this, add a "
          "trailing '?' to the map.\n", "", (False, None)),
    (183, "[out#0/framecrc @ 0x1] Nothing was written into output file, "
          "because at least one of its streams received no packets.\n", "",
     (False, None)),
    (187, "[in#0/mpegts @ 0x1] could not find codec parameters\nError "
          "opening input files: End of file\n", "", (False, None)),
    (183, "[in#0 @ 0x1] Error opening input: Invalid data found when "
          "processing input\n", "", (False, None)),
    (0, "", "#tb 0: 1/30\n", (False, None)),
    (0, "", "#tb 0: 1/30\n0, 0, 0, 1, 28800, 0x12345678\n", (True, None)),
    # a picture after the packets that failed: decoded, whatever the
    # exit code; no picture at all: the file's
    (69, ERROR_RATE, "#tb 0: 1/30\n0, 4, 4, 1, 28800, 0x12345678\n",
     (True, None)),
    (69, ERROR_RATE, "#tb 0: 1/30\n", (False, None)),
], ids=["unknown_codec", "no_decoder", "nothing_to_map", "no_packets",
        "cut_ts", "invalid_data", "no_frame", "decoded",
        "decoded_after_errors", "only_errors"])
def test_a_first_frame_check_answers_for_the_file(tmp_path, monkeypatch, rc,
                                                  stderr, stdout, want):
    stub = _stub_ffmpeg(tmp_path, rc, stderr, stdout)
    monkeypatch.setattr(pipeline, "get_ffmpeg_path", lambda: stub)
    assert pipeline._first_frame(str(tmp_path / "in.mp4"), "0:0") == want


def test_a_resource_failure_never_makes_the_file_unusable(tmp_path,
                                                          monkeypatch):
    """A video whose codec the system ffprobe can't name (APV, here a
    stand-in) is checked by decoding a frame; when that check runs out
    of memory the file isn't failed as unreadable_video (once, as the
    user's): ffmpeg's first streams are mapped and the normalize says
    what's wrong, retried as ours."""
    base = _make(tmp_path / "base.mp4", *H264, "-c:a", "aac")
    src = _retag(base, tmp_path / "in.mp4", b"avc1", b"zzzz")
    stub = _stub_ffmpeg(tmp_path, 245, EAGAIN)
    monkeypatch.setattr(pipeline, "get_ffmpeg_path", lambda: stub)
    streams = pipeline._streams_for(str(src))
    assert streams.probed is False and streams.video == "0:V:0"


# ── ffmpeg's own numbering (_ffmpeg_index) ───────────────────────────


def _listed(kind, codec, sid=None, size=None, rate=None):
    return pipeline._Listed(kind, codec, sid, size, rate)


def _probed(index, kind, codec, sid=None, w=None, h=None, rate=None):
    st = {"index": index, "codec_type": kind, "codec_name": codec}
    if sid is not None:
        st["id"] = hex(sid)
    if w:
        st.update(width=w, height=h)
    if rate:
        st["sample_rate"] = str(rate)
    return st


def test_ffmpeg_index_follows_ffmpegs_numbering():
    video = _probed(0, "video", "h264", 1, 640, 360)
    audio = _probed(1, "audio", "aac", 2, rate=48000)
    same = {0: _listed("video", "h264", 1, (640, 360)),
            1: _listed("audio", "aac", 2, rate=48000)}
    assert pipeline._ffmpeg_index(video, same) == 0
    assert pipeline._ffmpeg_index(audio, same) == 1
    # ffmpeg can't be asked: ffprobe's numbering
    assert pipeline._ffmpeg_index(video, None) == 0
    # a grid's tiles first (not listed: they belong to the grid)
    tiles_first = {2: _listed("video", "h264", 1, (640, 360)),
                   3: _listed("audio", "aac", 2, rate=48000)}
    assert pipeline._ffmpeg_index(video, tiles_first) == 2
    assert pipeline._ffmpeg_index(audio, tiles_first) == 3
    # an image item listed first, with the track's id: told apart by
    # codec and size
    item_first = {0: _listed("video", "hevc", 1, (512, 512)),
                  1: _listed("video", "h264", 1, (640, 360)),
                  2: _listed("audio", "aac", 2, rate=48000)}
    assert pipeline._ffmpeg_index(video, item_first) == 1
    item_same_codec = {0: _listed("video", "h264", 1, (512, 512)),
                       1: _listed("video", "h264", 1, (640, 360))}
    assert pipeline._ffmpeg_index(video, item_same_codec) == 1
    # a codec renamed between the two (ffprobe 6.1's v410 is ffmpeg 9's
    # rawvideo): the same stream by kind and id
    v410 = _probed(0, "video", "v410", 1, 320, 240)
    assert pipeline._ffmpeg_index(
        v410, {0: _listed("video", "rawvideo", 1, (320, 240))}) == 0
    # no such stream, or two of them: none
    assert pipeline._ffmpeg_index(
        video, {0: _listed("audio", "aac", 2)}) is None
    assert pipeline._ffmpeg_index(
        _probed(1, "audio", "aac"),
        {2: _listed("audio", "aac"), 3: _listed("audio", "aac")}) is None
    # a codec neither names (ffprobe: unknown) by kind and id
    apv = _probed(0, "video", "unknown", 1, 1280, 720)
    assert pipeline._ffmpeg_index(
        apv, {0: _listed("video", "apv", 1, (1280, 720))}) == 0


LISTING = """\
Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'in.mp4':
  Metadata:
    title           : Stream #0:9: Audio: aac, 8000 Hz
  Duration: 00:00:03.00, start: 0.000000, bitrate: 2046 kb/s
  Stream group #0:0[0x1]: Tile Grid: hevc (Main) (hvc1 / 0x31637668), \
yuv420p(tv), 1024x512 [SAR 1:1 DAR 2:1] (default)
  Stream group #0:1[0x4]: Track Reference:
    Stream #0:2[0x1](und): Video: h264 (High) (avc1 / 0x31637661), \
yuv420p(progressive), 640x360 [SAR 1:1 DAR 16:9], 30 fps (default)
    Stream #0:4[0x4](eng): Data: none (tmcd / 0x64636D74), 0 kb/s
  Stream #0:3[0x2](und): Audio: aac (LC) (mp4a / 0x6134706D), 48000 Hz, \
mono, fltp, 69 kb/s (default)
  Stream #0:5: Attachment: ttf
At least one output file must be specified
"""


def test_ffmpeg_numbering_reads_ffmpegs_listing(tmp_path, monkeypatch):
    """Indexes, ids, kinds, codecs, sizes, rates — nested in a group or
    not; a metadata value never counts as a stream (it isn't at a
    line's start)."""
    stub = _stub_ffmpeg(tmp_path, 1, LISTING)
    monkeypatch.setattr(pipeline, "get_ffmpeg_path", lambda: stub)
    got = pipeline._ffmpeg_numbering(str(tmp_path / "in.mp4"))
    assert got == {
        2: _listed("video", "h264", 1, (640, 360)),
        4: _listed("data", "none", 4),
        3: _listed("audio", "aac", 2, rate=48000),
        5: _listed("attachment", "ttf"),
    }
    # nothing listed (ffmpeg can't open it, or ran out of memory): None
    stub = _stub_ffmpeg(tmp_path, 245, EAGAIN)
    assert pipeline._ffmpeg_numbering(str(tmp_path / "in.mp4")) is None
    # an index twice: the listing can't be trusted
    twice = "  Stream #0:0: Video: h264, 640x360\n" * 2
    stub = _stub_ffmpeg(tmp_path, 1, twice)
    assert pipeline._ffmpeg_numbering(str(tmp_path / "in.mp4")) is None


@pytest.mark.parametrize("said,shape", [
    ("640x360 [SAR 1:1 DAR 16:9], 30 fps", 1.0),
    ("640x360, 30 fps", 1.0),
    ("1440x1080 [SAR 4:3 DAR 16:9], 25 fps", 4 / 3),
    ("720x576, SAR 64:45 DAR 16:9, 25 fps", 64 / 45),       # a WebM
    # the container's word after the codec's: ffmpeg goes by it
    ("1920x1080 [SAR 1:1 DAR 16:9], 21 kb/s, SAR 4:3 DAR 64:27, 30 fps", 4 / 3),
])
def test_the_listing_says_how_wide_a_pixel_is(tmp_path, monkeypatch, said, shape):
    stub = _stub_ffmpeg(tmp_path, 1, "  Stream #0:0[0x1](und): Video: h264 "
                        f"(High) (avc1 / 0x31637661), yuv420p, {said}\n")
    monkeypatch.setattr(pipeline, "get_ffmpeg_path", lambda: stub)
    got = pipeline._ffmpeg_numbering(str(tmp_path / "in.mp4"))
    assert got[0].shape == pytest.approx(shape)


def test_a_title_that_is_no_utf8_changes_nothing(tmp_path):
    """ffmpeg's dump holds the upload's tags as they are — an AVI's
    Latin-1 title: the stream choice and the audio pre-check read it
    without failing (they read it as text)."""
    base = _make(tmp_path / "base.avi", "-c:v", "mjpeg", "-c:a",
                 "pcm_s16le", "-metadata", "title=XXXXTITLEXX")
    data = bytearray(base.read_bytes())
    at = data.find(b"XXXXTITLEXX")
    data[at:at + 11] = "M\xfcller Caf\xe9".encode("latin-1")
    src = tmp_path / "in.avi"
    src.write_bytes(bytes(data))
    streams = pipeline._streams_for(str(src))
    assert streams.probed and (streams.video, streams.audio) == ("0:0", 1)
    assert pipeline._precheck_audio(str(src), audio=1)["mean_db"] is not None
