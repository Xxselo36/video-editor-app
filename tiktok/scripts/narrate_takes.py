#!/usr/bin/env python3
"""Narration from recorded takes: for a voice that is not Kokoro (scripts/narrate.py).

Each line of src/videos/<Name>/script.json exists as one or more takes
<takes_dir>/<line id>-<anything>.wav, for example from an expressive speech
model run several times with different seeds. For every line this picks the
take in which a speech recogniser (faster-whisper) hears exactly the script's
words, among those the one whose pitch is nearest to the voice's overall
pitch (so the narrator stays one person), trims it, levels it, joins the
lines with their pauses (every line starts on a frame boundary) and writes

    public/voice/<Name>/narration.wav   (48 kHz mono, peak -3 dB)
    src/videos/<Name>/narration.json    (type `Narration`, src/town/narration.ts)

Word times come from the recogniser's word timestamps (about 0.05 to 0.1 s).

Two optional fields of script.json:
  "hint":  words the recogniser should expect ("Um, shh, Cleo cut."), for
           sounds it otherwise writes in several ways.
  "shift": {"pitch": 1.1, "formant": 1.07, "range": 1.1} raises the finished
           voice (Praat "Change gender": pitch and its range as factors, the
           formants as a ratio). Lengths stay, so the word times stay true.

    <venv>/bin/python scripts/narrate_takes.py <Name> <takes_dir> [--fps 30]
    venv: pip install faster-whisper praat-parselmouth numpy
"""
import difflib, glob, json, os, re, subprocess, sys
import numpy as np
import parselmouth
from faster_whisper import WhisperModel

name, takes_dir = sys.argv[1], sys.argv[2]
fps = int(sys.argv[sys.argv.index("--fps") + 1]) if "--fps" in sys.argv else 30
SR = 48000
script = json.load(open(f"src/videos/{name}/script.json"))
model = WhisperModel("medium.en", device="cpu", compute_type="int8", cpu_threads=4)

def load(path, sr):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", str(sr), "-"], check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()

# What the recogniser writes for what was said.
FIX = {"clio": "cleo", "cleocuts": "cleo cuts", "cleocut": "cleo cut", "takeout": "take out", "talked": "talk", "set": "said",
       "sh": "shh", "shhh": "shh", "umm": "um", "uh": "um", "3000": "three thousand", "3": "three", "2": "two", "0": "zero"}

def norm(text):
    text = re.sub(r"[^a-z0-9' ]+", " ", text.lower().replace("’", "'").replace(",000", " thousand"))
    out = []
    for w in text.split():
        w = FIX.get(w.strip("'"), w.strip("'"))
        out.extend(w.split())
    return out

