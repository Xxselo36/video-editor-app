"""Word times on the sound (backend/word_times.py), and the cuts made with
them.

fixtures/heard_words.json: what Whisper large-v3 on our GPU wrote down of
six recordings, when the sentences really were said, and how loud each
10 ms was (dB of full scale + 100); no sound. Made with
.github/scripts/ears_compare.py: Piper's voices, and people, read sentences
of FLEURS (Google, CC BY 4.0). The sound is made here: noise in the band of
a voice, as loud as the recording was."""
from __future__ import annotations

import base64
import json
import random
import shutil
import statistics
import subprocess
import time
import wave
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np
import pytest

from backend import word_times

RATE = 16_000
HEARD = {r["name"]: r for r in json.loads(
    (Path(__file__).parent / "fixtures/heard_words.json").read_text("utf-8"))}


def sound(levels: np.ndarray, seed: int = 1) -> np.ndarray:
    """Sound with these levels (dB per 10 ms)."""
    n = len(levels) * 160
    spectrum = np.fft.rfft(np.random.default_rng(seed).standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / RATE)
    spectrum[(f < 400) | (f > 1800)] = 0
    x = np.fft.irfft(spectrum, n).reshape(-1, 160)
    x *= 10 ** (np.asarray(levels, float)[:, None] / 20) / np.sqrt(
        (x ** 2).mean(axis=1, keepdims=True))
    return x.reshape(-1).astype(np.float32)


def recorded(name: str) -> tuple[list[dict], np.ndarray, list[dict]]:
    r = HEARD[name]
    words = [{"word": w, "start": a, "end": b, "probability": p}
             for w, a, b, p in r["words"]]
    levels = np.frombuffer(base64.b64decode(r["levels"]), np.uint8) - 100.0
    return words, sound(levels), r["said"]


def W(*items) -> list[dict]:
    return [{"word": w, "start": a, "end": b, "probability": 0.9}
            for w, a, b in items]


def room(seconds: float, *spoken: tuple[float, float, float],
         floor: float = -65) -> np.ndarray:
    """Levels of a quiet room in which something sounds: (from, to, dB)."""
    x = np.full(round(seconds * 100), float(floor))
    for a, b, db in spoken:
        x[round(a * 100):round(b * 100)] = db
    return x


def times(words: list[dict]) -> list:
    """(start, end) of the words, to be compared to two hundredths."""
    return [pytest.approx((w["start"], w["end"]), abs=0.021) for w in words]


def check_whole(before: list[dict], after: list[dict]) -> None:
    """The same words in the same order, none over another."""
    assert [(w["word"], w["probability"]) for w in after] == [
        (w["word"], w["probability"]) for w in before]
    assert all(w["end"] > w["start"] >= 0 for w in after)
    assert all(b["start"] >= a["end"] - 1e-6 for a, b in zip(after, after[1:]))


# ── one habit of the model after the other ────────────────────────────


def test_a_phrase_begins_and_ends_with_its_sound():
    x = sound(room(6, (1, 2, -20), (3.2, 4.4, -20)))
    raw = W((" Wir", 0.72, 1.18), (" fangen", 1.18, 1.52), (" an.", 1.52, 1.78),
            (" Heute", 2.9, 3.4), (" geht", 3.4, 3.7), (" es", 3.7, 4.2))
    got = word_times.settle(raw, x)
    check_whole(raw, got)
    assert times(got) == [(1.0, 1.3), (1.3, 1.64), (1.64, 2.0),
                          (3.2, 3.52), (3.52, 3.82), (3.82, 4.4)]
    assert raw[0]["start"] == 0.72          # (its own list)


def test_a_long_word_begins_with_its_sound():
    """The model begins the first word half a second late: a long one is
    longer than that, before a short one something else is heard."""
    x = sound(room(5, (1, 4, -20)))
    for word, start in ((" Naturwissenschaftler", 1.0), (" Der", 1.52)):
        got = word_times.settle(W((word, 1.4, 1.96), (" und", 1.96, 2.2)), x)
        assert times(got)[0] == (start, 2.08)


def test_a_word_put_before_the_pause_opens_the_sentence_after_it():
    x = sound(room(9, (1, 2, -20), (5, 6.5, -20)))
    got = word_times.settle(
        W((" Cleo", 0.7, 1.2), (" cut.", 1.2, 1.8), (" Der", 1.97, 2.4),
          (" Winter", 5.12, 5.5), (" kann", 5.5, 6.3)), x)
    assert times(got)[1:4] == [(1.32, 2.0), (5.0, 5.24), (5.24, 5.62)]


