"""
Audio-Analyse v2.0: Speech-to-Text, Stille-Erkennung und Beat Detection.

Features:
- Whisper Transkription für Untertitel
- Stille-Erkennung für automatische Cuts
- Beat Detection für Musik-Sync
- Audio-Waveform Extraktion
"""

import os
import tempfile
from pathlib import Path
from dataclasses import dataclass
from typing import Optional

import numpy as np
# faster_whisper is imported lazily (AudioAnalyzer.whisper_model): the
# web backend transcribes via Groq and must not load ctranslate2 & co.
from moviepy.editor import VideoFileClip, AudioFileClip
from scipy.io import wavfile
from scipy import signal


# Example sentences that make Whisper transcribe filled pauses instead of
# silently dropping them (see AudioAnalyzer.transcribe). The English one
# avoids 'um' on purpose — it is a real German word. Shared with
# hallucination_detection.find_prompt_leak_cuts.
DISFLUENT_EN = "Uh, so, uhm, I have, hmm, like an idea."
DISFLUENT_DE = "Ähm, also, äh, ich hab da, hm, so eine Idee."


def _disfluent_prompt_enabled() -> bool:
    return os.environ.get("CLEO_DISFLUENT_PROMPT", "1").strip().lower() not in (
        "0", "false", "no", "off",
    )


class TranscriptionUnavailableError(ConnectionError):
    """No transcription backend may run: Groq isn't usable and local
    Whisper is switched off (CLEO_LOCAL_WHISPER). A ConnectionError (an
    OSError) on purpose — the web backend counts OSErrors as its own
    infrastructure failures and gives the minutes back."""


def _local_whisper_allowed() -> bool:
    """May we transcribe with local faster-whisper?

    CLEO_LOCAL_WHISPER=1/0; unset = only when GROQ_API_KEY isn't set
    (desktop app, dev). On the web server a Groq outage or rate limit
    must fail the job instead of loading a ~1.5 GB 'medium' model per
    job on the API box — exactly under peak load.
    """
    v = os.environ.get("CLEO_LOCAL_WHISPER", "").strip().lower()
    if v in ("1", "true", "yes", "on"):
        return True
    if v in ("0", "false", "no", "off"):
        return False
    return not os.environ.get("GROQ_API_KEY")


@dataclass
class Subtitle:
    """Ein Untertitel-Segment."""
    start: float
    end: float
    text: str


@dataclass
class SpeechSegment:
    """Ein Sprach-Segment (wo jemand spricht)."""
    start: float
    end: float
    has_speech: bool


@dataclass
class Beat:
    """Ein erkannter Beat."""
    time: float
    strength: float  # 0-1, wie stark der Beat ist


# ── Silence threshold ────────────────────────────────────────────────
# detect_silence() reads the audio in 100 ms RMS frames (50 ms hop),
# normalised to the file's loudest sample. The styles' silence_threshold
# values (0.02-0.035, i.e. -34 to -29 dB re that peak) assume that the
# loudest moment is speech. Two kinds of recording break that:
#   * one loud transient (a clap, a door, a knock on the mic) sets the
#     peak: all the speech sits far below it, so soft speech - or all of
#     it - falls under the threshold and is cut as silence;
#   * broadband noise (hiss, fan, room) louder than the threshold reads
#     as speech, so no pause is ever found.
# silence_threshold_for() therefore places the style threshold relative
# to the loudest sample of the speech (estimated so that transients don't
# count) and keeps it clear of the noise floor. On a recording whose peak
# is speech and whose pauses' noise sits more than NOISE_MARGIN_DB under
# the threshold it returns the style threshold unchanged: such a
# recording cuts exactly as before.

