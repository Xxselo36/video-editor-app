"""What do our accounts at Groq and Anthropic allow? Read from their own
answers: every reply names the account's limits, and a refusal says which
one it hit.

    python .github/scripts/provider_limits.py [--burst 40]

Runs on Modal, where the keys are (llm_compare_modal.py, `--steps limits`):
Actions → "Compare AI models". The log is public: it holds numbers only,
never a message (Groq's name the account). `--burst` sends that many
one-second recordings at once: more than the limit per minute allows are
refused, and the refusal says the limit. Costs about a cent.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import urllib.error
import urllib.request
import uuid
import wave
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

GROQ_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
GROQ_MODEL = "whisper-large-v3"        # backend/whisper_groq.py
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_MODELS = ("claude-sonnet-5-6", "claude-haiku-5-5")  # backend/llm.py
AGENT = "Mozilla/5.0 (compatible; limits-check/1.0)"

# "… on requests per minute (RPM): Limit 20, Used 20, Requested 1. …"
_LIMIT = re.compile(r"\((RPM|RPD|ASH|ASD|TPM|TPD)\): Limit ([\d,.]+), "
                    r"Used ~?([\d,.]+), Requested ~?([\d,.]+)")
_TIER = re.compile(r"service tier `?(\w+)`?")


def _ask(req: urllib.request.Request) -> tuple[int, dict[str, str], str]:
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, ""
    except urllib.error.HTTPError as e:
        return (e.code, {k.lower(): v for k, v in e.headers.items()},
                e.read(4000).decode("utf-8", "replace"))


def silence(seconds: float = 1.0) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16_000)
        w.writeframes(b"\0\0" * int(16_000 * seconds))
    return out.getvalue()


def groq_request(key: str, audio: bytes) -> urllib.request.Request:
    edge = uuid.uuid4().hex
    body = (f"--{edge}\r\nContent-Disposition: form-data; name=\"model\"\r\n"
            f"\r\n{GROQ_MODEL}\r\n--{edge}\r\nContent-Disposition: form-data; "
            "name=\"file\"; filename=\"a.wav\"\r\nContent-Type: audio/wav\r\n"
            "\r\n").encode() + audio + f"\r\n--{edge}--\r\n".encode()
    return urllib.request.Request(GROQ_URL, data=body, headers={
        "Authorization": f"Bearer {key}", "User-Agent": AGENT,
        "Content-Type": f"multipart/form-data; boundary={edge}"})


def limits_of(headers: dict[str, str]) -> str:
    """The limits a reply's headers name, sorted: names and numbers."""
    return " ".join(f"{k.split('ratelimit-')[1]}={v}"
                    for k, v in sorted(headers.items())
                    if "ratelimit-" in k and re.fullmatch(r"[\d.]+[a-z\d.]*", v))


def refusal(body: str) -> str:
    """Which limit a refusal names, without its other words."""
    m, tier = _LIMIT.search(body), _TIER.search(body)
    return ((f"{m[1]} limit {m[2]} used {m[3]}" if m else "no limit named")
            + (f" tier {tier[1]}" if tier else ""))


def groq(burst: int) -> None:
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        print("groq | no key", flush=True)
        return
    audio = silence()
    status, headers, body = _ask(groq_request(key, audio))
    print(f"groq {GROQ_MODEL} | one request: {status} | {limits_of(headers)}"
          + (f" | {refusal(body)}" if body else ""), flush=True)
    if burst <= 0:
        return
    with ThreadPoolExecutor(max_workers=burst) as pool:
        answers = list(pool.map(
            lambda _i: _ask(groq_request(key, audio)), range(burst)))
    ends = Counter(s for s, _h, _b in answers)
    print(f"groq {GROQ_MODEL} | {burst} at once: "
          + ", ".join(f"{n} x {s}" for s, n in sorted(ends.items())), flush=True)
    for said, n in Counter(refusal(b) for s, _h, b in answers
                           if s == 429).most_common(5):
        print(f"groq {GROQ_MODEL} | refused {n}: {said}", flush=True)


def anthropic() -> None:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        print("anthropic | no key", flush=True)
        return
    for model in ANTHROPIC_MODELS:
        status, headers, _body = _ask(urllib.request.Request(
            ANTHROPIC_URL, data=json.dumps({
                "model": model, "max_tokens": 16,
                "messages": [{"role": "user", "content": "Hi"}]}).encode(),
            headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                     "User-Agent": AGENT, "Content-Type": "application/json"}))
        named = {k: v for k, v in headers.items() if k.endswith("-limit")}
        print(f"anthropic {model} | {status} | {limits_of(named)}", flush=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--burst", type=int, default=40)
    args = ap.parse_args(argv)
    groq(args.burst)
    anthropic()
    return 0


if __name__ == "__main__":
    sys.exit(main())
