#!/usr/bin/env python3
"""The sound of the town videos, synthesised from nothing.

Writes every file in public/sfx/town/: the looping night bed and the six
cues. All of it is sine banks, shaped noise and envelopes computed here;
there are no samples. The seeds are fixed, so a run always writes the same
files.

Set-up (numpy is the only dependency; ffmpeg is needed for --check only):

    python3 -m venv ~/.venvs/town-sound
    ~/.venvs/town-sound/bin/pip install numpy
    ~/.venvs/town-sound/bin/python scripts/soundbed.py                  # write all files
    ~/.venvs/town-sound/bin/python scripts/soundbed.py --only hit,riser
    ~/.venvs/town-sound/bin/python scripts/soundbed.py --check /tmp/town-sound

--check alone writes nothing to public/: it reads every file back from disk
(with --only, those are written first), prints its levels (peak, true
peak, RMS, DC, loudness, energy per band, edges, clicks, and for the bed
the loop seam) and writes a spectrogram and a waveform picture per file
into the folder. Nobody mixes these sounds by ear: the numbers and the
pictures are the review.

Tuning: just intonation on D with A = 440 Hz. The bed is in D minor. The
relief is B flat major with its root below the bed's lowest note, so the
two together are one major seventh chord instead of a minor one. The
sparkle uses five notes that fit both, so every cue can sound over the bed. Levels: the files are mixed against
each other and against a narrator who peaks at -3 dB, so volume 1 is the
intended level of each (see public/sfx/town/README.md).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import wave
from pathlib import Path
from typing import Callable

import numpy as np

SR = 48_000
OUT = Path(__file__).resolve().parents[1] / "public" / "sfx" / "town"
TAU = 2 * np.pi

D4 = 440.0 * 2 / 3
RATIO = {"D": 1.0, "E": 9 / 8, "F": 6 / 5, "G": 4 / 3, "A": 3 / 2, "Bb": 8 / 5, "C": 9 / 5}


def note(name: str) -> float:
    """Frequency of a note such as "F5" or "Bb2", in just intonation on D."""
    letter, octave = name[:-1], int(name[-1])
    if letter == "C":  # octave numbers change at C, the scale starts on D
        octave -= 1
    return D4 * RATIO[letter] * 2.0 ** (octave - 4)


# --- building blocks ---------------------------------------------------------


def clock(seconds: float) -> np.ndarray:
    """Time of every sample, in seconds."""
    return np.arange(round(seconds * SR)) / SR


def gain(decibels: float) -> float:
    return 10.0 ** (decibels / 20)


def rms_db(x: np.ndarray) -> float:
    return 10 * np.log10(max(float(np.mean(x**2)), 1e-20))


def attack(t: np.ndarray, seconds: float) -> np.ndarray:
    """Raised-cosine rise: 0 until t = 0, 1 from `seconds` on."""
    return 0.5 - 0.5 * np.cos(np.pi * np.clip(t / seconds, 0, 1))


def edges(x: np.ndarray, fade_in: float, fade_out: float) -> np.ndarray:
    """Fades both ends, so the first and the last sample are exactly zero."""
    t = clock(x.shape[-1] / SR)
    return x * attack(t, max(fade_in, 1 / SR)) * attack(t[::-1], max(fade_out, 1 / SR))


def pan(mono: np.ndarray, position: float | np.ndarray) -> np.ndarray:
    """Mono to stereo with equal power; -1 is left, 1 is right."""
    angle = (np.asarray(position) + 1) * np.pi / 4
    return np.stack([mono * np.cos(angle), mono * np.sin(angle)])


def shape(x: np.ndarray, curve: Callable[[np.ndarray], np.ndarray]) -> np.ndarray:
    """Zero-phase filter with the gain curve(f); circular, so a loop stays a loop."""
    f = np.fft.rfftfreq(x.shape[-1], 1 / SR)
    return np.fft.irfft(np.fft.rfft(x) * curve(f), x.shape[-1])


def bump(f: np.ndarray, centre: float, octaves: float) -> np.ndarray:
    """A soft band-pass: a Gaussian on a log-frequency axis."""
    return np.exp(-0.5 * (np.log2(np.maximum(f, 1e-6) / centre) / octaves) ** 2)


def sweep(noise: np.ndarray, centre: np.ndarray, octaves: float) -> np.ndarray:
    """Noise through a soft band-pass whose centre (Hz, per sample) moves.

    A bank of narrow bands a sixth of an octave apart, cross-faded by how
    close each is to the centre. The bands are tilted pink, so the level
    stays the same while the centre travels.
    """
    step = 1 / 6
    spectrum = np.fft.rfft(noise)
    f = np.fft.rfftfreq(len(noise), 1 / SR)
    pink = 1 / np.sqrt(np.maximum(f, 20.0))
    position = np.log2(centre)
    out = np.zeros(len(noise))
    for band in np.arange(position.min() - 2.5 * octaves, position.max() + 2.5 * octaves, step):
        weight = np.exp(-0.5 * ((position - band) / octaves) ** 2)
        out += weight * np.fft.irfft(spectrum * pink * bump(f, 2.0**band, step), len(noise))
    return out


def digital_filter(x: np.ndarray, response: Callable[[np.ndarray], np.ndarray], ring: float) -> np.ndarray:
    """Runs a causal digital filter, given as a function of z^-1, in the frequency domain.

    `ring` seconds of padding let the filter ring out instead of wrapping round.
    """
    n = x.shape[-1]
    size = n + round(ring * SR)
    z = np.exp(-1j * TAU * np.fft.rfftfreq(size))
    return np.fft.irfft(np.fft.rfft(x, size) * response(z), size)[..., :n]


def dc_block(x: np.ndarray, cutoff: float = 12.0) -> np.ndarray:
    """One-pole high-pass: takes out the offset a low thump leaves behind."""
    a = np.exp(-TAU * cutoff / SR)
    return digital_filter(x, lambda z: (1 + a) / 2 * (1 - z) / (1 - a * z), 0.5)


def k_weight(x: np.ndarray) -> np.ndarray:
    """The K-weighting of ITU-R BS.1770 (its 48 kHz coefficients)."""

    def response(z: np.ndarray) -> np.ndarray:
        shelf = (1.53512485958697 - 2.69169618940638 * z + 1.19839281085285 * z**2) / (
            1 - 1.69065929318241 * z + 0.73248077421585 * z**2
        )
        high_pass = (1 - 2 * z + z**2) / (1 - 1.99004745483398 * z + 0.99007225036621 * z**2)
        return shelf * high_pass

    return digital_filter(x, response, 1.0)


def small_speaker(x: np.ndarray) -> np.ndarray:
    """Roughly what a phone speaker keeps: a 24 dB per octave high-pass at 280 Hz."""
    w = TAU * 280 / SR
    alpha, c = np.sin(w) / np.sqrt(2), np.cos(w)
    section = lambda z: (1 + c) / 2 * (1 - z) ** 2 / (1 + alpha - 2 * c * z + (1 - alpha) * z**2)  # noqa: E731
    return digital_filter(x, lambda z: section(z) ** 2, 0.5)


def momentary(x: np.ndarray) -> np.ndarray:
    """Momentary loudness in LUFS: 400 ms windows, one every 100 ms."""
    window, hop = round(0.4 * SR), round(0.1 * SR)
    power = k_weight(x) ** 2
    if power.shape[-1] < window:
        power = np.pad(power, ((0, 0), (0, window - power.shape[-1])))
    total = np.concatenate([np.zeros((2, 1)), np.cumsum(power, axis=-1)], axis=-1)
    starts = np.arange(0, power.shape[-1] - window + 1, hop)
    mean = (total[:, starts + window] - total[:, starts]).sum(axis=0) / window
    return -0.691 + 10 * np.log10(np.maximum(mean, 1e-12))


def integrated(x: np.ndarray) -> float:
    """Integrated loudness in LUFS, with the two gates of BS.1770."""
    blocks = momentary(x)
    blocks = blocks[blocks > -70]
    if len(blocks) == 0:
        return float("-inf")
    mean = lambda b: -0.691 + 10 * np.log10(np.mean(10 ** ((b + 0.691) / 10)))  # noqa: E731
    return float(mean(blocks[blocks > mean(blocks) - 10]))


def at_loudness(x: np.ndarray, lufs: float) -> np.ndarray:
    """Scales a cue so that its loudest 400 ms sit at `lufs`."""
    return x * gain(lufs - float(momentary(x).max()))


def chime(
    rs: np.random.RandomState,
    frequency: float,
    ring: float,
    partials: tuple[tuple[float, float, float], ...],
    bloom: float,
    position: float,
) -> np.ndarray:
    """One struck tone in stereo: the strike and a slower, slightly detuned halo.

    `partials` are (ratio, level, share of the ring time). The halo stands in
    for a room: it enters over `bloom` seconds, rings twice as long and is
    different in the two channels.
    """
    t = clock(12 * ring)
    strike = sum(
        level * np.exp(-t / (ring * share)) * np.sin(TAU * frequency * ratio * t)
        for ratio, level, share in partials
        if frequency * ratio < 6000
    )
    out = pan(strike * attack(t, 0.006), position)
    halo = attack(t, bloom) * np.exp(-t / (2 * ring))
    for channel in range(2):
        for _ in range(2):
            detuned = frequency + rs.uniform(-0.8, 0.8)
            out[channel] += 0.12 * halo * np.sin(TAU * detuned * t + rs.uniform(0, TAU))
    return edges(out, 0, 0.05)


def thump(
    t: np.ndarray, low: float, high: float, fall: float, decay: float, turn: float = 0.0, body: tuple[float, float] = (0.4, 0.15)
) -> np.ndarray:
    """A soft low thud: a tone that drops from `high` to `low` Hz and dies away.

    `turn` is its starting phase, `body` the levels of its second and third
    harmonic, which die away two and four times as fast.
    """
    frequency = low + (high - low) * np.exp(-t / fall)
    phase = turn + TAU * (np.cumsum(frequency) - frequency[0]) / SR
    tone = (
        np.sin(phase)
        + body[0] * np.exp(-t / (decay / 2)) * np.sin(2 * phase)
        + body[1] * np.exp(-t / (decay / 4)) * np.sin(3 * phase)
    )
    return attack(t, 0.005) * np.exp(-t / decay) * tone


def puff(rs: np.random.RandomState, t: np.ndarray, centre: float, octaves: float, rise: float, decay: float) -> np.ndarray:
    """A short burst of soft band noise: the felt of a mallet, the skin of a drum."""
    return attack(t, rise) * np.exp(-t / decay) * shape(rs.standard_normal(len(t)), lambda f: bump(f, centre, octaves))


# --- the sounds --------------------------------------------------------------

# Note, level, the cycles per loop its two side voices run slow and fast.
DRONE = (
    ("D2", 0.90, 3, 5),
    ("A2", 0.60, 4, 7),
    ("D3", 0.60, 5, 4),
    ("F3", 0.30, 6, 5),
    ("A3", 0.48, 7, 6),
    ("D4", 0.40, 6, 9),
    ("F4", 0.36, 8, 7),
    ("A4", 0.22, 9, 11),
    ("D5", 0.08, 10, 13),
)
# Each note of the chord leans in and out: (times per loop, where in that
# cycle it starts). Out of step, so the loop has no loud stretch.
LEAN = {"D": (2, 0.5), "A": (3, 0.0), "F": (4, 0.25)}
# A struck tone: (ratio, level, share of the ring time). The last partial is
# the short, out-of-tune "ting" of a struck bar.
BELL = ((1.0, 1.0, 1.0), (2.0, 0.22, 0.5), (3.0, 0.06, 0.3), (2.76, 0.05, 0.08))
BELLS = ("A4", "D5", "F5", "E5", "C5", "A5", "D5", "G5", "F5", "E5")
# The bells that are answered a fifth higher, a moment later.
ANSWERED = {1: "A5", 4: "G5", 6: "A5"}


def bed_night() -> np.ndarray:
    """60 s of night: a D minor drone, a little air, a bell now and then. Loops."""
    length = 60.0
    t = clock(length)
    n = len(t)
    rs = np.random.RandomState(1101)

    # Every tone runs a whole number of cycles in the loop, so the end meets
    # the start. Each note is three voices a few hundredths of a hertz apart:
    # they drift in and out of phase over 5 to 20 s, which is the slow swell.
    # All side voices start against their centre, so the loop point is the
    # low tide and a video opens on a bed that is still rising.
    drone = np.zeros((2, n))
    for name, level, slow, fast in DRONE:
        f = round(note(name) * length) / length
        start = rs.uniform(0, TAU)
        times, turn = LEAN[name[0]]
        lean = level * (1 + 0.2 * np.sin(TAU * (times * t / length + turn)))
        drone += pan(lean * np.sin(TAU * f * t + start), 0)
        drone += pan(0.25 * lean * np.sin(TAU * (f - slow / length) * t + start + np.pi), -0.6)
        drone += pan(0.25 * lean * np.sin(TAU * (f + fast / length) * t + start + np.pi), 0.6)

    # Air: noise around 2 kHz with nothing left above 6 kHz, in slow gusts.
    gust = np.exp(
        0.3
        * (
            np.sin(TAU * 3 * t / length + 1.0)
            + 0.6 * np.sin(TAU * 5 * t / length + 4.1)
            + 0.4 * np.sin(TAU * 8 * t / length + 2.2)
        )
    )
    band = lambda f: bump(f, 2200, 0.8) / np.sqrt(1 + (f / 5500) ** 8)  # noqa: E731
    air = gust * np.stack([shape(rs.standard_normal(n), band) for _ in range(2)])

    # Bells: one every 6 s or so, never on a grid; tails wrap round the loop.
    bells = np.zeros((2, n))

    def ring_at(seconds: float, name: str, level: float) -> None:
        f = note(name)
        tone = chime(rs, f, 1.3 * (440 / f) ** 0.6, BELL, 0.25, rs.uniform(-0.5, 0.5))
        where = (round(seconds * SR) + np.arange(tone.shape[-1])) % n
        bells[:, where] += level * (587 / f) ** 0.35 * tone

    for i, name in enumerate(BELLS):
        when = 3.4 + 6.0 * i + rs.uniform(-1.4, 1.4)
        level = gain(rs.uniform(-2.5, 1.0))
        ring_at(when, name, level)
        if i in ANSWERED:
            ring_at(when + rs.uniform(0.3, 0.45), ANSWERED[i], 0.55 * level)

    mix = drone * gain(-30.5 - rms_db(drone)) + air * gain(-49 - rms_db(air)) + 0.04 * bells
    mix -= mix.mean(axis=-1, keepdims=True)
    return mix * gain(-30 - rms_db(mix))


# Every tone of the tension sits this many hertz above the bed's own notes:
# too little to hear as out of tune, but the two then beat slowly against
# each other instead of cancelling for the whole cue.
ABOVE_BED = 0.1
# Note, level, the cents its twin drifts sharp, when it starts to grow (share of the length).
CLUSTER = (
    ("A3", 0.40, 45, 0.00),
    ("D4", 0.46, 40, 0.05),
    ("F4", 0.50, 35, 0.12),
    ("A4", 0.46, 30, 0.22),
    ("D5", 0.34, 26, 0.34),
    ("F5", 0.22, 22, 0.46),
)


def tension() -> np.ndarray:
    """12 s of rising unease: a chord that swells and sours, with a faint heartbeat."""
    t = clock(12.0)
    u = t / 12.0
    n = len(t)
    rs = np.random.RandomState(1202)

    # The anchor is the bed's own low notes. Each is a voice on either side;
    # they start a quarter turn apart and meet at the end, so the low end
    # gathers in the middle as it grows.
    held = np.zeros((2, n))
    for name, level in (("D2", 0.30), ("A2", 0.28), ("D3", 0.34)):
        f = note(name) + ABOVE_BED
        start = rs.uniform(0, TAU)
        for side in (-1, 1):
            apart = side * 0.25 * np.pi * (1 - u)
            held += pan(level * np.sin(TAU * f * t + start + apart), 0.4 * side)

    # The cluster: each note is a steady voice and a twin that drifts sharp,
    # so the pair beats faster and faster (6 to 9 times a second at the end).
    # All of it is there from the start, quietly, and grows from the bottom up.
    for name, level, cents, grows in CLUSTER:
        f = note(name) + ABOVE_BED
        opening = 0.4 + 0.6 * np.clip((u - grows) / (1 - grows), 0, 1) ** 1.3
        drifting = TAU * np.cumsum(f * 2 ** (cents * u**1.5 / 1200)) / SR
        for phase, share, position in ((TAU * f * t, 1.0, -0.3), (drifting, 0.55, 0.3)):
            phase = phase + rs.uniform(0, TAU)
            voice = np.sin(phase) + 0.2 * np.sin(2 * phase) + 0.06 * np.sin(3 * phase)
            held += pan(share * level * opening * voice, position)

    # Breath: low noise that opens from 300 to 900 Hz.
    breath = np.stack([sweep(rs.standard_normal(n), 300 * 3**u, 0.7) for _ in range(2)])
    held += u**1.5 * breath * gain(-13 + rms_db(held) - rms_db(breath))
    held *= 0.3 + 0.7 * u**1.3

    # Heartbeat, once a second, always a little above the swell around it.
    # The skin is what a small speaker plays of it.
    beat = clock(0.6)
    skin = puff(rs, beat, 300, 0.8, 0.004, 0.045)
    skin *= 0.3 / np.abs(skin).max()
    lub = thump(beat, 50, 90, 0.02, 0.09) + skin
    dub = 0.6 * (thump(beat, 58, 100, 0.02, 0.07) + skin)
    heart = np.zeros(n)
    for second in range(1, 12):
        around = held[:, (2 * second - 1) * SR // 2 : (2 * second + 1) * SR // 2]
        strength = 2.2 * np.sqrt(2 * np.mean(around**2))
        for offset, sound in ((0.0, lub), (0.28, dub)):
            start = round((second + offset) * SR)
            heart[start : start + len(sound)] += strength * sound

    out = edges(dc_block(held + pan(heart, 0)), 1.0, 0.08)
    return at_loudness(out, -26)


def riser() -> np.ndarray:
    """2 s rise into a hard stop: a noise band and a tone that climb together."""
    t = clock(2.0)
    u = t / 2.0
    n = len(t)
    rs = np.random.RandomState(1303)

    centre = 250 * (1800 / 250) ** (u**1.1)
    shared = sweep(rs.standard_normal(n), centre, 0.55)
    wind = np.stack([0.8 * shared + 0.6 * sweep(rs.standard_normal(n), centre, 0.55) for _ in range(2)])

    # Three voices glide two octaves from C3 up to C5. They are 2.5 cents
    # apart and meet in phase at the top, so the tone gathers as it arrives.
    glide = TAU * np.cumsum(note("C3") * 4 ** (u**1.25)) / SR
    tone = np.zeros((2, n))
    for cents, position in ((-2.5, -0.5), (0, 0), (2.5, 0.5)):
        phase = glide[-1] + (glide - glide[-1]) * 2 ** (cents / 1200)
        tone += pan(np.sin(phase) + 0.35 * np.sin(2 * phase) + 0.15 * np.sin(3 * phase), position)

    # The level climbs 24 dB at an even pace and is cut in 5 ms.
    last = slice(-SR // 4, None)
    out = wind + tone * gain(-5 + rms_db(wind[:, last]) - rms_db(tone[:, last]))
    out *= attack(t, 0.2) * gain(-24 * (1 - u))
    return at_loudness(edges(out, 0, 0.005), -22.5)


def hit() -> np.ndarray:
    """A deep soft impact: three thumps an octave apart, a felt thud, a short room."""
    t = clock(2.0)
    rs = np.random.RandomState(1404)
    first, quarter = SR // 20, SR // 4

    # The lowest thump is the depth. A phone plays none of it: what it plays
    # is the two upper thumps, with more of their harmonics, and the room.
    body = (
        0.75 * thump(t, note("A1"), 115, 0.035, 0.28)
        + 0.8 * thump(t, note("A2"), 200, 0.03, 0.18, np.pi / 2, (0.7, 0.35))
        + 0.6 * thump(t, note("A3"), 330, 0.025, 0.22, np.pi / 3, (0.6, 0.3))
    )
    felt = puff(rs, t, 300, 0.9, 0.008, 0.08)
    body += felt * gain(-10 + rms_db(body[:first]) - rms_db(felt[:first]))
    out = pan(body, 0)
    room = np.stack([puff(rs, t, 450, 1.1, 0.04, 0.4) for _ in range(2)])
    out += room * gain(-6 + rms_db(out[:, :quarter]) - rms_db(room[:, :quarter]))
    out = edges(dc_block(out), 0, 0.25)
    # Set by its peak, not its loudness: it is the one cue that could clip a mix.
    return out * gain(-8) / np.abs(out).max()


# Five notes that fit the bed's D minor and the relief's B flat major, climbing.
SPARKLE = ("C6", "F6", "D6", "A6", "G6", "C7", "A6", "D7", "F7", "C7", "A7")
PING = ((1.0, 1.0, 1.0), (2.0, 0.12, 0.5))


def sparkle() -> np.ndarray:
    """1.5 s of gentle high pings that climb, thin out and fade."""
    n = round(1.5 * SR)
    rs = np.random.RandomState(1505)
    out = np.zeros((2, n))
    for i, name in enumerate(SPARKLE):
        share = i / (len(SPARKLE) - 1)
        f = note(name)
        tone = chime(rs, f, 0.12 * (1408 / f) ** 0.5, PING, 0.04, rs.uniform(-0.7, 0.7))
        start = round(SR * (1.05 * share**1.25 + (i > 0) * rs.uniform(-0.012, 0.012)))
        tone = tone[:, : n - start]
        out[:, start : start + tone.shape[-1]] += gain(-9 * share) * (1408 / f) ** 0.5 * tone
    return at_loudness(edges(out, 0, 0.15), -25)


def whoosh_soft() -> np.ndarray:
    """0.4 s airy pass from left to right; loudest at 0.2 s."""
    t = clock(0.4)
    u = t / 0.4
    n = len(t)
    rs = np.random.RandomState(1606)

    centre = 900 * (2400 / 900) ** np.sin(np.pi * u**0.8)
    moving = pan(sweep(rs.standard_normal(n), centre, 0.75), -0.4 + 0.8 * u)
    wide = np.stack([sweep(rs.standard_normal(n), centre, 0.75) for _ in range(2)])
    out = np.sin(np.pi * u) ** 2 * (moving + 0.5 * wide)
    return at_loudness(edges(out, 0.005, 0.005), -25)


# Note, level, seconds it enters after the first.
RELIEF = (
    ("Bb1", 0.35, 0.00),
    ("F2", 0.28, 0.05),
    ("Bb2", 0.50, 0.10),
    ("D3", 0.40, 0.18),
    ("F3", 0.50, 0.26),
    ("Bb3", 0.60, 0.36),
    ("D4", 0.70, 0.48),
    ("F4", 0.70, 0.60),
    ("Bb4", 0.60, 0.74),
    ("D5", 0.40, 0.90),
    ("F5", 0.20, 1.05),
)


def relief() -> np.ndarray:
    """4 s warm pad swell: a pure B flat major chord that opens from the bottom up."""
    t = clock(4.0)
    rs = np.random.RandomState(1707)
    out = np.zeros((2, len(t)))
    for name, level, late in RELIEF:
        f = note(name)
        start = rs.uniform(0, TAU)
        # Three voices a tenth of a hertz apart that come into phase at the top of the swell.
        for detune, position in ((-0.11, -0.7), (0.0, 0.0), (0.14, 0.7)):
            for k, share in ((1, 1.0), (2, 0.3), (3, 0.12), (4, 0.05)):
                swell = attack(t - late - 0.25 * (k - 1), 1.6) * (1 - attack(t - 2.0, 2.0))
                phase = TAU * k * ((f + detune) * t - detune * 1.9) + k * start
                out += pan(level * share * swell * np.sin(phase), position)
    return at_loudness(edges(out, 0, 0.05), -24.5)


SOUNDS: dict[str, Callable[[], np.ndarray]] = {
    "bed-night": bed_night,
    "tension": tension,
    "riser": riser,
    "hit": hit,
    "sparkle": sparkle,
    "whoosh-soft": whoosh_soft,
    "relief": relief,
}

# --- files -------------------------------------------------------------------


def write(path: Path, x: np.ndarray, seed: int) -> None:
    """16-bit stereo WAV with triangular dither (none on digital silence, so edges stay zero)."""
    if x.shape[0] != 2 or np.abs(x).max() >= gain(-3):
        raise ValueError(f"{path.name}: not stereo, or peak above -3 dB")
    rs = np.random.RandomState(seed)
    dither = np.where(x != 0, rs.random_sample(x.shape) - rs.random_sample(x.shape), 0)
    samples = np.round(x * 32768 + dither).astype("<i2")
    with wave.open(str(path), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(SR)
        f.writeframes(samples.T.tobytes())


def read(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as f:
        if (f.getnchannels(), f.getsampwidth(), f.getframerate()) != (2, 2, SR):
            raise ValueError(f"{path.name}: not 48 kHz 16-bit stereo")
        samples = np.frombuffer(f.readframes(f.getnframes()), dtype="<i2")
    return samples.reshape(-1, 2).T / 32768


# --- checks ------------------------------------------------------------------

BANDS = ((0, 120), (120, 300), (300, 1000), (1000, 6000), (6000, SR / 2))


def true_peak(x: np.ndarray) -> float:
    """Peak of the signal between the samples too (4x oversampled), in dB."""
    n = x.shape[-1]
    return 20 * np.log10(np.abs(np.fft.irfft(np.fft.rfft(x), 4 * n)).max() * 4 + 1e-12)


def band_levels(x: np.ndarray) -> list[float]:
    """RMS in dB of each of BANDS, both channels together."""
    power = (np.abs(np.fft.rfft(x)) ** 2).sum(axis=0)
    power[1:] *= 2
    f = np.fft.rfftfreq(x.shape[-1], 1 / SR)
    total = 2 * x.shape[-1] ** 2
    return [10 * np.log10(power[(f >= low) & (f < high)].sum() / total + 1e-20) for low, high in BANDS]


def click(x: np.ndarray, loops: bool) -> float:
    """How far the sharpest sample-to-sample jolt stands out from the 20 ms around it.

    A click is one jolt far above its surroundings: over 20. Soft attacks stay under 10.
    """
    if loops:
        x = np.concatenate([x[:, -SR:], x[:, :SR]], axis=-1)
    jolt = np.abs(np.diff(x, n=2, axis=-1)).max(axis=0)
    window = round(0.02 * SR)
    total = np.concatenate([[0.0], np.cumsum(jolt**2)])
    around = np.sqrt((total[window:] - total[:-window]) / window)
    centre = jolt[window // 2 : window // 2 + len(around)]
    return float((centre / (around + 4 / 32768)).max())


def ffmpeg(*args: str) -> str:
    return subprocess.run(["ffmpeg", "-hide_banner", "-nostats", *args], capture_output=True, text=True, check=True).stderr


def pictures(path: Path, folder: Path, peak: float) -> None:
    """A spectrogram and a waveform (raised to full height, so quiet files show)."""
    spectrum = "showspectrumpic=s=1400x640:legend=1:fscale=log:scale=log:drange=96:color=magma"
    ffmpeg("-y", "-i", str(path), "-lavfi", spectrum, str(folder / f"{path.stem}-spectrum.png"))
    wave_form = f"volume={-1 - peak:.1f}dB,showwavespic=s=1400x360:split_channels=1:colors=0xffc36b"
    ffmpeg("-y", "-i", str(path), "-lavfi", wave_form, str(folder / f"{path.stem}-wave.png"))


def check(folder: Path) -> None:
    """Measures every file on disk; `phone` is the loudness a small speaker keeps."""
    folder.mkdir(parents=True, exist_ok=True)
    print(
        f"{'file':12} {'s':>5} {'peak':>6} {'true':>6} {'rms':>6} {'LUFS':>6} {'M max':>6} {'phone':>6} {'mono':>5} {'DC':>5}"
        f" {'<120':>6} {'-300':>6} {'-1k':>6} {'-6k':>6} {'>6k':>6} {'ends':>7} {'click':>5}"
    )
    for name in SOUNDS:
        path = OUT / f"{name}.wav"
        x = read(path)
        loops = name == "bed-night"
        peak = 20 * np.log10(np.abs(x).max())
        loudness = integrated if loops else lambda y: float(momentary(y).max())
        mono = rms_db(np.stack([x.mean(axis=0)] * 2)) - rms_db(x)
        ends = f"{round(np.abs(x[:, 0]).max() * 32768):d}/{round(np.abs(x[:, -1]).max() * 32768):d}"
        print(
            f"{name:12} {x.shape[-1] / SR:5.2f} {peak:6.1f} {true_peak(x):6.1f} {rms_db(x):6.1f} {integrated(x):6.1f}"
            f" {momentary(x).max():6.1f} {loudness(small_speaker(x)):6.1f} {mono:5.1f}"
            f" {20 * np.log10(np.abs(x.mean(axis=-1)).max() + 1e-12):5.0f} "
            + " ".join(f"{level:6.1f}" for level in band_levels(x))
            + f" {ends:>7} {click(x, loops):5.1f}"
        )
        detect = ffmpeg("-i", str(path), "-af", "volumedetect", "-f", "null", "-")
        mean, most = (re.search(rf"{key}: (\S+) dB", detect).group(1) for key in ("mean_volume", "max_volume"))
        norm = json.loads(re.search(r"\{[^{}]*\}", ffmpeg("-i", str(path), "-af", "loudnorm=print_format=json", "-f", "null", "-")).group(0))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
        print(f"{'':12} ffmpeg: mean {mean} dB, max {most} dB, I {norm['input_i']} LUFS, true peak {norm['input_tp']} dB; sha256 {digest}")
        pictures(path, folder, peak)
        if loops:
            seam(x, folder)


def seam(x: np.ndarray, folder: Path) -> None:
    """The loop point of the bed: the jump across it, the level through the loop, a picture."""
    step = np.abs(np.diff(x, axis=-1))
    across = np.abs(x[:, 0] - x[:, -1])
    print(f"{'':12} loop seam: jump {across.max() * 32768:.0f} LSB; a usual step is {np.median(step) * 32768:.0f}, the largest {step.max() * 32768:.0f}")
    levels = [rms_db(x[:, start : start + 3 * SR]) for start in range(0, x.shape[-1], 3 * SR)]
    print(f"{'':12} rms per 3 s: " + " ".join(f"{level:.0f}" for level in levels))
    joined = folder / "bed-night-seam.wav"
    write(joined, np.concatenate([x[:, -2 * SR :], x[:, : 2 * SR]], axis=-1), 0)
    pictures(joined, folder, 20 * np.log10(np.abs(x).max()))
    joined.unlink()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", help="comma-separated names, for example hit,riser")
    parser.add_argument("--check", type=Path, metavar="DIR", help="measure the files on disk and write pictures to DIR")
    args = parser.parse_args()

    only = args.only.split(",") if args.only else [] if args.check else list(SOUNDS)
    if unknown := set(only) - set(SOUNDS):
        parser.error(f"no such sound: {', '.join(sorted(unknown))}")
    OUT.mkdir(parents=True, exist_ok=True)
    for seed, name in enumerate(SOUNDS):
        if name in only:
            write(OUT / f"{name}.wav", SOUNDS[name](), 9000 + seed)
            print(f"wrote {OUT / name}.wav")
    if args.check:
        check(args.check)


if __name__ == "__main__":
    main()