# The analysis frame (the hop is half of it), as detect_silence always used.
SILENCE_WINDOW_S = 0.1
# The speech's own peak: the highest level the audio's sample peak holds
# through SPEECH_PEAK_HOLD_S - every SPEECH_PEAK_BLOCK_S block of such a
# stretch reaches it - plus SPEECH_PEAK_GAP_DB. The blocks are the
# estimate's own grid, so it doesn't matter where on the frames' 50 ms
# hop a transient falls. Claps over quiet speech, at every onset across a
# hop: a burst decaying with an 8 ms time constant up to 30 dB over the
# speech (15 ms: up to 20 dB), or followed by a room tail 18 dB under its
# peak (RT60 0.4 s) up to 20 dB over the speech, leave the estimate where
# the speech alone puts it; longer, louder ones still lift it (a 15 ms
# burst 30 dB over the speech: by 9 dB; a dry door slam 20-30 dB over
# quiet speech that decays in 20-40 ms: by 5-19 dB - after one 29 dB
# over the speech 'tight' still cuts 3 (30 ms) to 10 (40 ms) of 13 words,
# where it cut nearly all before). On clean speech the loudest
# sample lies 0.2-4.8 dB over the held peak (100 recordings of the tests'
# synthetic voice 0.2-1.7, 8 of synthetic speech with stressed and
# unstressed words 0.4-0.9, docs/raw.mp4 1.7, 20 espeak-ng recordings
# 2.0-4.8). The gap is the low end: after a transient the threshold
# rather moves a little too far down (keeps a little more) than not far
# enough. A 100 ms hold resists longer tails, but it lies 0.9-8.3 dB under
# clean speech: a tolerance wide enough for that leaves claps 8-16 dB
# over the speech only partly corrected. A 10 ms block holds a pitch
# period of a voice down to 100 Hz: 5 ms blocks lie up to 8.8 dB under
# clean speech, and with 20 ms blocks (3 per hold) a clap 30 dB over the
# speech lifts the estimate by 9 dB.
SPEECH_PEAK_BLOCK_S = 0.01
SPEECH_PEAK_HOLD_S = 0.06
SPEECH_PEAK_GAP_DB = 0.2
# When the speech's peak lies less than this far under the file's peak,
# the peak counts as speech and the style threshold stays exactly as it
# is (clean speech: at most 4.6 dB under, 1.5 dB on docs/raw.mp4). From
# twice as far on, the threshold moves down with the speech's peak dB for
# dB - as if the transient weren't there; in between it ramps linearly,
# so nearly equal files get nearly equal thresholds. It never moves up.
PEAK_TOLERANCE_DB = 5.0
# The noise floor: the 10th percentile of the frames' RMS (the pauses).
NOISE_FLOOR_PERCENTILE = 10
# There is speech to place the threshold by when the held peak stands at
# least SPEECH_OVER_FLOOR_DB over the noise floor; only then does it move
# down - if the held peak lies no more than SPEECH_PEAK_MIN_DB under the
# file's peak - or up to the noise guard. Noise holds its peak 10-11 dB
# over its own floor (steady white, pink or brown), 14-16 dB when it
# wanders by +-3 dB, 18-21 dB by +-6 dB; a music bed without rests 10 dB.
# Speech holds 21 dB and more over noise 24 dB under its peak (17-20 dB
# over noise 20 dB under: mostly no move, as before). Over digital
# silence, a lone clap's tail is all that holds: 45-55 dB under its peak
# (an 8 ms decay). So a file of steady noise and clicks alone, of music without
# rests, or of digital silence around one clap keeps the style
# threshold: the clicks don't turn into speech, and noise that reads as
# speech stays speech, as it always did. A file in which Whisper heard
# nothing (transcribe() ran: no segment with a word or text) has no
# speech either and keeps the style threshold as is: one sharp sound over
# quiet room tone (a door slam that holds 7-12 dB under its peak, the room
# 36-38 dB under it) moved the threshold 5-12 dB down into the room tone,
# and the web analysis kept all 12 s of such an upload with 'tight'
# where it kept 0.45 s before. A phantom phrase Whisper hears in such an
# upload ("Thank you.") still lets the threshold move down: 'tight' and
# 'No cuts' keep all 12 s (before: 0.45 s and 0.7-9.2 s). Keeping the
# style threshold outside the words would undo that, but it cut the
# words Whisper missed at the start or end of quiet speech after a clap
# (1-2 of 13 words by 0.10-0.46 s; now none).
SPEECH_OVER_FLOOR_DB = 20.0
SPEECH_PEAK_MIN_DB = -40.0
# The threshold stays at least this far above the noise floor, so that
# neither a lowered threshold nor a style threshold under the noise lets
# steady noise (its 100 ms RMS varies by about 1 dB) read as speech ...
NOISE_MARGIN_DB = 4.0
# ... when the floor is made of pauses: at least FLOOR_PAUSE_SHARE of the
# frames within NOISE_MARGIN_DB of it lie in stretches of FLOOR_PAUSE_S
# or more (the shortest pause any style cuts). In speech without real
# pauses the quietest frames are short dips between words; a threshold
# above them would cut soft speech, so there the floor is not used.
FLOOR_PAUSE_S = 0.3
FLOOR_PAUSE_SHARE = 0.5
# The guard is for the pauses between words in a noisy recording, where
# the noise used to read as speech: it applies only in the gaps between
# the words Whisper transcribed (guard_frames, speech_frames). Inside a
# word the threshold is the one before the guard raised it: an unstressed
# word 10-16 dB under the stressed ones lies near the floor of noise
# 24-28 dB under the speech's peak, and the guard alone cut 3 to 9 of 25
# words, most of them whole, in the fast style. Before the first word,
# after the last one and in a file without transcribed words it doesn't
# apply: music or ambience there reads as it always did - unless a sharp
# sound has moved the threshold itself down (a held peak 20 dB over the
# floor, above). Without any transcript (transcribe() never ran: the
# desktop styles without subtitles) nothing tells such a sound from
# speech: one door slam over room tone 38 dB under it, and nothing else,
# lets the room tone read as speech (12 of 12 s kept, before: 0.1 s). Applied
# everywhere, it made silence of all but the loudest moments (through the
# web analysis, Whisper mocked: a talking clip whose music bed plays on
# for 16 s after the last word kept 11.8 of 30 s with 'No cuts' and
# 10.3 s with 'tight', against 30 and 28.3 s before; fan noise with one
# bang kept 0.75 of 20 s, ambience with a car passing 2.55 s, chords with
# a 14 dB softer intro 12.35 s, against 20 s before) ...
# ... and only when those words are the speech: at least GUARD_WORD_SHARE
# of the frames over the guarded threshold from the first word to the
# last lie inside words. In talking clips with noise or a music bed 0.92
# to 1.0 of them do (the noisy ones of 200 synthetic test recordings,
# docs/raw.mp4 with noise, a vlog with a music bed); in music or noise in
# which Whisper heard a few words spread over it (lyrics) 0.0 to 0.44 -
# the loud stretches between those words are the upload itself, and the
# guard made 'tight' keep 0.7-4 s more of 20 s there than before. (A lone
# phantom phrase, "Thank you.", leaves no gap between its words.)
GUARD_WORD_SHARE = 0.5


def _db(x: float) -> float:
    return 20.0 * float(np.log10(max(float(x), 1e-9)))


def silence_frames(audio: np.ndarray, window: int, hop: int) -> np.ndarray:
    """RMS of audio[i:i + window] for i in range(0, len(audio) - window,
    hop): the frames detect_silence() decides on (computed exactly as it
    always was, so the same frames give the same decisions)."""
    starts = range(0, len(audio) - window, hop)
    return np.array([np.sqrt(np.mean(audio[i:i + window] ** 2)) for i in starts],
                    dtype=float)


def peak_blocks(audio: np.ndarray, block: int) -> np.ndarray:
    """Sample peak of each whole block of `block` samples (no copy of the
    audio: an hour of it is 1.3 GB as float)."""
    block = max(1, int(block))
    n = len(audio) // block
    blocks = np.asarray(audio[:n * block]).reshape(n, block)
    return np.maximum(blocks.max(axis=1), -blocks.min(axis=1)).astype(float)


def held_peak(block_peak: np.ndarray, block_s: float) -> float | None:
    """The highest level that every block of some SPEECH_PEAK_HOLD_S
    stretch reaches: the blocks' peaks (block_s apart), their minimum over
    each such stretch, the maximum of those (None: shorter than one)."""
    k = max(1, round(SPEECH_PEAK_HOLD_S / block_s))
    peak = np.asarray(block_peak, dtype=float)
    peak = np.where(np.isfinite(peak), peak, 0.0)
    if peak.size < k:
        return None
    return float(np.lib.stride_tricks.sliding_window_view(peak, k).min(axis=1).max())


def guard_frames(rms: np.ndarray, threshold: float, words: np.ndarray | None,
                 ) -> tuple[np.ndarray | None, float | None]:
    """The frames the noise guard applies to (speech_frames), and the share
    of the frames over the guarded `threshold` from the first transcribed
    word to the last that lie inside words (`words` marks the frames
    inside a word, AudioAnalyzer._word_frames). The frames are the gaps
    between the words, from the first to the last - when that share is
    at least GUARD_WORD_SHARE; else none (None), as without a word."""
    if words is None:
        return None, None
    words = np.asarray(words, dtype=bool)
    marked = np.flatnonzero(words)
    if marked.size == 0:
        return None, None
    first, last = marked[0], marked[-1] + 1
    over = np.asarray(rms, dtype=float)[first:last] > threshold
    share = float((over & words[first:last]).sum()) / max(1, int(over.sum()))
    if over.any() and share < GUARD_WORD_SHARE:
        return None, share
    gaps = np.zeros(len(words), dtype=bool)
    gaps[first:last] = ~words[first:last]
    return gaps, share


