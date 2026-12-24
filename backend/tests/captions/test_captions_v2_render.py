"""UT4: the v2 render for real — Node caption layer (backend/captions)
+ one ffmpeg pass (captions_v2.render_primary) on generated clips.

- Sync: the audit clip (testdata/captions/audit_clip.json: 35 s, a filler
  cut inside "Mistake number two, [uh,] is dead air.") rendered from the
  v1 editor's payload units mapped onto the doc words: every spoken
  word is the active one at its midpoint (trace), no page spans a cut.
- Cuts land on the frame grid: the clip's moving marker says which
  source frame every output frame is.
- Pixels: the encoded output equals the layer composited over the source
  frame (luma SSIM on the caption band).
- A/V: audio and video end within one frame, on both the select path and
  the per-clip path (speed, fades, VFR source).
- Clicks: no transient at any cut (max |Δsample| within ±5 ms ≤ 3× the
  median of the surrounding 200 ms), and the check does catch one without
  the 15 ms fades.
- Loudness: CLEO_LOUDNORM=1 → −14 LUFS ± 1, true peak ≤ −1 dBTP (+0.5
  for AAC).
- CJK: a ja job draws with its per-job subset (UT3).

Skipped without node and the built layer (cd backend/captions && npm ci
&& node build.mjs; the session fixture builds the bundle when the
node_modules are there).
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

import caption_media as cm
import sync_sim as sim
from backend import captions_v2 as C
from backend import doc as edit_doc

W, H, FPS = 540, 960, 25


@pytest.fixture(scope="module", autouse=True)
def layer():
    if not C.node_binary():
        pytest.skip("node is not installed")
    d = C.layer_dir()
    if not (d / "node_modules" / "@napi-rs" / "canvas").is_dir():
        pytest.skip("caption layer deps missing: cd backend/captions && npm ci")
    r = subprocess.run([C.node_binary(), "build.mjs"], cwd=d, capture_output=True,
                       text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    assert C.layer_available()


def _ffprobe(path: Path, stream: str, entries: str) -> dict:
    from src.ffmpeg_utils import get_ffprobe_path
    r = subprocess.run([get_ffprobe_path(), "-v", "error", "-select_streams", stream,
                        "-show_entries", entries, "-of", "json", str(path)],
                       capture_output=True, text=True, timeout=60)
    return (json.loads(r.stdout).get("streams") or [{}])[0]


def _durations(path: Path) -> tuple[float, float]:
    v = _ffprobe(path, "v:0", "stream=duration")
    a = _ffprobe(path, "a:0", "stream=duration")
    return float(v["duration"]), float(a["duration"])


def _pcm(path: Path, sr: int = 48000) -> np.ndarray:
    r = subprocess.run([cm.ffmpeg(), "-v", "error", "-i", str(path), "-map", "0:a:0",
                        "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
                       capture_output=True, timeout=120)
    return np.frombuffer(r.stdout, np.float32).astype(np.float64)


def _spec(words, preset="power", lang="en", **extra):
    return {"v": 1, "engine": "v2", "style": {"presetId": preset, "overrides": {}},
            "language": lang, "words": words, "fonts": [], **extra}


def _marker_x(img, w: int, h: int) -> int | None:
    """Left edge of caption_media's moving square: (8 + 4 × source frame)
    mod (w − side)."""
    a = np.asarray(img, dtype=np.int32)
    side = max(8, w // 30)
    y = int(h * .385) + side // 2
    row = a[y]
    hit = np.nonzero((row[:, 0] > 200) & (row[:, 1] > 190) & (row[:, 2] < 120))[0]
    return int(hit[0]) if len(hit) else None


# ── the audit clip: sync, cut grid, pixels ───────────────────────────


@pytest.fixture(scope="module")
def audit(tmp_path_factory):
    V = sim.load_vectors()
    work = tmp_path_factory.mktemp("v2_audit")
    src = cm.make_source(work / "src.mp4", w=W, h=H, fps=FPS, seconds=35.0)
    raw = [w for s in V["whisper_segments"] for w in s["words"]]
    doc_words = edit_doc.words_from_transcript(raw)
    spec = _spec(C.source_words(V["units_payload"], doc_words), preset="clipper")
    segs = [tuple(s) for s in V["segments"]]
    out = work / "out.mp4"
    trace = work / "trace.json"
    res = C.render_primary(str(src), str(out), segs, None, spec, work / "w",
                           trace=str(trace))
    return {"V": V, "src": src, "out": out, "res": res, "spec": spec,
            "trace": json.loads(trace.read_text()), "segs": segs,
            "doc_words": doc_words, "work": work}


def test_audit_clip_select_path_and_frame_count(audit):
    res = audit["res"]
    assert res["path"] == "select" and res["clips"] == 6
    clips = C.clip_plan(audit["segs"], None, FPS)
    assert cm.probe_frames(audit["out"]) == res["frames"] == C.output_frames(clips, FPS)
    v, a = _durations(audit["out"])
    assert abs(v - res["frames"] / FPS) < 1 / FPS
    assert abs(v - a) <= 1 / FPS, (v, a)


def test_every_output_frame_comes_from_its_grid_frame(audit):
    clips = C.clip_plan(audit["segs"], None, FPS)
    n0 = 0
    for c in clips:
        first = round(c["start"] * FPS)
        count = round((c["end"] - c["start"]) * FPS)
        for k in (0, count - 1):   # first and last frame of every clip
            got = _marker_x(cm.frame_at(audit["out"], n0 + k), W, H)
            want = (8 + 4 * (first + k)) % (W - max(8, W // 30))
            assert got is not None and abs(got - want) <= 1, (c, k, got, want)
        n0 += count


def test_every_spoken_word_is_active_at_its_midpoint(audit):
    V, trace = audit["V"], audit["trace"]
    clips = C.clip_plan(audit["segs"], None, FPS)
    mapped = C.output_words(audit["spec"], clips, FPS)
    by_id = {w["id"]: w for w in mapped["words"]}
    rows = trace["frames"]

    def active_at(n):
        return next((r for r in rows if r["from"] <= n <= r["to"]), None)
    truth = [w for w in V["words"] if not w["filler"]]
    checked = right = 0
    for w in truth:
        mid = (w["start"] + w["end"]) / 2
        kept = next((c for c in clips if c["start"] <= mid < c["end"]), None)
        if kept is None:
            continue   # cut away
        out_t = sum(c["end"] - c["start"] for c in clips[:clips.index(kept)]) + mid - kept["start"]
        row = active_at(int(out_t * FPS))
        checked += 1
        word = by_id.get(row["id"]) if row and row["id"] else None
        if word and abs(word["srcStart"] - w["start"]) < 0.01 and word["text"] == w["text"]:
            right += 1
    assert checked >= 75
    assert right / checked >= 0.95, (right, checked)
    print(f"[v2 sync] {right}/{checked} words active at their midpoint")
    assert right == checked   # the audit clip: every word


def test_no_page_spans_a_cut(audit):
    breaks = C.output_words(audit["spec"], C.clip_plan(audit["segs"], None, FPS), FPS)["breaks"]
    pages = audit["trace"]["plan"]["layout"]
    assert len(pages) > 10
    for p in pages:
        assert not any(p["start"] + 1e-3 < b < p["end"] - 1e-3 for b in breaks), p
    # and every word is drawn on exactly one page
    ids = [w["id"] for p in pages for line in p["lines"] for w in line]
    assert len(ids) == len(set(ids))


def _layer_band(spec, src_info, frames_upto: int, mapped, band) -> np.ndarray:
    layer_in = C._layer_input(spec, mapped, src_info, frames_upto + 1, [], band=band)
    r = subprocess.run(C._node_cmd("render"), input=json.dumps(layer_in).encode(),
                       capture_output=True, timeout=120)
    assert r.returncode == 0, r.stderr[-400:]
    size = src_info["W"] * band["height"] * 4
    buf = np.frombuffer(r.stdout[-size:], np.uint8).reshape(band["height"], src_info["W"], 4)
    return buf.astype(np.float64)


def test_output_pixels_are_the_layer_over_the_source(audit):
    """What the viewer gets = the editor's layer composited over the
    source frame (luma SSIM on the caption band, after yuv420p + x264)."""
    src_info = C.probe(str(audit["src"]))
    clips = C.clip_plan(audit["segs"], None, FPS)
    mapped = C.output_words(audit["spec"], clips, FPS)
    band = audit["res"]["band"]
    def luma(x):
        return 0.2126 * x[..., 0] + 0.7152 * x[..., 1] + 0.0722 * x[..., 2]
    scores = []
    for w in mapped["words"][5:60:11]:
        n = int((w["start"] + w["end"]) / 2 * FPS)
        # the source frame of output frame n (select path: clip by clip)
        acc, src_n = 0, None
        for c in clips:
            cnt = round((c["end"] - c["start"]) * FPS)
            if n < acc + cnt:
                src_n = round(c["start"] * FPS) + (n - acc)
                break
            acc += cnt
        src = np.asarray(cm.frame_at(audit["src"], src_n), np.float64)
        out = np.asarray(cm.frame_at(audit["out"], n), np.float64)
        lay = _layer_band(audit["spec"], src_info, n, mapped, band)
        top, h = band["top"], band["height"]
        a = lay[..., 3:4] / 255.0
        want = src.copy()
        want[top:top + h] = lay[..., :3] + src[top:top + h] * (1 - a)
        s = cm.ssim(luma(want[top:top + h]), luma(out[top:top + h]))
        scores.append(s)
        # outside the band the frame is the source's
        assert cm.ssim(luma(src[:top]), luma(out[:top])) > 0.97
    print(f"[v2 pixels] band SSIM {[round(s, 4) for s in scores]}")
    assert min(scores) >= 0.98, scores


def test_caption_colours_are_the_layers(tmp_path):
    """The captions' colours too, not only their shapes: the output's
    caption pixels against the layer composited over the source in RGB,
    as the editor draws it. ffmpeg 9 read the layer's alpha (rawvideo,
    mode unknown) as straight: opaque caption pixels came out about 10
    RGB levels dark (white about 236 for 255), half-transparent edges
    darker still; ffmpeg 7 composited them right."""
    src = tmp_path / "grey709.mp4"
    subprocess.run([cm.ffmpeg(), "-y", "-v", "error",
                    "-f", "lavfi", "-i", f"color=c=0x707070:s={W}x{H}:r={FPS}:d=3",
                    "-f", "lavfi", "-i", "sine=frequency=330:duration=3",
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "1",
                    "-pix_fmt", "yuv420p",
                    "-bsf:v", ("h264_metadata=video_full_range_flag=0:colour_primaries=1"
                               ":transfer_characteristics=1:matrix_coefficients=1"),
                    "-c:a", "aac", "-shortest", str(src)], check=True, timeout=120)
    spec = _spec(WORDS, preset="clipper")
    out = tmp_path / "out.mp4"
    res = C.render_primary(str(src), str(out), [(0.0, 3.0)], None, spec, tmp_path / "w")
    src_info = C.probe(str(src))
    mapped = C.output_words(spec, C.clip_plan([(0.0, 3.0)], None, FPS), FPS)
    band = res["band"]
    top, h = band["top"], band["height"]
    opaque, edges = [], []
    for w in mapped["words"][:6]:
        n = int((w["start"] + w["end"]) / 2 * FPS)
        lay = _layer_band(spec, src_info, n, mapped, band)
        a = lay[..., 3] / 255.0
        s = np.asarray(cm.frame_at(src, n), np.float64)[top:top + h]
        o = np.asarray(cm.frame_at(out, n), np.float64)[top:top + h]
        d = o - (lay[..., :3] + s * (1 - a[..., None]))   # premultiplied
        opaque.append(d[a >= 0.95])
        edges.append(d[(a > 0.25) & (a < 0.75)])
    op, ed = np.concatenate(opaque), np.concatenate(edges)
    print(f"[v2 caption colours] opaque {len(op)} px mean dRGB {op.mean(0).round(2)}, "
          f"edges {len(ed)} px mean dRGB {ed.mean(0).round(2)}")
    assert len(op) > 1000 and len(ed) > 200
    assert np.abs(op.mean(0)).max() <= 3, op.mean(0)
    assert np.abs(ed.mean(0)).max() <= 6, ed.mean(0)


# ── per-clip path, VFR, A/V ──────────────────────────────────────────


@pytest.fixture(scope="module")
def tone_src(tmp_path_factory):
    """12 s, 30 fps, a loud pure tone: a cut without a fade clicks."""
    work = tmp_path_factory.mktemp("v2_tone")
    src = work / "tone.mp4"
    subprocess.run([cm.ffmpeg(), "-y", "-v", "error",
                    "-f", "lavfi", "-i", "testsrc2=s=540x960:r=30:d=12",
                    "-f", "lavfi", "-i", "aevalsrc=0.5*sin(2*PI*220*t):s=48000:d=12",
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-g", "30",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest",
                    str(src)], check=True, timeout=120)
    return src


WORDS = [{"id": f"t{i}", "text": t, "start": 0.3 + 0.4 * i, "end": 0.6 + 0.4 * i}
         for i, t in enumerate(("one two three four five six seven eight nine ten "
                                "eleven twelve thirteen fourteen fifteen sixteen "
                                "seventeen eighteen nineteen twenty twentyone "
                                "twentytwo twentythree twentyfour twentyfive").split())]
TONE_SEGS = [(0.0, 2.013), (2.5, 4.0), (4.0, 6.27), (7.1, 9.0), (10.0, 11.5)]


def test_per_clip_path_speed_and_fades_keep_av_in_sync(tone_src, tmp_path):
    fx = [{"speed": 1.0}, {"speed": 1.5, "fadeIn": 0.3}, {"speed": 1.5},
          {"volume": 0.5, "fadeOut": 0.4}, {"speed": 0.75}]
    out = tmp_path / "fx.mp4"
    res = C.render_primary(str(tone_src), str(out), TONE_SEGS, fx, _spec(WORDS), tmp_path / "w")
    assert res["path"] == "segments"
    clips = C.clip_plan(TONE_SEGS, fx, 30)
    want = sum((c["end"] - c["start"]) / c["speed"] for c in clips)
    v, a = _durations(out)
    assert abs(v - want) <= 1.5 / 30, (v, want)
    assert abs(v - a) <= 1 / 30, (v, a)
    assert abs(cm.probe_frames(out) - C.output_frames(clips, 30)) <= len(clips)


def test_200_sped_up_clips_with_odd_frame_counts_dont_drift(tmp_path):
    """2x on 7-frame clips is 3.5 output frames each: video rounds to 4,
    and audio and captions must take the same 4 frames — else 200 such
    clips drift 100 frames (3.3 s) apart."""
    src = tmp_path / "small.mp4"
    subprocess.run([cm.ffmpeg(), "-y", "-v", "error",
                    "-f", "lavfi", "-i", "testsrc2=s=160x288:r=30:d=62",
                    "-f", "lavfi", "-i", "aevalsrc=0.3*sin(2*PI*220*t):s=48000:d=62",
                    "-c:v", "libx264", "-preset", "ultrafast", "-g", "30",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src)],
                   check=True, timeout=120)
    segs = [(i * 0.3, i * 0.3 + 7 / 30) for i in range(200)]   # 7 frames, gaps between
    fx = [{"speed": 2.0}] * 200
    words = [{"id": f"w{i}", "text": f"w{i}", "start": i * 0.3 + 0.01, "end": i * 0.3 + 0.2}
             for i in range(200)]
    out = tmp_path / "fast.mp4"
    res = C.render_primary(str(src), str(out), segs, fx, _spec(words), tmp_path / "w")
    clips = C.clip_plan(segs, fx, 30)
    assert res["path"] == "segments" and res["frames"] == 200 * 4
    assert cm.probe_frames(out) == 800
    v, a = _durations(out)
    assert abs(v - 800 / 30) <= 1 / 30, v
    assert abs(v - a) <= 1 / 30, (v, a)
    # captions on the same frame grid: clip k starts at frame 4k
    mapped = C.output_words(_spec(words), clips, 30)
    assert mapped["duration"] == pytest.approx(800 / 30)
    # (inside a clip time runs at its effective speed: 7 source frames in 4)
    assert mapped["words"][199]["start"] == pytest.approx(199 * 4 / 30 + 0.01 / 1.75, abs=1e-6)


def test_vfr_source_takes_the_per_clip_path_and_comes_out_cfr(tone_src, tmp_path, monkeypatch):
    real = C.probe
    monkeypatch.setattr(C, "probe", lambda p: {**real(p), "cfr": False})
    out = tmp_path / "vfr.mp4"
    res = C.render_primary(str(tone_src), str(out), TONE_SEGS[:3], None, _spec(WORDS), tmp_path / "w")
    assert res["path"] == "segments"
    s = _ffprobe(out, "v:0", "stream=r_frame_rate,avg_frame_rate")
    assert s["r_frame_rate"] == "30/1"
    num, den = (int(x) for x in s["avg_frame_rate"].split("/"))
    assert abs(num / den - 30) < 0.05
    v, a = _durations(out)
    assert abs(v - a) <= 1 / 30


def _click_ratios(pcm: np.ndarray, cuts_s: list[float], sr: int = 48000) -> list[float]:
    d = np.abs(np.diff(pcm))
    out = []
    for t in cuts_s:
        i = int(t * sr)
        near = d[max(0, i - int(0.005 * sr)):i + int(0.005 * sr)]
        around = np.concatenate([d[max(0, i - int(0.1 * sr)):max(0, i - int(0.01 * sr))],
                                 d[i + int(0.01 * sr):i + int(0.1 * sr)]])
        out.append(float(near.max() / max(1e-9, np.median(around))))
    return out


def test_no_clicks_at_cuts(tone_src, tmp_path, monkeypatch):
    clips = C.clip_plan(TONE_SEGS, None, 30)
    cuts, t = [], 0.0
    for c in clips[:-1]:
        t += c["end"] - c["start"]
        if c["cut_after"]:
            cuts.append(t)
    assert len(cuts) == 3   # 4.0 continues the source: a split, not a cut
    out = tmp_path / "fade.mp4"
    C.render_primary(str(tone_src), str(out), TONE_SEGS, None, _spec(WORDS), tmp_path / "w")
    ratios = _click_ratios(_pcm(out), cuts)
    assert max(ratios) <= 3.0, ratios
    # the check is sharp: without the fades the same cuts click
    monkeypatch.setattr(C, "CUT_FADE_S", 0.0)
    raw = tmp_path / "raw.mp4"
    inputs, graph, _ = C.build_graph(clips, C.probe(str(tone_src)), layer=None)
    graph = re.sub(r",afade=t=(in|out)(:st=[0-9.]+)?:d=0(?=[,\[])", "", graph)
    subprocess.run([cm.ffmpeg(), "-y", "-v", "error", "-i", str(tone_src),
                    "-filter_complex", graph, "-map", "[vout]", "-map", "[aout]",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-b:a", "256k",
                    str(raw)], check=True, timeout=120)
    assert max(_click_ratios(_pcm(raw), cuts)) > 3.0


def test_loudnorm_to_minus_14(tone_src, tmp_path, monkeypatch):
    from backend import audio_analysis
    loud = audio_analysis.measure_loudness(str(tone_src))
    assert loud and loud["I"] > -10   # the tone is loud: −14 means turning it down
    # The switch lives on the API (build_spec puts the measurement in the
    # spec); the render worker on Modal doesn't have CLEO_LOUDNORM and must
    # still apply it.
    monkeypatch.delenv("CLEO_LOUDNORM", raising=False)
    out = tmp_path / "loud.mp4"
    C.render_primary(str(tone_src), str(out), TONE_SEGS, None,
                     _spec(WORDS, loudness=loud), tmp_path / "w")
    r = subprocess.run([cm.ffmpeg(), "-nostats", "-i", str(out), "-map", "0:a:0",
                        "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True, timeout=120)
    summary = r.stderr[r.stderr.rindex("Summary:"):]
    i = float(re.search(r"I:\s+(-?[0-9.]+) LUFS", summary).group(1))
    tp = float(re.search(r"Peak:\s+(-?[0-9.]+) dBFS", summary).group(1))
    assert abs(i - (-14.0)) <= 1.0, i
    assert tp <= -0.5, tp


def test_none_style_cuts_without_a_layer(tone_src, tmp_path):
    out = tmp_path / "none.mp4"
    res = C.render_primary(str(tone_src), str(out), TONE_SEGS[:2], None,
                           _spec(WORDS, preset="none"), tmp_path / "w")
    assert res["band"] is None and out.is_file()


# ── catalogue v2, wave 2: the new looks in the export ───────────────


WAVE2 = ("headline", "sticker", "banner", "comic", "pills", "scribble", "card",
         "chat", "news", "cinema")
DE_WORDS = [{"id": f"d{i}", "text": t, "start": 0.3 + 0.4 * i, "end": 0.6 + 0.4 * i}
            for i, t in enumerate("Größe Straße Übung drei Tipps für mehr Reichweite".split())]


@pytest.mark.parametrize("preset", WAVE2)
def test_wave2_looks_plan_with_their_own_fonts(preset):
    """The layer knows each new look (an older layer would fall back to
    Power) and lays it out with real fonts, umlauts and ß included."""
    src = {"W": W, "H": H, "fps": FPS}
    spec = _spec(DE_WORDS, preset=preset, lang="de")
    plan = C.layer_plan(C._layer_input(spec, {"words": DE_WORDS, "breaks": []}, src, 100, []))
    assert plan["presetId"] == preset
    assert plan["fonts"]["ok"] and not plan["approximate"]
    assert plan["band"] and 0 < plan["band"]["top"] < H
    assert plan["pages"] >= 1


def test_news_bar_runs_the_frames_full_width():
    src = {"W": W, "H": H, "fps": FPS}
    spec = _spec(DE_WORDS, preset="news", lang="de")
    mapped = {"words": DE_WORDS, "breaks": []}
    band = C.layer_plan(C._layer_input(spec, mapped, src, 100, []))["band"]
    lay = _layer_band(spec, src, int(1.0 * FPS), mapped, band)
    a = lay[..., 3]
    rows = np.nonzero(a[:, W // 2] > 200)[0]
    assert len(rows) > 20
    mid = rows[len(rows) // 2]
    # opaque navy from the left edge to the right one, in the middle of the band
    assert a[mid, 0] > 200 and a[mid, W - 1] > 200
    navy = lay[mid, 2, :3] / (a[mid, 2] / 255.0)
    assert abs(navy[0] - 0x0B) < 12 and abs(navy[2] - 0x4A) < 12, navy


# ── catalogue v2, wave 3a: lower case and the spoken word in another face ──


WAVE3A = ("lightbold", "serifmix", "magazine", "script", "notes", "retro",
          "typewriter", "pixel", "terminal")
EN_WORDS = [{"id": f"e{i}", "text": t, "start": 0.3 + 0.4 * i, "end": 0.6 + 0.4 * i}
            for i, t in enumerate("Three quick tips for better videos today".split())]


@pytest.mark.parametrize("preset", WAVE3A)
def test_wave3a_looks_plan_with_their_own_fonts(preset):
    """The layer knows each new look and lays it out with real fonts (both
    faces for the spoken-word-face looks), umlauts and ß included."""
    src = {"W": W, "H": H, "fps": FPS}
    spec = _spec(DE_WORDS, preset=preset, lang="de")
    plan = C.layer_plan(C._layer_input(spec, {"words": DE_WORDS, "breaks": []}, src, 100, []))
    assert plan["presetId"] == preset
    assert plan["fonts"]["ok"] and not plan["approximate"]
    assert plan["band"] and 0 < plan["band"]["top"] < H
    assert plan["pages"] >= 1
    assert plan["stripped"] == 0


def test_notes_draws_lower_case_in_german():
    src = {"W": W, "H": H, "fps": FPS}
    plan = C.layer_plan(C._layer_input(_spec(DE_WORDS, preset="notes", lang="de"),
                                       {"words": DE_WORDS, "breaks": []}, src, 100, []))
    texts = [b["text"] for page in plan["layout"] for line in page["lines"] for b in line]
    assert texts == [w["text"].lower() for w in DE_WORDS]
    assert "größe" in texts and "straße" in texts   # ß stays, no SS


def test_magazine_spoken_word_changes_face_without_moving_the_bars():
    """The export draws the spoken word in the italic serif: the text's
    pixels change from one spoken word to the next, the black bars (the
    page's layout) do not move by a pixel."""
    src = {"W": W, "H": H, "fps": FPS}
    spec = _spec(EN_WORDS, preset="magazine", lang="en")
    mapped = {"words": EN_WORDS, "breaks": []}
    plan = C.layer_plan(C._layer_input(spec, mapped, src, 100, []))
    assert plan["fonts"]["ok"] and "elegant-serif-800i:latin" in plan["fonts"]["loaded"]
    band = plan["band"]
    # word 1 and word 2 spoken (mid-word, after the 0.12 s fade), same page
    a = _layer_band(spec, src, int(0.85 * FPS), mapped, band)
    b = _layer_band(spec, src, int(1.25 * FPS), mapped, band)
    assert np.array_equal(a[..., 3], b[..., 3])
    changed = np.abs(a[..., :3] - b[..., :3]).max(axis=2) > 64
    assert changed.sum() > 200


@pytest.mark.parametrize("v, face", [(2, "inter-display-700:cyrillic"), (3, "oswald-700:cyrillic")])
def test_the_doc_version_picks_one_words_cyrillic_face(v, face):
    """Wave 3b: the layer follows the doc's version — One Word draws
    Russian in Oswald for a version-3 doc and keeps Inter Display (the
    last resort it always had) for a version-2 one."""
    words = [{"id": f"r{i}", "text": t, "start": i * 0.4, "end": i * 0.4 + 0.35}
             for i, t in enumerate("Привет как дела".split())]
    src = {"W": W, "H": H, "fps": FPS}
    spec = _spec(words, preset="punch", lang="ru", docVersion=v)
    plan = C.layer_plan(C._layer_input(spec, {"words": words, "breaks": []}, src, 100, []))
    assert plan["fonts"]["ok"] and not plan["approximate"]
    assert plan["fonts"]["loaded"] == [face]


@pytest.mark.parametrize("preset, faces", [
    ("power", ["montserrat-900:latin", "montserrat-900:vietnamese"]),
    ("lightbold", ["montserrat-300:latin", "montserrat-300:vietnamese",
                   "montserrat-800:latin", "montserrat-800:vietnamese"]),
])
def test_vietnamese_draws_from_the_vietnamese_subsets(preset, faces):
    """Wave 3b: ơ ư ạ … come from the faces' Vietnamese subsets — the plan
    is complete (before, the served Latin subsets lacked them: exit 4)."""
    words = [{"id": f"v{i}", "text": t, "start": i * 0.4, "end": i * 0.4 + 0.35}
             for i, t in enumerate("Được thôi, cảm ơn bạn nhiều!".split())]
    src = {"W": W, "H": H, "fps": FPS}
    plan = C.layer_plan(C._layer_input(_spec(words, preset=preset, lang="vi"),
                                       {"words": words, "breaks": []}, src, 100, []))
    assert plan["fonts"]["ok"] and not plan["approximate"]
    assert plan["fonts"]["uncovered"] == []
    assert plan["fonts"]["loaded"] == faces


def _texts(*texts):
    return [{"id": f"x{i}", "text": t, "start": i * 0.4, "end": i * 0.4 + 0.35}
            for i, t in enumerate(texts)]


@pytest.mark.parametrize("preset, lang, text, faces", [
    # Karaoke's Poppins has no ơ (greyed for Vietnamese): the whole word
    ("karaoke", "vi", "cảm ơn", ["last-resort-700:letters"]),
    ("power", "de", "CO₂ statt CO2", ["last-resort-700:signs", "montserrat-900:latin"]),
    ("clipper", "de", "≥18 ≤3 ≈ ≠ √2 ∞ ⅓ π µm 50Ω GROẞ Αθήνα",
     ["bangers-400:latin", "last-resort-700:letters", "last-resort-700:signs"]),
    ("neon", "en", "left → right", ["last-resort-700:signs", "rubik-800:latin"]),
    ("power", "el", "Καλημέρα, κόσμε", ["last-resort-700:letters"]),
])
def test_what_a_styles_font_lacks_comes_from_the_last_resort(preset, lang, text, faces):
    """Every one of these stopped the export (exit 4) before."""
    words = _texts(*text.split())
    plan = C.layer_plan(C._layer_input(_spec(words, preset=preset, lang=lang),
                                       {"words": words, "breaks": []},
                                       {"W": W, "H": H, "fps": FPS}, 100, []))
    assert plan["fonts"]["ok"] and not plan["approximate"]
    assert plan["fonts"]["loaded"] == faces


def test_a_sign_from_the_last_resort_is_really_drawn():
    """Not a box, not a gap: "CO₂" has the ink of "CO" and a small 2 after
    it, below the middle of the capitals."""
    src = {"W": W, "H": H, "fps": FPS}

    def band_of(text):
        words = _texts(text)
        spec, mapped = _spec(words, preset="power", lang="de"), {"words": words, "breaks": []}
        band = {"top": 560, "height": 240}
        plan = C.layer_plan(C._layer_input(spec, mapped, src, 100, []))
        word = plan["layout"][0]["lines"][0][0]
        return _layer_band(spec, src, 8, mapped, band)[..., 3], word
    a, wa = band_of("CO₂")
    b, wb = band_of("CO")
    assert wa["text"] == "CO₂" and wa["w"] > wb["w"]
    x = int(wa["x"] + wb["w"] + 2)          # where the CO ends
    two = a[:, x:int(wa["x"] + wa["w"]) + 2]
    rows = np.nonzero(two.max(axis=1) > 200)[0]
    letters = np.nonzero(b.max(axis=1) > 200)[0]
    assert len(rows) > 10 and len(letters) > 20
    assert rows.mean() > letters.mean() + 5


def test_a_character_no_font_has_is_named_to_the_person_only():
    """What even the last resort lacks still stops the export, with a code
    of its own and the characters for the answer; the message, which the
    logs get, only counts them."""
    import pickle

    from backend import errors
    words = _texts("Das", "heißt", "שלום", "שם")
    with pytest.raises(C.CaptionCharactersError, match="exit 4") as e:
        C.layer_plan(C._layer_input(_spec(words, lang="de"),
                                    {"words": words, "breaks": []},
                                    {"W": W, "H": H, "fps": FPS}, 100, []))
    assert "uncovered characters: 4 (scripts: rtl)" in str(e.value)
    assert not set("שלום") & set(str(e.value))
    # (as Modal hands it on)
    for exc in (e.value, pickle.loads(pickle.dumps(e.value))):
        assert errors.render_error_code(exc) == "caption_characters"
        assert errors.render_error_params(exc) == {"chars": "שלום"}
        assert "שלום" not in errors.failure_summary(exc)


def test_marks_without_an_end_are_drawn_like_any_word(tmp_path):
    """Marks join the word before them, however many there are (layout.ts
    gluePunctuation): what is drawn of such a word is bounded, and so is
    the memory that takes, in a style with many layers too."""
    words = _texts("so", *["—" * 200] * 1500)
    layer_in = C._layer_input(_spec(words, preset="extrude"),
                              {"words": words, "breaks": []},
                              {"W": W, "H": H, "fps": FPS}, 25, [])
    plan = C.layer_plan(layer_in)
    [[drawn]] = plan["layout"][0]["lines"]
    assert drawn["text"].startswith("SO") and len(drawn["text"]) == 1000
    given = tmp_path / "in.json"
    given.write_text(json.dumps({**layer_in, "band": plan["band"]}))
    measure = ("import resource, subprocess, sys\n"
               "subprocess.run(sys.argv[2:], stdin=open(sys.argv[1]), "
               "stdout=subprocess.DEVNULL, check=True)\n"
               "print(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)")
    r = subprocess.run([sys.executable, "-c", measure, str(given),
                        *C._node_cmd("render")], capture_output=True,
                       text=True, check=True, timeout=120)
    assert int(r.stdout) < 400 * 1024


def _with(spec, **over):
    return {**spec, "style": {"presetId": spec["style"]["presetId"], "overrides": over}}


def test_customize_page_entrances_reach_the_export():
    """Wave 3b: Customize's Rise comes in from below in the export too,
    then settles exactly where None puts the page."""
    src = {"W": W, "H": H, "fps": FPS}
    mapped = {"words": EN_WORDS, "breaks": []}
    base = _spec(EN_WORDS, preset="power", lang="en", docVersion=3)
    rise, none = _with(base, animation="rise"), _with(base, animation="none")
    band = C.layer_plan(C._layer_input(rise, mapped, src, 100, []))["band"]
    top = lambda a: int(np.nonzero(a[..., 3].max(axis=1) > 128)[0][0])   # noqa: E731
    # 0.02 s into the first page (it starts at 0.3 s): Rise is still below its place
    a, b = _layer_band(rise, src, 8, mapped, band), _layer_band(none, src, 8, mapped, band)
    assert top(a) > top(b) + 4
    # settled (0.72 s): the same page, the same pixels
    a, b = _layer_band(rise, src, 18, mapped, band), _layer_band(none, src, 18, mapped, band)
    assert np.array_equal(a[..., 3], b[..., 3])


def test_customize_typing_types_each_word_on_in_the_export():
    """Wave 3b: Typing on a word-by-word style: the spoken word is typed
    on (part of it drawn just after it starts), then it is whole."""
    src = {"W": W, "H": H, "fps": FPS}
    mapped = {"words": EN_WORDS, "breaks": []}
    base = _spec(EN_WORDS, preset="reveal", lang="en", docVersion=3)
    typing, none = _with(base, animation="typing"), _with(base, animation="none")
    band = C.layer_plan(C._layer_input(typing, mapped, src, 100, []))["band"]
    ink = lambda a: float((a[..., 3] > 128).sum())   # noqa: E731
    # 0.02 s into the second word: typed in part, where None shows it whole
    # and Pop grows it from its middle (another picture)
    a, b = _layer_band(typing, src, 18, mapped, band), _layer_band(none, src, 18, mapped, band)
    assert ink(a) < ink(b) - 50
    pop = _layer_band(_with(base, animation="pop"), src, 18, mapped, band)
    assert not np.array_equal(a[..., 3], pop[..., 3])
    # 0.3 s in, before the third word: whole in both
    a, b = _layer_band(typing, src, 25, mapped, band), _layer_band(none, src, 25, mapped, band)
    assert np.array_equal(a[..., 3], b[..., 3])


# ── CJK with the job's subset ────────────────────────────────────────


def test_ja_draws_with_the_job_subset(tone_src, tmp_path):
    pytest.importorskip("fontTools")
    from backend import font_subset
    text = "誰もあなたが本題に入るまで十秒も待ってくれません"
    made = font_subset.make("noto-sans-jp-800", text, tmp_path / "fonts")
    words = [{"id": f"j{i}", "text": text[i * 2:i * 2 + 2], "start": 0.2 + 0.3 * i,
              "end": 0.45 + 0.3 * i} for i in range(len(text) // 2)]
    spec = _spec(words, preset="power", lang="ja",
                 fonts=[{"id": "noto-sans-jp-800", "json": "jobs/x/fonts/sub.json",
                         "ttf": "jobs/x/fonts/sub.ttf"}])
    files = {"jobs/x/fonts/sub.json": made["files"]["json"],
             "jobs/x/fonts/sub.ttf": made["files"]["ttf"]}
    fetched = []

    def fetch(key, path):
        fetched.append(key)
        shutil.copyfile(files[key], path)
    out = tmp_path / "ja.mp4"
    res = C.render_primary(str(tone_src), str(out), [(0.0, 4.0)], None, spec,
                           tmp_path / "w", fetch=fetch)
    assert sorted(fetched) == sorted(files)
    plan = res["plan"]
    assert plan["fonts"]["ok"] and not plan["approximate"]
    assert "noto-sans-jp-800:job" in plan["fonts"]["loaded"]
    assert plan["fonts"]["uncovered"] == []


# ── render_to_dir end to end ─────────────────────────────────────────


def test_render_to_dir_v2(tone_src, tmp_path):
    from backend import pipeline
    timings: dict = {}
    files = pipeline.render_to_dir(
        str(tone_src), str(tmp_path / "out"), TONE_SEGS, [], [], "clipper",
        "balanced", "en", ["1:1"], [{"start": 1.0, "end": 3.0, "title": "h"}],
        timings=timings, captions=_spec(WORDS))
    assert Path(files["primary"]).is_file() and Path(files["thumb"]).is_file()
    assert Path(files["formats"]["1:1"]).is_file()
    assert [h["k"] for h in files["hooks"]] == [1]
    assert {"captions_plan", "encode", "thumbnail", "formats", "hooks"} <= set(timings)
    assert "burn" not in timings and not (tmp_path / "out" / "captions").exists()


def test_emoji_never_fail_an_export(tone_src, tmp_path, capsys):
    """Emoji typed in the editor (or a symbol from Whisper): left out of
    the drawn text, like in the preview, with a count in the log."""
    words = [{"id": "e0", "text": "fire🔥", "start": 0.2, "end": 0.6},
             {"id": "e1", "text": "🎉", "start": 0.7, "end": 1.0},
             {"id": "e2", "text": "now👍🏽", "start": 1.1, "end": 1.5}]
    trace = tmp_path / "t.json"
    res = C.render_primary(str(tone_src), str(tmp_path / "e.mp4"), [(0.0, 2.0)], None,
                           _spec(words), tmp_path / "w", trace=str(trace))
    assert res["plan"]["stripped"] == 4 and res["plan"]["fonts"]["uncovered"] == []
    drawn = [w["text"] for p in json.loads(trace.read_text())["plan"]["layout"]
             for ln in p["lines"] for w in ln]
    assert drawn == ["FIRE", "NOW"]
    log = capsys.readouterr().out
    assert "4 emoji/symbol character(s)" in log and "🔥" not in log


def test_ux8_forced_breaks_start_caption_pages(tone_src, tmp_path):
    """A forced break in the v2 editor starts a new caption page in the
    export, as in the preview."""
    doc = json.loads((sim.REPO / "testdata/captions/ux8_doc.json").read_text())
    payload = json.loads((sim.REPO / "testdata/captions/ux8_payload.json").read_text())
    spec = _spec(C.source_words(payload["subtitles"], doc["words"]), preset="power")
    trace = tmp_path / "trace.json"
    C.render_primary(str(tone_src), str(tmp_path / "x.mp4"), [(0.0, 5.0)], None, spec,
                     tmp_path / "w", trace=str(trace))
    pages = json.loads(trace.read_text())["plan"]["layout"]
    firsts = [p["lines"][0][0]["id"] for p in pages]
    assert "w0008" in firsts and "w0012" in firsts, firsts
    assert all(w["id"] not in ("w0004", "w0011") for p in pages for ln in p["lines"] for w in ln)


def test_per_caption_position_and_size_reach_the_export(tone_src, tmp_path):
    """UT5: a caption moved and resized "Nur hier" in the editor
    (overrides.captions, keyed by the caption's first word id) is drawn
    there in the export; the other captions follow the style's own y and
    size; the band covers both."""
    over = {"y": 0.75, "captions": {"t0": {"y": 0.3, "sizeScale": 1.3}}}
    spec = {**_spec(WORDS, preset="power"), "style": {"presetId": "power", "overrides": over}}
    trace = tmp_path / "trace.json"
    res = C.render_primary(str(tone_src), str(tmp_path / "adj.mp4"), [(0.0, 6.0)], None, spec,
                           tmp_path / "w", trace=str(trace))
    pages = json.loads(trace.read_text())["plan"]["layout"]
    first, rest = pages[0], pages[1:]
    assert first["lines"][0][0]["id"] == "t0"
    ys = lambda p: [w["y"] for ln in p["lines"] for w in ln]   # noqa: E731
    centre = lambda p: (min(ys(p)) + max(ys(p))) / 2            # noqa: E731
    assert abs(centre(first) - 0.3 * H) < 0.06 * H
    assert all(abs(centre(p) - 0.75 * H) < 0.06 * H for p in rest)
    # bigger than the style's size, up to 1.3 × (whole pixels; a grown
    # caption stays inside 96 % of the frame width)
    normal = max(p["px"] for p in rest)
    assert normal < first["px"] <= 1.3 * normal + 1
    band = res["band"]
    assert band["top"] < 0.3 * H - first["px"] and band["top"] + band["height"] > 0.75 * H
    # In the encoded frame the caption is up there, not at the style's y:
    # against the same render without the caption's own values.
    plain = {**spec, "style": {"presetId": "power", "overrides": {"y": 0.75}}}
    C.render_primary(str(tone_src), str(tmp_path / "plain.mp4"), [(0.0, 6.0)], None, plain,
                     tmp_path / "w2")
    n = int(0.45 * 30)
    a = np.asarray(cm.frame_at(tmp_path / "adj.mp4", n).convert("L"), dtype=np.int32)
    b = np.asarray(cm.frame_at(tmp_path / "plain.mp4", n).convert("L"), dtype=np.int32)

    def diff(y0: float, y1: float) -> float:
        rows = slice(int(y0 * H), int(y1 * H))
        return float(np.abs(a[rows] - b[rows]).mean())
    assert diff(0.25, 0.35) > 8, diff(0.25, 0.35)      # adj draws there, plain doesn't
    assert diff(0.70, 0.80) > 8, diff(0.70, 0.80)      # plain draws there, adj doesn't
    assert diff(0.45, 0.55) < 1.5, diff(0.45, 0.55)    # neither


def test_a_font_that_fails_to_load_fails_the_render(tone_src, tmp_path, monkeypatch):
    """No silent fallback font in an export: the layer exits 3, the job
    gets render_failed (and goes back to the editor)."""
    from backend import errors
    monkeypatch.setenv("CLEO_CAPTION_FONTS_DIR", str(tmp_path / "no-fonts"))
    with pytest.raises(C.CaptionLayerError, match="exit 3") as e:
        C.render_primary(str(tone_src), str(tmp_path / "x.mp4"), TONE_SEGS[:1], None,
                         _spec(WORDS), tmp_path / "w")
    assert errors.render_error_code(e.value) == "render_failed"


def test_characters_without_a_font_fail_instead_of_tofu(tone_src, tmp_path):
    """A ja render without the job's subset: the layer exits 4, never a
    "successful" export with tofu. The font is missing, not the kanji."""
    words = [{"id": "j0", "text": "成果", "start": 0.2, "end": 0.8}]
    with pytest.raises(C.CaptionFontError, match="exit 4"):
        C.render_primary(str(tone_src), str(tmp_path / "x.mp4"), [(0.0, 2.0)], None,
                         _spec(words, lang="ja"), tmp_path / "w")


def test_a_subset_that_cant_be_fetched_fails_the_render(tone_src, tmp_path):
    def fetch(key, path):
        raise FileNotFoundError(key)
    spec = _spec([{"id": "j0", "text": "成果", "start": 0.2, "end": 0.8}], lang="ja",
                 fonts=[{"id": "noto-sans-jp-800", "json": "jobs/x/fonts/a.json",
                         "ttf": "jobs/x/fonts/a.ttf"}])
    with pytest.raises(C.CaptionFontError, match="unavailable"):
        C.render_primary(str(tone_src), str(tmp_path / "x.mp4"), [(0.0, 2.0)], None,
                         spec, tmp_path / "w", fetch=fetch)