def test_the_last_word_of_a_sentence_stays_there_when_it_fades():
    # (the end of it is under the noise)
    x = sound(room(9, (1, 1.7, -20), (4, 5.5, -20), floor=-38))
    got = word_times.settle(
        W((" Das", 0.7, 1.1), (" letzte.", 1.45, 1.95), (" Cleo", 3.7, 4.3),
          (" keep.", 4.3, 5.2)), x)
    assert got[1]["end"] < 2.2


def test_a_short_stop_between_two_words_is_between_them():
    x = sound(room(5, (1, 1.8, -20), (2.0, 3, -20)))
    got = word_times.settle(
        W((" Also,", 0.75, 1.7), (" bitte", 1.7, 2.3), (" sehr.", 2.3, 2.7)), x)
    assert times(got) == [(1.0, 1.8), (2.0, 2.42), (2.42, 3.0)]


@pytest.mark.parametrize("floor, first, second", [
    (-60, (1.0, 1.8), (2.0, 2.42)), (-38, (1.0, 1.82), (1.82, 2.42))])
def test_with_noise_a_word_is_not_torn_in_two(floor, first, second):
    """The model passes from one word into the next. Where noise or music is
    nearly as loud as the voice, a gap in the level there is a quiet
    syllable: left between the words, it would be cut out of them."""
    x = sound(room(5, (1, 1.8, -20), (2.0, 3, -20), floor=floor))
    raw = W((" Also,", 0.75, 1.7), (" bitte", 1.7, 2.3), (" sehr.", 2.3, 2.7))
    assert times(word_times.settle(raw, x))[:2] == [first, second]
    # A pause that the model hears, too, is one.
    raw[0]["end"] = 1.55
    got = word_times.settle(raw, x)
    assert got[1]["start"] - got[0]["end"] > 0.1


def test_a_sound_between_two_stops_is_a_word_of_its_own():
    x = sound(room(5, (1, 1.6, -20), (1.8, 1.95, -20), (2.15, 3.2, -20)))
    got = word_times.settle(
        W((" hineinraste,", 0.9, 1.64), (" wurde", 1.86, 2.14),
          (" keiner", 2.14, 2.6), (" von", 2.6, 3.0)), x)
    assert times(got)[1] == (1.8, 1.95)


def test_an_untranscribed_sound_keeps_its_gap():
    """"… Test äääh und …": no word is stretched over the "äh", so that
    src/word_gap_detection.py finds it."""
    from src.word_gap_detection import find_word_gap_cuts
    x = sound(room(6, (1, 1.8, -20), (2.0, 2.7, -20), (2.9, 4, -20)))
    got = word_times.settle(
        W((" ein", 0.75, 1.2), (" Test", 1.2, 1.62), (" und", 2.75, 3.1),
          (" weiter", 3.1, 3.8)), x)
    assert [(round(a, 1), round(b, 1)) for a, b, _g in find_word_gap_cuts(
        {"segments": [{"words": got}]})] == [(1.8, 2.9)]


@pytest.mark.parametrize("what,noise", [
    ("a breath", (2.5, 2.98, -38)), ("a click", (2.6, 2.63, -15)),
    ("a cough", (2.2, 2.45, -22))])
def test_what_is_no_voice_before_a_word_is_not_the_word(what, noise):
    x = sound(room(6, (1, 1.6, -20), noise, (3, 4, -20)))
    got = word_times.settle(
        W((" Gut.", 0.8, 1.4), (" Heute", 2.72, 3.2), (" schon.", 3.2, 3.8)), x)
    assert got[0]["end"] == pytest.approx(1.6, abs=0.03)
    assert 2.8 <= got[1]["start"] <= 3.01


def test_with_loud_music_the_words_are_only_moved():
    levels = -22 + 4 * np.sin(np.arange(1000) / 7)
    raw = W((" Eins,", 1.0, 1.4), (" zwei,", 1.4, 1.9), (" drei.", 5.0, 5.4))
    got = word_times.settle(raw, sound(levels))
    assert times(got) == [(1.12, 1.52), (1.52, 2.02), (5.12, 5.52)]