def speech_frames(rms: np.ndarray, threshold: float, unguarded: float,
                  gaps: np.ndarray | None = None) -> np.ndarray:
    """Which frames are speech: RMS over `threshold` in a frame that
    `gaps` marks as lying in a gap between transcribed words, over
    `unguarded` (the threshold before the noise guard raised it,
    silence_threshold_for) everywhere else - everywhere without `gaps`."""
    rms = np.asarray(rms, dtype=float)
    if gaps is None:
        return rms > unguarded
    return np.where(np.asarray(gaps, dtype=bool), rms > threshold, rms > unguarded)


def _floor_is_pauses(rms: np.ndarray, level: float, hop_s: float) -> bool:
    """Do the frames at or under `level` mostly lie in stretches of at
    least FLOOR_PAUSE_S (pauses), rather than in short dips?"""
    low = rms <= level
    edges = np.diff(np.concatenate(([0], low.astype(np.int8), [0])))
    runs = np.flatnonzero(edges == -1) - np.flatnonzero(edges == 1)
    min_run = max(1, int(np.ceil(FLOOR_PAUSE_S / hop_s - 1e-9)))
    return bool(runs[runs >= min_run].sum() >= FLOOR_PAUSE_SHARE * low.sum())


def silence_threshold_for(frame_rms: np.ndarray, block_peak: np.ndarray,
                          threshold: float,
                          hop_s: float = SILENCE_WINDOW_S / 2,
                          block_s: float = SPEECH_PEAK_BLOCK_S,
                          ) -> tuple[float, float, dict]:
    """The style's silence threshold, placed for this file.

    frame_rms: detect_silence's 100 ms frames, hop_s apart - RMS re the
        file's peak (the audio normalised to it, as get_audio_data does).
    block_peak: the audio's sample peak per block_s block (peak_blocks).
    threshold: the style's threshold (RMS re a peak that is speech).

    Returns (threshold, unguarded, levels): the threshold for the gaps
    between the words Whisper transcribed; the one before the noise
    guard raised it (the same when it didn't), which detect_silence
    applies everywhere else (speech_frames); and the levels they were
    placed by (dB re the file's peak, for the log). If there is speech
    to place it by (SPEECH_OVER_FLOOR_DB), the threshold moves down by
    as far as the speech's loudest sample lies under the file's peak (see
    PEAK_TOLERANCE_DB), then stays NOISE_MARGIN_DB above a noise floor
    made of pauses. A file without speech, or without usable frames
    (shorter than one frame, all digital silence), keeps the style
    threshold.
    """
    rms = np.asarray(frame_rms, dtype=float)
    rms = rms[np.isfinite(rms)]
    used = float(threshold)
    if rms.size == 0 or not np.any(rms > 0):
        return used, used, {}
    floor = float(np.percentile(rms, NOISE_FLOOR_PERCENTILE))
    levels = {"floor_db": round(_db(floor), 1)}
    held = held_peak(block_peak, block_s)
    if held is None:
        return used, used, levels
    held_db = _db(held)
    levels["speech_peak_db"] = round(held_db + SPEECH_PEAK_GAP_DB, 1)
    if held_db - _db(floor) < SPEECH_OVER_FLOOR_DB:
        return used, used, levels
    if held_db + SPEECH_PEAK_GAP_DB >= SPEECH_PEAK_MIN_DB:
        under_db = -(held_db + SPEECH_PEAK_GAP_DB)
        lower_db = min(under_db, 2.0 * (under_db - PEAK_TOLERANCE_DB))
        if lower_db > 0:
            used *= 10 ** (-lower_db / 20)
            levels["lowered_db"] = round(lower_db, 1)
    unguarded = used
    guard = floor * 10 ** (NOISE_MARGIN_DB / 20)
    if guard > used and _floor_is_pauses(rms, guard, hop_s):
        used = guard
        levels["noise_guard"] = True
    return used, unguarded, levels