def trim(x, sr, keep=0.02):
    n = int(sr * 0.01)
    r = np.sqrt((x[: len(x) // n * n].reshape(-1, n) ** 2).mean(axis=1))
    loud = np.where(r > r.max() * 10 ** (-38 / 20))[0]
    a = max(0, loud[0] * n - int(keep * sr)); b = min(len(x), (loud[-1] + 1) * n + int(keep * sr))
    y = x[a:b].copy()
    f = int(sr * 0.005)
    y[:f] *= np.linspace(0, 1, f); y[-f:] *= np.linspace(1, 0, f)
    return y, a / sr

def hear(x16, hint):
    segs, _ = model.transcribe(x16, word_timestamps=True, beam_size=5, condition_on_previous_text=False, initial_prompt=hint)
    words = []
    for seg in segs:
        for w in seg.words:
            text = w.word.strip()
            if w.end - w.start <= 0:  # a word without length was not spoken
                continue
            if text.startswith("'") and words:  # DON + 'T
                words[-1] = (words[-1][0] + text, words[-1][1], w.end)
            else:
                words.append((text, w.start, w.end))
    return words

takes = {}
for ln in script["lines"]:
    cands = []
    for p in sorted(glob.glob(os.path.join(takes_dir, ln["id"] + "-*.wav"))):
        x16 = load(p, 16000)
        # With the hint the recogniser spells "shh" and "um" as the script does, but now and then adds a word at the end: hear both ways, keep the better.
        want, errs, words = norm(ln["text"]), None, []
        for hint in ([script["hint"], None] if script.get("hint") else [None]):
            heard = hear(x16, hint)
            got = norm(" ".join(w[0] for w in heard))
            e = sum(max(o[2] - o[1], o[4] - o[3]) for o in difflib.SequenceMatcher(a=want, b=got, autojunk=False).get_opcodes() if o[0] != "equal")
            if errs is None or e < errs:
                errs, words = e, heard
            if errs == 0:
                break
        f0 = parselmouth.Sound(p).to_pitch_ac(pitch_floor=70, pitch_ceiling=450).selected_array["frequency"]
        f0 = f0[f0 > 0]
        cands.append({"path": p, "errs": errs, "words": words, "f0": float(np.median(f0)) if len(f0) else 0.0, "dur": len(x16) / 16000})
    if not cands:
        sys.exit(f"no take for line {ln['id']}")
    takes[ln["id"]] = cands

voice_f0 = float(np.median([c["f0"] for cs in takes.values() for c in cs if c["errs"] == 0 and c["f0"] > 0]))
parts, lines, words_out, t = [], [], [], 0.0
print(f"voice pitch {voice_f0:.0f} Hz")
for ln in script["lines"]:
    cands = sorted(takes[ln["id"]], key=lambda c: (c["errs"], abs(12 * np.log2(max(c["f0"], 1) / voice_f0))))
    c = cands[0]
    x = load(c["path"], SR)
    y, cut = trim(x, SR)
    y *= 10 ** (-23 / 20) / max(np.sqrt((y ** 2).mean()), 1e-6)
    t = np.ceil(t * fps - 1e-6) / fps
    pad = int(round(t * SR)) - sum(len(p) for p in parts)
    parts.append(np.zeros(max(0, pad), dtype=np.float32))
    dur = len(y) / SR
    # the script's words, timed from the recogniser's words
    want = [w for w in ln["text"].split() if re.search(r"[A-Za-z0-9]", w)]
    heard = [(norm(w[0]), w[1], w[2]) for w in c["words"]]
    flat = [(tok, s, e) for toks, s, e in heard for tok in toks]
    wn = [norm(w) for w in want]
    wflat = [(tok, i) for i, toks in enumerate(wn) for tok in toks]
    times = {}
    sm = difflib.SequenceMatcher(a=[a for a, _ in wflat], b=[b for b, _, _ in flat], autojunk=False)
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            i = wflat[blk.a + k][1]
            s, e = flat[blk.b + k][1] - cut, flat[blk.b + k][2] - cut
            times[i] = (min(times.get(i, (s, e))[0], s), max(times.get(i, (s, e))[1], e))
    for i, w in enumerate(want):
        if i in times:
            s, e = times[i]
        else:
            s = e = None
        words_out.append([w, s, e, ln["id"], t, dur, i, len(want)])
    lines.append({"id": ln["id"], "text": ln["text"], "start": round(t, 4), "end": round(t + dur, 4)})
    parts.append(y)
    print(f'{ln["id"]:5} {os.path.basename(c["path"]):16} errs {c["errs"]} f0 {c["f0"]:4.0f} {dur:5.2f}s  frame {round(t * fps)}')
    t += dur + float(ln.get("pause", 0.3))

final = []
for w, s, e, lid, t0, dur, i, n in words_out:
    if s is None:
        s = dur * i / n; e = dur * (i + 1) / n
    s = min(max(0.0, s), dur); e = min(max(s + 0.03, e), dur)
    if i == 0:
        s = 0.0
    final.append({"text": w, "start": round(t0 + s, 4), "end": round(t0 + e, 4), "line": lid})
for a, b in zip(final, final[1:]):
    if b["start"] < a["start"]:
        b["start"] = a["start"] + 0.03
full = np.concatenate(parts + [np.zeros(int(0.4 * SR), dtype=np.float32)])
shift = script.get("shift")
if shift:
    snd = parselmouth.Sound(full.astype(np.float64), SR)
    f0 = snd.to_pitch_ac(pitch_floor=70, pitch_ceiling=500).selected_array["frequency"]
    median = float(np.median(f0[f0 > 0]))
    out = parselmouth.praat.call(snd, "Change gender", 70, 600, float(shift.get("formant", 1)), median * float(shift.get("pitch", 1)), float(shift.get("range", 1)), 1.0)
    y = out.values[0].astype(np.float32)
    full = y[: len(full)] if len(y) >= len(full) else np.concatenate([y, np.zeros(len(full) - len(y), dtype=np.float32)])
    print(f"voice raised: median {median:.0f} Hz -> {median * float(shift.get('pitch', 1)):.0f} Hz, formants x{shift.get('formant', 1)}")
full *= 10 ** (-3 / 20) / np.abs(full).max()
os.makedirs(f"public/voice/{name}", exist_ok=True)
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", f"public/voice/{name}/narration.wav"], input=full.tobytes(), check=True)
json.dump({"voice": script.get("voice", ""), "speed": script.get("speed", 1), "duration": round(len(full) / SR, 4), "lines": lines, "words": final}, open(f"src/videos/{name}/narration.json", "w"), indent=1)
print(f"{len(full)/SR:.2f} s, {len(final)} words")