def test_a_sign_without_a_time_harms_no_other_word():
    x = sound(room(9, (1, 7, -20)))
    raw = W((" Arktik", 0.8, 1.5), ("-", 1.5, 1.5), (" oder", 1.5, 1.9),
            (" Antarktis", 1.9, 2.6), (" nicht", 2.6, 6.8))
    got = word_times.settle(raw, x)
    check_whole(raw, got)
    assert times(got)[3] == (2.02, 2.72)


@pytest.mark.parametrize("raw,x", [
    ([], sound(room(3, (1, 2, -20)))),
    (W((" Ja.", 0.1, 0.2)), np.zeros(1000, np.float32)),
    (W((" Ja.", 0.1, 0.2)), np.zeros(0, np.float32)),
    (W((" Ja.", 1.1, 1.2)), np.zeros(RATE * 3, np.float32)),
    (W((" Ja.", 9.1, 9.2)), sound(room(3, (1, 2, -20)))),
])
def test_nothing_to_go_by(raw, x):
    got = word_times.settle(raw, x)
    check_whole(raw, got)
    assert all(abs(g["start"] - w["start"]) < 0.2 for g, w in zip(got, raw))


def test_whatever_comes_no_word_is_lost_or_over_another():
    rnd = random.Random(5)
    for turn in range(60):
        levels = np.repeat([rnd.choice((-70, -45, -30, -20, -12))
                            for _ in range(80)], 15).astype(float)
        t, raw = 0.0, []
        for k in range(rnd.randrange(1, 40)):
            t += rnd.choice((0, 0, 0, 0.1, 0.5, 2, -0.1))
            e = t + rnd.choice((0, 0.02, 0.1, 0.3, 0.8, 1.5))
            raw.append({"word": rnd.choice((" so", " und,", " Cleo", " cut.", "-")),
                        "start": max(0.0, t), "end": max(0.0, e),
                        "probability": 0.5})
            t = e
        check_whole(raw, word_times.settle(raw, sound(levels, turn)))


def test_an_hour_takes_seconds():
    raw, x, _said = recorded("de-commands")
    s = len(x) / RATE
    n = int(3600 / s)
    many = [{**w, "start": w["start"] + k * s, "end": w["end"] + k * s}
            for k in range(n) for w in raw]
    x = np.tile(x, n)
    t = time.process_time()
    word_times.settle(many, x)
    word_times.unheard(many, x)
    assert time.process_time() - t < 20


# ── what was really heard ─────────────────────────────────────────────


def norm(text: str) -> list[str]:
    return ["".join(c for c in t.lower() if c.isalnum())
            for t in text.replace("-", " ").split()]


def off(said: list[dict], words: list[dict]) -> list[float]:
    """How far the first word of every sentence begins from where the
    sentence does, and the last one ends from its end."""
    truth = [(t, i) for i, s in enumerate(said) for t in norm(s.get("text", ""))]
    heard = [(t, w) for w in words for t in norm(w["word"])]
    at = {}
    for m in SequenceMatcher(a=[t for t, _ in truth], b=[t for t, _ in heard],
                             autojunk=False).get_matching_blocks():
        at |= {m.a + k: heard[m.b + k][1] for k in range(m.size)}
    out, first = [], 0
    for i, s in enumerate(said):
        n = sum(j == i for _t, j in truth)
        a, z = at.get(first), at.get(first + n - 1)
        first += n
        out += [abs(a["start"] - s["start"])] if n and a else []
        out += [abs(z["end"] - s["end"])] if n and z else []
    return out


@pytest.mark.parametrize("name,middle,most", [
    ("de-commands", 0.02, 0.05), ("en-commands", 0.02, 0.05),
    ("pl-voice", 0.02, 0.07), ("de-commands-0-music", 0.1, 0.4),
    # (a weak first sound of this voice is under the noise)
    ("de-commands-1-noise", 0.1, 0.5)])
def test_sentences_begin_and_end_where_they_were_said(name, middle, most):
    raw, x, said = recorded(name)
    got = word_times.settle(raw, x)
    check_whole(raw, got)
    before, after = off(said, raw), off(said, got)
    assert len(after) >= 8
    assert statistics.median(after) <= middle < statistics.median(before)
    assert max(after) <= most < max(before)