class AudioAnalyzer:
    """Analysiert Audio für Schnitte, Untertitel und Beat-Sync."""

    def __init__(self, video_path: str, whisper_model: str = "medium",
                 progress_callback=None):
        """
        Args:
            video_path: Pfad zum Video
            whisper_model: Whisper Modell (tiny, base, small, medium, large) - Standard: medium
            progress_callback: Optional callback(message, step, total_steps, progress)
        """
        self.video_path = Path(video_path)
        self.whisper_model_name = whisper_model
        self.progress_callback = progress_callback
        self._whisper_model = None
        self._transcription = None
        self._subtitles = []
        self._speech_segments = []
        # What detect_silence used: the style threshold placed for this
        # file, and the levels it was placed by (dB re peak).
        self.silence_threshold_used = None
        self.silence_levels = {}
        self._beats = []
        self._audio_data = None
        self._sample_rate = None
        self._filler_words = None

    def _report(self, message, step=None, total_steps=None, progress=None,
                log=None):
        """Gibt Status aus und ruft optional den Callback auf. `log`: what
        the log gets instead of `message` (one that carries transcript
        text: the callback's word ticker shows it, a log must not)."""
        print(message if log is None else log)
        if self.progress_callback:
            self.progress_callback(message, step, total_steps, progress)

    @property
    def whisper_model(self):
        """Lazy-Loading des Whisper Modells (faster-whisper)."""
        if self._whisper_model is None:
            from faster_whisper import WhisperModel
            self._report(f"Lade Whisper Modell '{self.whisper_model_name}'...")
            self._whisper_model = WhisperModel(
                self.whisper_model_name,
                device="auto",
                compute_type="int8",
            )
        return self._whisper_model

    def extract_audio(self, target_sr: int = 16000) -> str:
        """Extrahiert Audio aus dem Video als temporäre WAV-Datei."""
        temp_audio = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        temp_path = temp_audio.name
        temp_audio.close()

        self._report("Extrahiere Audio aus Video...")
        video = None
        try:
            video = VideoFileClip(str(self.video_path))
            if video.audio is None:
                raise ValueError("Video has no audio track")
            video.audio.write_audiofile(temp_path, fps=target_sr, verbose=False, logger=None)
        except BaseException:
            # The callers' cleanup only starts once we return: don't leave
            # the (possibly half-written) copy of the speech in /tmp.
            if os.path.exists(temp_path):
                os.unlink(temp_path)
            raise
        finally:
            if video is not None:
                video.close()

        return temp_path

    def get_audio_data(self) -> tuple:
        """
        Lädt Audio-Daten für Analyse.

        Returns:
            (sample_rate, audio_data als numpy array)
        """
        if self._audio_data is not None:
            return self._sample_rate, self._audio_data

        audio_path = self.extract_audio(target_sr=44100)

        try:
            self._sample_rate, audio_data = wavfile.read(audio_path)

            # Stereo zu Mono
            if len(audio_data.shape) > 1:
                audio_data = audio_data.mean(axis=1)

            # Normalisieren auf -1 bis 1
            self._audio_data = audio_data.astype(float) / np.max(np.abs(audio_data))

        finally:
            if os.path.exists(audio_path):
                os.unlink(audio_path)

        return self._sample_rate, self._audio_data

    def _build_subtitles_from_transcription(self) -> None:
        """Turn self._transcription (Whisper dict) into TikTok-style
        word-level Subtitle objects. Shared by Groq + local Whisper
        paths so we produce identical downstream output either way.
        """
        if not self._transcription:
            return
        # Filler sounds ('äh', 'ähm', 'hm', 'uh') are never captioned —
        # the transcription prompt makes Whisper write them so they can
        # be CUT, not shown. (Trigger/filler detection read the raw
        # transcription, not these subtitles.)
        from .filler_detection import _is_vocalisation

        language = self._transcription.get("language")

        for segment in self._transcription.get("segments", []):
            words = segment.get("words", [])
            words = [w for w, before in zip(words, [{}, *words])
                     if not _is_vocalisation(w.get("word", ""), language,
                                             before.get("word", ""))]
            if words:
                i = 0
                while i < len(words):
                    word1 = words[i]
                    text1 = word1.get("word", "").strip()
                    # Combine short words (≤3 chars) with the next
                    if len(text1) <= 3 and i + 1 < len(words):
                        word2 = words[i + 1]
                        text2 = word2.get("word", "").strip()
                        combined = f"{text1} {text2}".strip()
                        self._subtitles.append(Subtitle(
                            start=word1.get("start", segment["start"]),
                            end=word2.get("end", segment["end"]),
                            text=combined,
                        ))
                        i += 2
                    else:
                        if text1:
                            self._subtitles.append(Subtitle(
                                start=word1.get("start", segment["start"]),
                                end=word1.get("end", segment["end"]),
                                text=text1,
                            ))
                        i += 1
            else:
                # No word-level timestamps — split evenly across segment
                words_list = segment["text"].strip().split()
                dur = segment["end"] - segment["start"]
                word_dur = dur / max(len(words_list), 1)
                for j, word in enumerate(words_list):
                    self._subtitles.append(Subtitle(
                        start=segment["start"] + j * word_dur,
                        end=segment["start"] + (j + 1) * word_dur,
                        text=word.strip(),
                    ))

    def transcribe(self) -> list[Subtitle]:
        """
        Transkribiert das Audio und erstellt Untertitel.

        Returns:
            Liste von Subtitle-Objekten
        """
        if self._subtitles:
            return self._subtitles

        audio_path = self.extract_audio()
        try:
            return self._transcribe_audio(audio_path)
        finally:
            # Every path, also Groq success (which used to return
            # before the cleanup and leave the 16 kHz WAV in /tmp).
            if os.path.exists(audio_path):
                os.unlink(audio_path)

    def _transcribe_audio(self, audio_path: str) -> list[Subtitle]:
        """Groq Whisper first; local faster-whisper only when Groq isn't
        configured or failed AND _local_whisper_allowed(). Otherwise a
        Groq failure fails the transcription (no silent fallback)."""
        # Wake-word priming — heavy repetition + example sentences so
        # Whisper's language model biases toward transcribing English
        # command words correctly instead of re-mapping them to close-
        # sounding German phrases ('Cleo start' → 'Cleo ist ab',
        # 'Cleo restart' → 'Cleo is what').
        # Wake-prompt kept short — Whisper only allows ~224 tokens of
        # priming, and long prompts BIAS the decoder so heavily that
        # actual content gets dropped (seen: 25s of speech → only 19
        # transcribed words when the prompt was 40+ repetitions).
        # One instance of each command word is enough for the LM to
        # know the vocabulary; the LLM correct_voice_commands step
        # catches any residual mishears downstream.
        wake_prompt = (
            "Cleo start. Cleo cut. Cleo keep. Cleo finish. "
            "Cleo stop. Cleo go. "
            "Cleo neu. Cleo behalten. Cleo ende."
        )
        # Whisper writes 'clean verbatim' by default and drops 'äh'/'ähm'
        # — often stretching a neighbouring word over it, which hides it
        # from every text- and gap-based filler detector. Whisper only
        # keeps disfluencies when its prompt contains disfluent text.
        # One short sentence per language (fillers inside a sentence,
        # not a list — a filler LIST was what triggered decoding loops
        # before; find_hallucination_cuts / find_prompt_leak_cuts clean
        # up if it happens anyway). CLEO_DISFLUENT_PROMPT=0 turns it off.
        disfluent = _disfluent_prompt_enabled()
        groq_prompt = wake_prompt
        groq_prompt_en = wake_prompt
        local_hotwords = None
        if disfluent:
            groq_prompt = f"{wake_prompt} {DISFLUENT_EN} {DISFLUENT_DE}"
            groq_prompt_en = f"{wake_prompt} {DISFLUENT_EN}"
            # Local faster-whisper drops initial_prompt after the first
            # 30 s window (condition_on_previous_text=False); hotwords
            # are re-inserted into every window.
            local_hotwords = f"{DISFLUENT_EN} {DISFLUENT_DE}"

        # Try Groq first: cloud Whisper, ~10x faster than local CPU.
        # transcribe (backend/ears.py) returns None when Groq isn't
        # configured (no GROQ_API_KEY) and raises when it failed even
        # after its retries. Local Whisper takes over in both cases only
        # if _local_whisper_allowed() (desktop / dev); on the web server
        # a Groq failure fails the job (refunded) instead.
        groq_error: Exception | None = None
        # (backend/ears.py: on the web server our own speech recognition may
        # come before Groq; same arguments, same result.)
        try:
            from backend.ears import transcribe
        except ImportError:  # desktop build without backend/
            transcribe = None
        if transcribe is not None:
            try:
                self._report("Transkribiere Audio mit Whisper...")
                groq_result = transcribe(
                    audio_path,
                    initial_prompt=groq_prompt,
                    initial_prompt_en=groq_prompt_en,
                )
            except Exception as e:
                groq_result = None
                groq_error = e
            if groq_result is not None:
                print(f"[whisper] got "
                      f"{len(groq_result.get('segments', []))} segments, "
                      f"language={groq_result.get('language')}", flush=True)
                self._transcription = groq_result
                # Build subtitles from Groq result then skip the local
                # Whisper path.
                self._build_subtitles_from_transcription()
                return self._subtitles

        if not _local_whisper_allowed():
            if groq_error is not None:
                raise groq_error
            raise TranscriptionUnavailableError(
                "transcription_unavailable: Groq is not configured "
                "(GROQ_API_KEY) and local Whisper is off (CLEO_LOCAL_WHISPER=0)"
            )
        if groq_error is not None:
            print(f"[whisper] Groq failed, using local: {groq_error}",
                  flush=True)

        self._report("Transkribiere Audio mit Whisper (local)...")
        segments_iter, info = self.whisper_model.transcribe(
            audio_path,
            language=None,  # Automatische Spracherkennung
            task="transcribe",
            word_timestamps=True,  # Wort-genaue Timestamps
            # condition_on_previous_text OFF: with it ON, Whisper
            # biases short standalone segments (wake commands after
            # a pause) toward the surrounding sentence context and
            # drops the command. Voice triggers were dying here.
            condition_on_previous_text=False,
            # no_speech_threshold near-max: at 0.6 Whisper would
            # DISCARD entire 30s segments if the majority looked
            # like silence — which nuked isolated 'Cleo cut'
            # commands surrounded by pauses. 0.98 means only
            # truly-silent-full-segment gets skipped.
            no_speech_threshold=0.98,
            initial_prompt=wake_prompt,
            hotwords=local_hotwords,
        )

        # Build openai-whisper-compatible dict so downstream code
        # (filler_detection, subtitle generation) keeps working unchanged.
        # Emit throttled live progress as faster-whisper yields segments.
        segments_list = []
        text_parts = []
        total_duration = info.duration if info.duration else 0.0
        last_report_t = 0.0
        for seg in segments_iter:
            seg_dict = {
                "id": seg.id,
                "seek": seg.seek,
                "start": float(seg.start),
                "end": float(seg.end),
                "text": seg.text,
                "tokens": list(seg.tokens) if seg.tokens else [],
                "avg_logprob": float(seg.avg_logprob),
                "compression_ratio": float(seg.compression_ratio),
                "no_speech_prob": float(seg.no_speech_prob),
                "words": [
                    {
                        "word": w.word,
                        "start": float(w.start),
                        "end": float(w.end),
                        "probability": float(w.probability),
                    }
                    for w in (seg.words or [])
                ],
            }
            segments_list.append(seg_dict)
            text_parts.append(seg.text)

            # Throttle at ~300 ms so the GUI's batched word ticker
            # gets enough new text to keep animating without flooding.
            if total_duration > 0:
                import time as _t
                now = _t.monotonic()
                if now - last_report_t > 0.3:
                    last_report_t = now
                    prog = min(0.99, seg.end / total_duration)
                    latest = (seg.text or "").strip()
                    if latest:
                        self._report(
                            f"Transcribing speech: {latest}",
                            step=1, total_steps=6, progress=prog,
                            log=f"Transcribing speech... {prog:.0%}",
                        )

        result = {
            "text": "".join(text_parts),
            "segments": segments_list,
            "language": info.language,
        }
        self._transcription = result

        self._build_subtitles_from_transcription()

        self._report(f"  {len(self._subtitles)} Untertitel-Segmente erstellt")

        return self._subtitles

    def get_filler_words(self, sensitivity="medium"):
        """Returns detected filler words from transcription."""
        if not hasattr(self, '_filler_words') or self._filler_words is None:
            self.transcribe()  # ensure transcription exists
            from .filler_detection import FillerDetector
            detector = FillerDetector(
                language=self._transcription.get("language") or "",
                sensitivity=sensitivity
            )
            self._filler_words = detector.detect_fillers(self._transcription)
        return self._filler_words

    def _word_frames(self, n: int, hop_s: float) -> np.ndarray | None:
        """Which of n frames (hop_s apart) start inside a word of the
        transcription, rounded out to the hop: a run of them spans each
        word's [start, end] whole. None without a transcribed word."""
        spans = []
        for seg in (self._transcription or {}).get("segments") or []:
            for w in seg.get("words") or []:
                try:
                    a, b = float(w["start"]), float(w["end"])
                except (KeyError, TypeError, ValueError):
                    continue
                if np.isfinite(a) and np.isfinite(b) and b > max(a, 0.0):
                    spans.append((max(a, 0.0), b))
        if not spans:
            return None
        marked = np.zeros(n, dtype=bool)
        for a, b in spans:
            marked[int(a / hop_s):int(np.ceil(b / hop_s))] = True
        return marked

    def _heard_nothing(self) -> bool:
        """transcribe() ran and Whisper heard nothing: no segment with a
        word or with text."""
        if self._transcription is None:
            return False
        return not any(seg.get("words") or str(seg.get("text") or "").strip()
                       for seg in self._transcription.get("segments") or [])

    def detect_silence(self, silence_threshold: float = 0.02,
                       min_silence_duration: float = 0.5) -> list[SpeechSegment]:
        """
        Erkennt Stille-Abschnitte im Audio.

        Args:
            silence_threshold: Amplitude-Schwellwert für Stille (0-1), wie
                die Styles ihn angeben: RMS re Spitzenpegel einer Aufnahme,
                deren lautester Moment Sprache ist. Wird an den
                Spitzenpegel der Sprache (Transienten zählen nicht) und den
                Rauschboden der Datei angepasst (silence_threshold_for);
                der verwendete Wert steht danach in
                self.silence_threshold_used. Der Rausch-Schutz gilt nur
                in den Lücken zwischen transkribierten Wörtern (wenn
                transcribe() vorher lief); überall sonst gilt der Wert
                davor. Hat Whisper nichts gehört, gilt der Wert des
                Styles unverändert.
            min_silence_duration: Minimale Dauer für Stille in Sekunden

        Returns:
            Liste von SpeechSegment-Objekten
        """
        if self._speech_segments:
            return self._speech_segments

        sample_rate, audio_data = self.get_audio_data()

        self._report("Analysiere Audio fuer Stille-Erkennung...")

        # Fenster-Größe für Analyse (100ms)
        window_size = int(sample_rate * SILENCE_WINDOW_S)
        hop_size = window_size // 2
        block = max(1, int(sample_rate * SPEECH_PEAK_BLOCK_S))
        hop_s = hop_size / sample_rate
        frame_rms = silence_frames(audio_data, window_size, hop_size)
        threshold, unguarded, levels = silence_threshold_for(
            frame_rms, peak_blocks(audio_data, block), silence_threshold,
            hop_s=hop_s, block_s=block / sample_rate)
        if self._heard_nothing():
            # No speech to place the threshold by (SPEECH_OVER_FLOOR_DB).
            threshold = unguarded = float(silence_threshold)
            levels.pop("lowered_db", None)
            levels.pop("noise_guard", None)
            levels["no_words"] = True
        # The noise guard raised the threshold: it applies only in the
        # gaps between the words Whisper transcribed (when transcribe()
        # ran first, as in analyze_video), and only when those words are
        # the speech (guard_frames). Inside a word, before the first and
        # after the last one, and without a transcript, the threshold
        # before it holds.
        gaps = None
        if unguarded < threshold:
            gaps, share = guard_frames(frame_rms, threshold,
                                       self._word_frames(len(frame_rms), hop_s))
            if share is not None:
                levels["in_words"] = round(share, 2)
        is_speech_frame = speech_frames(frame_rms, threshold, unguarded, gaps)
        if gaps is None or not gaps.any():
            threshold = unguarded
            levels.pop("noise_guard", None)
        else:
            # Seconds between the words that the guard made silence.
            levels["guard_s"] = round(float(np.sum(
                gaps & (frame_rms > unguarded) & ~is_speech_frame)) * hop_s, 2)
        self.silence_threshold_used = threshold
        self.silence_levels = levels
        # A log line, not a progress message (those reach the panels).
        print(f"[silence] style threshold {silence_threshold:.4f} -> "
              f"{threshold:.4f} (dB re peak: {levels})", flush=True)

        segments = []
        current_is_speech = None
        segment_start = 0

        for k, is_speech in enumerate(is_speech_frame):
            i = k * hop_size

            time = i / sample_rate

            if current_is_speech is None:
                current_is_speech = is_speech
                segment_start = time
            elif is_speech != current_is_speech:
                if time - segment_start >= min_silence_duration or current_is_speech:
                    segments.append(SpeechSegment(
                        start=segment_start,
                        end=time,
                        has_speech=current_is_speech
                    ))
                segment_start = time
                current_is_speech = is_speech

        # Letztes Segment
        total_duration = len(audio_data) / sample_rate
        if segment_start < total_duration:
            segments.append(SpeechSegment(
                start=segment_start,
                end=total_duration,
                has_speech=current_is_speech
            ))

        self._speech_segments = segments
        speech_count = sum(1 for s in segments if s.has_speech)
        silence_count = len(segments) - speech_count
        self._report(f"  {speech_count} Sprach-Segmente, {silence_count} Stille-Segmente gefunden")

        return self._speech_segments

    # =========================================================================
    # BEAT DETECTION
    # =========================================================================

    def detect_beats(self, sensitivity: float = 1.0) -> list[Beat]:
        """
        Erkennt Beats/Rhythmus im Audio.

        Args:
            sensitivity: Empfindlichkeit (0.5 = weniger Beats, 2.0 = mehr Beats)

        Returns:
            Liste von Beat-Objekten mit Zeitpunkten
        """
        if self._beats:
            return self._beats

        self._report("Analysiere Beats...")
        sample_rate, audio_data = self.get_audio_data()

        # Onset Detection mit Energie-Differenz
        # Fenster-Größe für Energie-Berechnung
        hop_length = int(sample_rate * 0.01)  # 10ms
        frame_length = int(sample_rate * 0.025)  # 25ms

        # Berechne Energie pro Frame
        energies = []
        for i in range(0, len(audio_data) - frame_length, hop_length):
            frame = audio_data[i:i + frame_length]
            energy = np.sum(frame ** 2)
            energies.append(energy)

        energies = np.array(energies)

        # Normalisieren
        if np.max(energies) > 0:
            energies = energies / np.max(energies)

        # Spektrale Flux für bessere Beat-Erkennung
        # Berechne Differenz zwischen aufeinanderfolgenden Frames
        flux = np.zeros(len(energies))
        flux[1:] = np.maximum(0, energies[1:] - energies[:-1])

        # Finde Peaks (Beats)
        # Dynamischer Threshold basierend auf lokalem Mittelwert
        window_size = int(0.5 * sample_rate / hop_length)  # 500ms Fenster
        threshold_mult = 1.5 / sensitivity

        beats = []
        for i in range(window_size, len(flux) - window_size):
            local_mean = np.mean(flux[i - window_size:i + window_size])
            threshold = local_mean * threshold_mult

            # Ist es ein lokales Maximum und über dem Threshold?
            if flux[i] > threshold and flux[i] == np.max(flux[max(0, i-3):i+4]):
                time = i * hop_length / sample_rate
                strength = min(1.0, flux[i] / (local_mean + 0.001))
                beats.append(Beat(time=time, strength=strength))

        # Filtere zu nahe beieinander liegende Beats (min 0.1s Abstand)
        filtered_beats = []
        last_beat_time = -1
        for beat in beats:
            if beat.time - last_beat_time >= 0.1:
                filtered_beats.append(beat)
                last_beat_time = beat.time

        self._beats = filtered_beats
        self._report(f"  {len(self._beats)} Beats erkannt")

        return self._beats

    def detect_beats_librosa(self) -> list[Beat]:
        """
        Beat Detection mit librosa (falls installiert).
        Genauere Ergebnisse für Musik.
        """
        try:
            import librosa

            self._report("Analysiere Beats mit librosa...")
            audio_path = self.extract_audio(target_sr=22050)

            try:
                y, sr = librosa.load(audio_path, sr=22050)

                # Beat tracking
                tempo, beat_frames = librosa.beat.beat_track(y=y, sr=sr)
                beat_times = librosa.frames_to_time(beat_frames, sr=sr)

                # Onset strength für Beat-Stärke
                onset_env = librosa.onset.onset_strength(y=y, sr=sr)

                beats = []
                for i, t in enumerate(beat_times):
                    frame = beat_frames[i] if i < len(beat_frames) else 0
                    strength = onset_env[frame] / np.max(onset_env) if frame < len(onset_env) else 0.5
                    beats.append(Beat(time=float(t), strength=float(strength)))

                self._beats = beats
                self._report(f"  {len(beats)} Beats erkannt (Tempo: {tempo:.0f} BPM)")

                return beats

            finally:
                if os.path.exists(audio_path):
                    os.unlink(audio_path)

        except ImportError:
            self._report("  librosa nicht installiert, nutze einfache Beat-Erkennung")
            return self.detect_beats()

    def get_beat_times(self, min_strength: float = 0.3) -> list[float]:
        """
        Gibt nur die Zeitpunkte der Beats zurück.

        Args:
            min_strength: Minimale Stärke für Beats (0-1)

        Returns:
            Liste von Zeitpunkten in Sekunden
        """
        beats = self.detect_beats()
        return [b.time for b in beats if b.strength >= min_strength]

    def get_strong_beats(self, top_percent: float = 0.3) -> list[float]:
        """
        Gibt die stärksten Beats zurück.

        Args:
            top_percent: Oberstes X Prozent der Beats (0.3 = Top 30%)

        Returns:
            Liste von Zeitpunkten
        """
        beats = self.detect_beats()
        if not beats:
            return []

        # Sortiere nach Stärke
        sorted_beats = sorted(beats, key=lambda b: b.strength, reverse=True)
        count = max(1, int(len(sorted_beats) * top_percent))

        # Nehme die stärksten und sortiere nach Zeit
        strong = sorted_beats[:count]
        strong.sort(key=lambda b: b.time)

        return [b.time for b in strong]

    # =========================================================================
    # WAVEFORM
    # =========================================================================

    def get_waveform(self, num_points: int = 1000) -> np.ndarray:
        """
        Gibt eine vereinfachte Waveform zurück.

        Args:
            num_points: Anzahl der Datenpunkte

        Returns:
            Numpy array mit Amplituden-Werten (0-1)
        """
        sample_rate, audio_data = self.get_audio_data()

        # Downsampling
        samples_per_point = len(audio_data) // num_points
        waveform = np.zeros(num_points)

        for i in range(num_points):
            start = i * samples_per_point
            end = min(start + samples_per_point, len(audio_data))
            chunk = audio_data[start:end]
            waveform[i] = np.sqrt(np.mean(chunk ** 2))  # RMS

        # Normalisieren
        if np.max(waveform) > 0:
            waveform = waveform / np.max(waveform)

        return waveform

    def get_energy_envelope(self, window_ms: float = 50) -> tuple:
        """
        Berechnet die Energie-Hüllkurve des Audios.

        Args:
            window_ms: Fenster-Größe in Millisekunden

        Returns:
            (times, energies) - Arrays mit Zeitpunkten und Energie-Werten
        """
        sample_rate, audio_data = self.get_audio_data()

        window_size = int(sample_rate * window_ms / 1000)
        hop_size = window_size // 2

        times = []
        energies = []

        for i in range(0, len(audio_data) - window_size, hop_size):
            window = audio_data[i:i + window_size]
            energy = np.sqrt(np.mean(window ** 2))
            time = i / sample_rate
            times.append(time)
            energies.append(energy)

        return np.array(times), np.array(energies)

    # =========================================================================
    # HIGHLIGHT DETECTION
    # =========================================================================

    def detect_highlights(self, min_duration: float = 2.0,
                          energy_threshold: float = 0.7) -> list[tuple[float, float]]:
        """
        Findet Highlight-Momente (laute/energiereiche Stellen).

        Args:
            min_duration: Minimale Dauer eines Highlights in Sekunden
            energy_threshold: Energie-Schwellwert (0-1)

        Returns:
            Liste von (start, end) Tuples
        """
        times, energies = self.get_energy_envelope()

        # Normalisieren
        if np.max(energies) > 0:
            energies = energies / np.max(energies)

        highlights = []
        in_highlight = False
        highlight_start = 0

        for i, (t, e) in enumerate(zip(times, energies)):
            if e >= energy_threshold and not in_highlight:
                in_highlight = True
                highlight_start = t
            elif e < energy_threshold * 0.8 and in_highlight:  # Hysterese
                if t - highlight_start >= min_duration:
                    highlights.append((highlight_start, t))
                in_highlight = False

        # Falls am Ende noch in Highlight
        if in_highlight and times[-1] - highlight_start >= min_duration:
            highlights.append((highlight_start, times[-1]))

        return highlights

    # =========================================================================
    # HELPER FUNKTIONEN
    # =========================================================================

    def get_interesting_segments(self, min_duration: float = 1.0) -> list[tuple[float, float]]:
        """
        Gibt die interessanten (nicht-stillen) Segmente zurück.

        Args:
            min_duration: Minimale Segment-Dauer

        Returns:
            Liste von (start, end) Tuples
        """
        segments = self.detect_silence()

        interesting = []
        for seg in segments:
            if seg.has_speech and (seg.end - seg.start) >= min_duration:
                interesting.append((seg.start, seg.end))

        # Segmente zusammenführen die nah beieinander liegen
        if not interesting:
            return interesting

        merged = [interesting[0]]
        for start, end in interesting[1:]:
            last_start, last_end = merged[-1]
            if start - last_end < 0.5:
                merged[-1] = (last_start, end)
            else:
                merged.append((start, end))

        return merged

    def get_subtitles_for_timerange(self, start: float, end: float) -> list[Subtitle]:
        """Gibt Untertitel für einen bestimmten Zeitbereich zurück."""
        if not self._subtitles:
            self.transcribe()

        return [
            sub for sub in self._subtitles
            if sub.start >= start and sub.end <= end
        ]

    def get_duration(self) -> float:
        """Gibt die Audio-Dauer in Sekunden zurück."""
        sample_rate, audio_data = self.get_audio_data()
        return len(audio_data) / sample_rate


