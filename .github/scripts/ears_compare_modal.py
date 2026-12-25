"""ears_compare.py on Modal: Groq's key and the GPUs are there.

    modal run .github/scripts/ears_compare_modal.py

An app of its own that ends with the run (nothing is deployed, the render
app is not touched). Used by .github/workflows/llm-compare.yml (steps
"ears"). Costs about seven of the day's requests at Groq and some cents at
Modal; the log holds numbers only.
"""
from __future__ import annotations

import modal

SCRIPTS = "/app/.github/scripts"
LOCK = "/opt/cleo-requirements.lock"
LOCKED = f"--require-hashes --only-binary :all: -c {LOCK}"
MODEL = "Systran/faster-whisper-large-v3"
REVISION = "edaa852ec7e145841d8ffdb056a99866b5f0a478"
HF = "https://huggingface.co"
PEOPLE = ("de_de", "en_us", "tr_tr", "es_419")      # their recordings, too
FLEURS = PEOPLE + ("fr_fr", "it_it", "pt_br", "pl_pl", "nl_nl", "ru_ru")
VOICES = ("de/de_DE/thorsten/medium/de_DE-thorsten-medium",
          "de/de_DE/kerstin/low/de_DE-kerstin-low",
          "en/en_US/ryan/medium/en_US-ryan-medium",
          "en/en_US/lessac/medium/en_US-lessac-medium",
          "fr/fr_FR/siwis/medium/fr_FR-siwis-medium",
          "it/it_IT/paola/medium/it_IT-paola-medium",
          "es/es_ES/davefx/medium/es_ES-davefx-medium",
          "pt/pt_BR/faber/medium/pt_BR-faber-medium",
          "pl/pl_PL/gosia/medium/pl_PL-gosia-medium",
          "nl/nl_BE/nathalie/medium/nl_BE-nathalie-medium",
          "tr/tr_TR/dfki/medium/tr_TR-dfki-medium",
          "ru/ru_RU/irina/medium/ru_RU-irina-medium")
RECORDINGS = (("de-people", 5.0), ("en-people", 5.0), ("de-commands", 5.0),
              ("en-commands", 5.0), ("de-noise", 3.0), ("tr-people", 3.0),
              ("es-people", 3.0))
# Which ways to run our own, and which recordings Groq hears (its requests
# of a day are few): "one", "two" (the English pass, too) or "no".
MODES = "seq,seq+wake,batch8,batch8+ts,batch8+gap5,batch8+ts+gap5+pad2"
GROQ = "one"

app = modal.App("cleocuts-ears-compare")


def _code(image: modal.Image) -> modal.Image:
    return (image
            .add_local_dir("src", remote_path="/app/src",
                           ignore=["**/__pycache__"])
            .add_local_dir("backend", remote_path="/app/backend",
                           ignore=["captions/**", "**/__pycache__", "tests/**"])
            .add_local_file(".github/scripts/ears_compare.py",
                            f"{SCRIPTS}/ears_compare.py"))


base = (modal.Image.debian_slim(python_version="3.13")
        .apt_install("curl", "ffmpeg")
        .add_local_file("backend/requirements.lock", LOCK, copy=True)
        .pip_install("pip==26.3.1"))

fetch = ["mkdir -p /data"]
for code in FLEURS:
    at = f"{HF}/datasets/google/fleurs/resolve/main/data/{code}"
    fetch += [f"curl -fsSL -o /data/{code}.dev.tsv {at}/dev.tsv"]
    if code in PEOPLE:
        fetch += [f"curl -fsSL -o /data/{code}.dev.tar.gz {at}/audio/dev.tar.gz"]
for voice in VOICES:
    at = f"{HF}/rhasspy/piper-voices/resolve/main/{voice}"
    name = voice.rsplit("/", 1)[1]
    fetch += [f"curl -fsSL -o /data/{name}.onnx {at}.onnx",
              f"curl -fsSL -o /data/{name}.onnx.json {at}.onnx.json"]

maker = _code(base
              .pip_install("openai", "numpy", "scipy", extra_options=LOCKED)
              .pip_install("piper-tts==1.9.2")
              .run_commands(*fetch))
