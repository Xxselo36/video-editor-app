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
FLEURS = ("de_de", "en_us", "tr_tr", "es_419")
VOICES = ("de/de_DE/thorsten/medium/de_DE-thorsten-medium",
          "en/en_US/ryan/medium/en_US-ryan-medium")
RECORDINGS = (("de-people", 5.0), ("en-people", 5.0), ("de-commands", 5.0),
              ("en-commands", 5.0), ("de-noise", 3.0), ("tr-people", 3.0),
              ("es-people", 3.0))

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
    fetch += [f"curl -fsSL -o /data/{code}.dev.tsv {at}/dev.tsv",
              f"curl -fsSL -o /data/{code}.dev.tar.gz {at}/audio/dev.tar.gz"]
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
def record(name: str, minutes: float) -> dict:
    """The recording, and what Groq hears in it."""
    import os
    import sys
    from pathlib import Path
    sys.path[:0] = [SCRIPTS, "/app"]
    os.environ["CLEO_GROQ_DEBUG"] = "1"     # does a word have a probability?
    import ears_compare as ears
    rec = ears.recording(Path("/data"), name, minutes)
    try:
        rec["groq"], lang, took = ears.groq(rec)
        print(ears.line("groq", rec, ears.measure(rec, rec["groq"]), lang, took),
              flush=True)
    except Exception as e:      # (its text may name the account)
        rec["groq"] = None
        print(f"{name}: groq failed ({type(e).__name__})", flush=True)
    # (it goes by way of the machine that runs this, which has no numpy)
    rec["audio"] = ears.wav_bytes(rec["audio"])
    return rec


def _listen(recs: list[dict], modes: list[str], sent: float, gpu: str,
            together: int = 0) -> None:
    import sys
    import time
    from concurrent.futures import ThreadPoolExecutor
    start = time.time() - sent
    sys.path[:0] = [SCRIPTS, "/app"]
    import ears_compare as ears
    recs = [{**r, "audio": ears._wav(r["audio"])} for r in recs]
    own = ears.Own("/model", "cuda", "float16" if gpu != "T4" else "int8_float16",
                   workers=max(1, together))
    print(f"{gpu}: container after {start:.1f} s, model after "
          f"{own.load_s:.1f} s more", flush=True)
    own(recs[0]["audio"][:16_000 * 20], "seq")      # (the first one is slower)
    for mode in modes:
        for rec in recs:
            words, lang, took = own(rec["audio"], mode)
            print(ears.line(f"{gpu} {mode}", rec, ears.measure(rec, words),
                            lang, took), flush=True)
            if rec["groq"]:
                print("     beside groq:", ears.beside(rec["groq"], words),
                      flush=True)
    if together:
        mode, n = modes[-1], 2 * together
        for at_once in (1, together):
            t = time.monotonic()
            with ThreadPoolExecutor(at_once) as pool:
                list(pool.map(lambda i: own(recs[i % len(recs)]["audio"], mode),
                              range(n)))
            took = time.monotonic() - t
            minutes = sum(recs[i % len(recs)]["minutes"] for i in range(n))
            print(f"{gpu} {mode}: {n} recordings, {at_once} at a time: "
                  f"{minutes * 60 / took:.0f}x", flush=True)


@app.function(image=listener, gpu="A10", cpu=4.0, memory=16384, timeout=1500)
def listen_a10(recs: list[dict], modes: list[str], sent: float) -> None:
    _listen(recs, modes, sent, "A10", together=2)


@app.function(image=listener, gpu="L4", cpu=4.0, memory=16384, timeout=1500)
def listen_l4(recs: list[dict], modes: list[str], sent: float) -> None:
    _listen(recs, modes, sent, "L4")


@app.function(image=listener, gpu="T4", cpu=4.0, memory=16384, timeout=1500)
def listen_t4(recs: list[dict], modes: list[str], sent: float) -> None:
    _listen(recs, modes, sent, "T4")


@app.local_entrypoint()
def main() -> None:
    import time
    recs = list(record.starmap(RECORDINGS))
    few = [r for r in recs if r["name"] in ("de-people", "en-commands")]
    now = time.time()
    jobs = [listen_a10.spawn(recs, ["seq", "seqhot", "batch16", "batch8"], now),
            listen_l4.spawn(few, ["seqhot", "batch8"], now),
            listen_t4.spawn(few, ["batch8"], now)]
    for job in jobs:
        job.get()