# =============================================================================
# BEAT-SYNC HELPER
# =============================================================================

def sync_cuts_to_beats(segments: list[tuple[float, float]],
                       beat_times: list[float],
                       tolerance: float = 0.2) -> list[tuple[float, float]]:
    """
    Passt Segment-Grenzen an die nächsten Beats an.

    Args:
        segments: Liste von (start, end) Tuples
        beat_times: Liste von Beat-Zeitpunkten
        tolerance: Maximale Anpassung in Sekunden

    Returns:
        Angepasste Segmente
    """
    if not beat_times:
        return segments

    def nearest_beat(t):
        """Findet den nächsten Beat zu einem Zeitpunkt."""
        nearest = min(beat_times, key=lambda b: abs(b - t))
        if abs(nearest - t) <= tolerance:
            return nearest
        return t

    adjusted = []
    for start, end in segments:
        new_start = nearest_beat(start)
        new_end = nearest_beat(end)

        # Sicherstellen dass start < end
        if new_start >= new_end:
            new_start = start
            new_end = end

        adjusted.append((new_start, new_end))

    return adjusted


def get_beat_synced_cuts(duration: float, beat_times: list[float],
                         min_segment: float = 2.0, max_segment: float = 8.0) -> list[float]:
    """
    Generiert Cut-Zeitpunkte basierend auf Beats.

    Args:
        duration: Video-Dauer
        beat_times: Beat-Zeitpunkte
        min_segment: Minimale Segment-Länge
        max_segment: Maximale Segment-Länge

    Returns:
        Liste von Cut-Zeitpunkten
    """
    if not beat_times:
        return []

    cuts = []
    last_cut = 0

    for beat in beat_times:
        time_since_cut = beat - last_cut

        if time_since_cut >= min_segment:
            if time_since_cut >= max_segment:
                # Zu lang, schneide beim nächsten Beat
                cuts.append(beat)
                last_cut = beat
            elif time_since_cut >= min_segment * 1.5:
                # Gute Länge, probabilistisch schneiden
                if np.random.random() > 0.5:
                    cuts.append(beat)
                    last_cut = beat

    return cuts