# The GPU's own libraries come by pip, too; the model lies in the image.
listener = _code(
    base
    .pip_install("faster-whisper", "numpy", "scipy", extra_options=LOCKED)
    .pip_install("nvidia-cublas-cu12==12.9.3.13", "nvidia-cudnn-cu12==9.29.0.40")
    .run_commands("python -c \"from huggingface_hub import snapshot_download; "
                  f"snapshot_download('{MODEL}', revision='{REVISION}', "
                  "local_dir='/model')\"")
    .env({"LD_LIBRARY_PATH": ":".join(
        f"/usr/local/lib/python3.13/site-packages/nvidia/{lib}/lib"
        for lib in ("cublas", "cudnn"))}))


@app.function(image=maker, cpu=4.0, memory=4096, timeout=900,
              max_containers=7,
              secrets=[modal.Secret.from_name("cleocuts-ai")])
def record(name: str, minutes: float, groq: str) -> dict:
    """The recording, and what Groq hears in it."""
    import sys
    from pathlib import Path
    sys.path[:0] = [SCRIPTS, "/app"]
    import ears_compare as ears
    rec = ears.recording(Path("/data"), name, minutes)
    rec["heard"] = {}
    for language in {"no": (), "one": (None,), "two": (None, "en")}[groq]:
        if language == rec["lang"]:
            continue
        try:
            words, lang, took = ears.groq(rec, language)
            rec["heard"][f"groq {language or 'auto'}"] = words
            print(ears.line(f"groq {language or 'auto'}", rec,
                            ears.measure(rec, words), lang, took), flush=True)
        except Exception as e:      # (its text may name the account)
            print(f"{name}: groq failed ({type(e).__name__})", flush=True)
    # (it goes by way of the machine that runs this, which has no numpy)
    rec["audio"] = ears.wav_bytes(rec["audio"])
    return rec


@app.function(image=listener, gpu="A10", cpu=4.0, memory=16384, timeout=1500)
def listen(recs: list[dict], modes: list[str], sent: float) -> dict:
    """Every recording in every way: {recording: {way: words}}."""
    import sys
    import time
    start = time.time() - sent
    sys.path[:0] = [SCRIPTS, "/app"]
    import ears_compare as ears
    recs = [{**r, "audio": ears._wav(r["audio"])} for r in recs]
    own = ears.Own("/model", "cuda", "float16")
    print(f"container after {start:.1f} s, model after {own.load_s:.1f} s more",
          flush=True)
    own(recs[0]["audio"][:16_000 * 20], "seq")      # (the first one is slower)
    out: dict = {r["name"]: {} for r in recs}
    for mode in modes:
        for rec in recs:
            words, lang, took = own(rec["audio"], mode)
            out[rec["name"]][mode] = words
            print(ears.line(mode, rec, ears.measure(rec, words), lang, took),
                  flush=True)
    return out


@app.local_entrypoint()
def main(modes: str = MODES, groq: str = GROQ, only: str = "") -> None:
    import json
    import os
    import time
    # `only`: some of these, or others with their minutes ("fr-voice:2.5")
    known = dict(RECORDINGS)
    names = ([(n.partition(":")[0], float(n.partition(":")[2] or known.get(n, 3)))
              for n in only.split(",")] if only else RECORDINGS)
    recs = list(record.starmap([(n, m, groq) for n, m in names]))
    ways = modes.split(",")
    parts = [ways[i::2] for i in range(2) if ways[i::2]]
    jobs = [listen.spawn(recs, part, time.time()) for part in parts]
    for job in jobs:
        for name, heard in job.get().items():
            next(r for r in recs if r["name"] == name)["heard"].update(heard)
    # Made-up recordings and what was heard in them, to look at closely.
    os.makedirs("ears", exist_ok=True)
    for r in recs:
        with open(f"ears/{r['name']}.wav", "wb") as f:
            f.write(r.pop("audio"))
    with open("ears/heard.json", "w") as f:
        json.dump(recs, f)