def test_a_sentence_the_model_skipped_is_found():
    raw, x, said = recorded("en-people")
    skipped = next(s for s in said if s["text"].startswith("Then, Lakkha"))
    found = word_times.unheard(raw, x)
    assert any(a < skipped["start"] + 0.6 and b > skipped["end"] - 1
               for a, b in found)
    # and little else: every find is listened to once more
    assert sum(b - a for a, b in found) < 0.3 * len(x) / RATE
    for name in ("de-commands", "en-commands", "pl-voice"):
        assert word_times.unheard(*recorded(name)[:2]) == [], name


# ── the cuts ──────────────────────────────────────────────────────────


def analysis(tmp_path, monkeypatch, words, x, language="de"):
    """The kept (start, end) of the real analysis with this transcript."""
    from backend import whisper_groq
    from src import plugin_api
    segments, last = [], None
    for w in words:
        if last is None or w["start"] - last > 0.6:
            segments.append({"words": []})
        segments[-1]["words"].append({**w, "word": w["word"].strip()})
        last = w["end"]
    for s in segments:
        s["text"] = " ".join(w["word"] for w in s["words"])
        s["start"], s["end"] = s["words"][0]["start"], s["words"][-1]["end"]
    monkeypatch.setattr(
        whisper_groq, "transcribe_via_groq_multilang", lambda *a, **k: {
            "text": "", "segments": segments, "language": language})
    monkeypatch.setenv("CLEO_LOCAL_WHISPER", "0")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    wav, video = tmp_path / "a.wav", tmp_path / "a.mp4"
    with wave.open(str(wav), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         f"color=c=black:s=64x64:r=10:d={len(x) / RATE}", "-i", str(wav),
         "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
         "-shortest", str(video)], check=True)
    r = plugin_api.analyze_video(str(video), voice_triggers=True)
    return [(float(a), float(b)) for a, b in r.segments]


needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None,
                                  reason="needs ffmpeg")


@needs_ffmpeg
@pytest.mark.parametrize("name", ["de-commands", "en-commands",
                                  "de-commands-1-noise"])
def test_kept_sentences_are_whole_and_commands_gone(tmp_path, monkeypatch, name):
    raw, x, said = recorded(name)
    kept = analysis(tmp_path, monkeypatch, word_times.settle(raw, x), x,
                    HEARD[name]["lang"])

    def on(s: dict) -> float:
        return sum(max(0.0, min(b, s["end"]) - max(a, s["start"]))
                   for a, b in kept)
    wanted = [s for s, c in zip(said, said[1:])
              if "text" in s and c.get("cmd") == "keep"]
    assert len(wanted) >= 2
    for s in said:
        long = s["end"] - s["start"]
        if "cmd" in s:
            assert on(s) < 0.12, s
        elif s in wanted:
            # ("Äh, ich meine, …": the filler goes)
            filler = s["text"].split()[0] in ("Ähm,", "Äh,", "Uh,", "Uhm,")
            inside = [(a, b) for a, b in kept
                      if a < s["end"] and b > s["start"]]
            assert inside[0][0] - s["start"] < (1.2 if filler else 0.06), s
            assert s["end"] - inside[-1][1] < 0.06, s
            assert on(s) > long - (1.3 if filler else 0.15), s


@needs_ffmpeg
def test_only_a_hesitation_is_cut_never_what_was_said(tmp_path, monkeypatch):
    """A "%" or a dash of its own has the time of a spoken word, "..." that
    of an "äh"; and where a whole sentence was not written down, it stays."""
    x = sound(room(16, (1, 15, -20)))
    kept = analysis(tmp_path, monkeypatch, W(
        ("Etwa", 1.0, 1.5), ("80", 1.5, 1.9), ("%", 1.9, 2.5),
        ("sind", 2.5, 3.0), ("–", 3.0, 3.5), ("gut", 3.5, 4.0),
        ("...", 4.0, 4.6), ("Wir", 4.6, 5.0), ("sehen.", 5.0, 5.6),
        # (5.6 to 9: nothing written down; 10 to 10.6: "äh")
        ("Und", 9.0, 9.4), ("dann", 9.4, 10.0), ("weiter.", 10.6, 15.0)), x)
    cut = [(round(a, 1), round(b, 1)) for (_a, a), (b, _b) in zip(kept, kept[1:])]
    assert cut == [(4.0, 4.6), (10.0, 10.6)]