@dataclass
class BassDropEvent:
    """Ein Bass-Drop Event."""
    time: float
    intensity: float  # 0-1


@dataclass
class LoudnessEvent:
    """Ein Lautstärke-Event (plötzlich laut/leise)."""
    time: float
    type: str  # "loud", "quiet", "spike"
    intensity: float


class AdvancedAudioAnalyzer(AudioAnalyzer):
    """Erweiterte Audio-Analyse mit Bass-Drop und Lautstärke-Erkennung."""

    def __init__(self, video_path: str, whisper_model: str = "medium",
                 progress_callback=None):
        super().__init__(video_path, whisper_model, progress_callback)
        self._bass_drops = []
        self._loudness_events = []
        self._low_freq_energy = None
        self._high_freq_energy = None

    def _compute_frequency_bands(self):
        """Berechnet Energie in verschiedenen Frequenzbändern."""
        if self._low_freq_energy is not None:
            return

        sample_rate, audio_data = self.get_audio_data()

        # Fenster-Parameter
        window_size = int(sample_rate * 0.05)  # 50ms
        hop_size = window_size // 2

        low_energies = []
        high_energies = []
        times = []

        for i in range(0, len(audio_data) - window_size, hop_size):
            window = audio_data[i:i + window_size]
            time = i / sample_rate

            # FFT
            fft = np.fft.rfft(window)
            freqs = np.fft.rfftfreq(len(window), 1/sample_rate)

            # Frequenzbänder
            # Bass: 20-150 Hz
            bass_mask = (freqs >= 20) & (freqs <= 150)
            bass_energy = np.sum(np.abs(fft[bass_mask]) ** 2)

            # Mid-High: 1000-8000 Hz
            high_mask = (freqs >= 1000) & (freqs <= 8000)
            high_energy = np.sum(np.abs(fft[high_mask]) ** 2)

            low_energies.append(bass_energy)
            high_energies.append(high_energy)
            times.append(time)

        self._low_freq_energy = np.array(low_energies)
        self._high_freq_energy = np.array(high_energies)
        self._freq_times = np.array(times)

        # Normalisieren
        if np.max(self._low_freq_energy) > 0:
            self._low_freq_energy = self._low_freq_energy / np.max(self._low_freq_energy)
        if np.max(self._high_freq_energy) > 0:
            self._high_freq_energy = self._high_freq_energy / np.max(self._high_freq_energy)

    def detect_bass_drops(self, sensitivity: float = 1.0) -> list[BassDropEvent]:
        """
        Erkennt Bass-Drops im Audio.

        Ein Bass-Drop ist charakterisiert durch:
        - Plötzlicher Anstieg der Bass-Energie
        - Oft nach einer ruhigeren Phase (Buildup)

        Args:
            sensitivity: Empfindlichkeit (höher = mehr Drops erkannt)

        Returns:
            Liste von BassDropEvent Objekten
        """
        if self._bass_drops:
            return self._bass_drops

        self._report("Analysiere Bass-Drops...")
        self._compute_frequency_bands()

        bass = self._low_freq_energy
        times = self._freq_times

        # Berechne Bass-Differenz (Anstieg)
        bass_diff = np.zeros(len(bass))
        bass_diff[1:] = bass[1:] - bass[:-1]
        bass_diff = np.maximum(0, bass_diff)  # Nur positive Anstiege

        # Gleitender Durchschnitt für Baseline
        window = int(len(bass) * 0.05)  # 5% der Länge
        baseline = np.convolve(bass, np.ones(window)/window, mode='same')

        # Finde Peaks wo Bass deutlich über Baseline steigt
        threshold = 0.3 / sensitivity

        drops = []
        min_gap = 1.0  # Mindestens 1 Sekunde zwischen Drops
        last_drop = -min_gap

        for i in range(1, len(bass) - 1):
            # Ist es ein lokaler Peak im Bass-Anstieg?
            if bass_diff[i] > bass_diff[i-1] and bass_diff[i] > bass_diff[i+1]:
                # Ist der Anstieg signifikant?
                if bass_diff[i] > threshold and bass[i] > baseline[i] * 1.5:
                    time = times[i]
                    if time - last_drop >= min_gap:
                        intensity = min(1.0, bass_diff[i] / 0.5)
                        drops.append(BassDropEvent(time=time, intensity=intensity))
                        last_drop = time

        self._bass_drops = drops
        self._report(f"  {len(drops)} Bass-Drops erkannt")

        return self._bass_drops

    def get_bass_drop_times(self, min_intensity: float = 0.3) -> list[float]:
        """Gibt Zeitpunkte der Bass-Drops zurück."""
        drops = self.detect_bass_drops()
        return [d.time for d in drops if d.intensity >= min_intensity]

    def detect_loudness_events(self, threshold: float = 0.7) -> list[LoudnessEvent]:
        """
        Erkennt plötzliche Lautstärke-Änderungen.

        Args:
            threshold: Schwellwert für "laut" (0-1)

        Returns:
            Liste von LoudnessEvent Objekten
        """
        if self._loudness_events:
            return self._loudness_events

        self._report("Analysiere Lautstaerke-Events...")
        times, energies = self.get_energy_envelope(window_ms=100)

        # Normalisieren
        if np.max(energies) > 0:
            energies = energies / np.max(energies)

        events = []
        min_gap = 0.5  # Mindestens 0.5 Sekunden zwischen Events

        # Erkenne "laut" Momente
        is_loud = energies > threshold
        last_event_time = -min_gap

        for i in range(1, len(is_loud)):
            time = times[i]

            # Übergang zu laut
            if is_loud[i] and not is_loud[i-1]:
                if time - last_event_time >= min_gap:
                    events.append(LoudnessEvent(
                        time=time,
                        type="loud",
                        intensity=energies[i]
                    ))
                    last_event_time = time

            # Übergang zu leise
            elif not is_loud[i] and is_loud[i-1]:
                if time - last_event_time >= min_gap:
                    events.append(LoudnessEvent(
                        time=time,
                        type="quiet",
                        intensity=1 - energies[i]
                    ))
                    last_event_time = time

        # Erkenne plötzliche Spikes
        energy_diff = np.zeros(len(energies))
        energy_diff[1:] = energies[1:] - energies[:-1]

        spike_threshold = 0.3
        for i in range(1, len(energy_diff) - 1):
            if energy_diff[i] > spike_threshold:
                time = times[i]
                # Nicht zu nah an anderen Events
                if all(abs(time - e.time) >= min_gap for e in events):
                    events.append(LoudnessEvent(
                        time=time,
                        type="spike",
                        intensity=min(1.0, energy_diff[i] / 0.5)
                    ))

        # Sortiere nach Zeit
        events.sort(key=lambda e: e.time)
        self._loudness_events = events
        self._report(f"  {len(events)} Lautstaerke-Events erkannt")

        return self._loudness_events

    def get_loud_moments(self, threshold: float = 0.7) -> list[float]:
        """Gibt Zeitpunkte zurück wo es laut wird."""
        events = self.detect_loudness_events(threshold)
        return [e.time for e in events if e.type in ("loud", "spike")]

    def get_quiet_moments(self, threshold: float = 0.3) -> list[float]:
        """Gibt Zeitpunkte zurück wo es leise wird."""
        events = self.detect_loudness_events(threshold)
        return [e.time for e in events if e.type == "quiet"]

    def get_volume_at_time(self, time: float) -> float:
        """Gibt die normalisierte Lautstärke zu einem Zeitpunkt zurück (0-1)."""
        times, energies = self.get_energy_envelope(window_ms=100)

        if np.max(energies) > 0:
            energies = energies / np.max(energies)

        # Finde nächsten Zeitpunkt
        idx = np.argmin(np.abs(times - time))
        return float(energies[idx])
