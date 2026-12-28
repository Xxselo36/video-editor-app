# Town sounds

The ambience and the cues of the town videos. They are our own work:
`scripts/soundbed.py` computes every file from sine tones, shaped noise and
envelopes. No sample, recording or third-party sound is in them, so there
is nothing to license or credit. The seeds are fixed; a run always writes
the same bytes.

    python3 -m venv ~/.venvs/town-sound && ~/.venvs/town-sound/bin/pip install numpy
    ~/.venvs/town-sound/bin/python scripts/soundbed.py                 # write all files
    ~/.venvs/town-sound/bin/python scripts/soundbed.py --check <dir>   # measure the files on disk, write pictures; writes no sound

Play them with `<Bed />` and `<Cue name at />` from `src/town/Sound.tsx`.
`<Cue skip={seconds} />` leaves out the start of a file, for a shorter
tension or riser.

## How each one is made

All files are 48 kHz, 16-bit, stereo. Tuning is just intonation on D
(A = 440 Hz): the bed is D minor, the relief B flat major.

| File | Length | What it is |
| --- | --- | --- |
| `bed-night.wav` | 60 s, loops | Nine sine tones of a D minor chord from D2 to D5, each with two side voices a few hundredths of a hertz off, so they drift in and out of phase over 5 to 20 s. Very quiet noise around 2 kHz with nothing above 6 kHz, in slow gusts. Ten soft struck tones (A, C, D, E, F, G), about one every 6 s and never on a grid. Everything runs a whole number of cycles in 60 s and the bell tails wrap round, so the end meets the start. |
| `tension.wav` | 12 s | The bed's chord again, a tenth of a hertz higher. Each note has a twin that drifts up to 45 cents sharp, so the pairs beat faster and faster. Low noise that opens from 300 to 900 Hz. A soft double thump once a second from 1 s to 11 s. It grows by about 13 dB and stops at its loudest, within 0.08 s. |
| `riser.wav` | 2 s | A band of noise that climbs from 250 to 1800 Hz and a tone that glides from C3 to C5. The level climbs 24 dB at an even pace and is cut in 5 ms. |
| `hit.wav` | 2 s | Three sine thumps that fall to A1 (55 Hz), A2 and A3, a short puff of noise around 300 Hz and a softer, longer one around 450 Hz for the room. The lowest thump is the depth; the other two and the room are what a phone plays. Loudest in its first 50 ms, gone after a second. |
| `sparkle.wav` | 1.5 s | Eleven short pings between C6 and A7 on five notes (C, D, F, G, A) that fit both the bed and the relief, climbing and thinning out. |
| `whoosh-soft.wav` | 0.4 s | Noise whose band rises from 900 to 2400 Hz and falls again, moving from left to right. Loudest at 0.2 s. |
| `relief.wav` | 4 s | A B flat major chord from B flat 1 to F5, three voices a tenth of a hertz apart per note. It opens from the bottom up, peaks at 2 s and fades. Its root lies below the bed's lowest note, so over the bed the two make one major seventh chord. |

## Levels

Measured on the files with `--check` (ffmpeg's `volumedetect` and
`loudnorm` give the same numbers). Loudness is in LUFS: the bed over its
whole length, the cues at their loudest 0.4 s. "Small speaker" is the same
after a high-pass at 280 Hz, roughly what a phone plays.

| File | Peak | RMS | Loudness | Small speaker |
| --- | --- | --- | --- | --- |
| `bed-night.wav` | -17.9 dB | -30.0 dB | -28.5 | -36.3 |
| `tension.wav` | -16.0 dB | -32.7 dB | -26.0 | -30.7 |
| `riser.wav` | -13.2 dB | -32.1 dB | -22.5 | -22.6 |
| `hit.wav` | -8.0 dB | -28.1 dB | -19.7 | -24.4 |
| `sparkle.wav` | -18.1 dB | -33.6 dB | -25.0 | -25.0 |
| `whoosh-soft.wav` | -14.1 dB | -30.4 dB | -25.0 | -25.0 |
| `relief.wav` | -18.4 dB | -31.5 dB | -24.5 | -28.8 |

No file has a DC offset. Every cue starts and ends on exact zero. The bed
does not, since it loops; `<Bed />` fades it in and out. Above 6 kHz the
bed is at -74 dB.

## Mixing

- The files are balanced against each other and against a narrator who
  peaks at -3 dB (about -19.5 LUFS). `volume` 1 is the intended level.
- The renderer adds the tracks up and limits nothing. The demo (bed and
  all six cues) peaks at -7.4 dB. With the hit on the worst possible frame
  of the demo narration it is -0.4 dB, so put the hit in a pause, do not
  raise it above 1 over speech, and check a finished video once:
  `ffmpeg -i out/<video>.mp4 -af volumedetect -f null -` must show a
  `max_volume` below 0 dB.
- Put the hit, or the cut, on the frame where the tension or the riser
  ends. Both stop at their loudest and sound cut off without it. The
  tension is very quiet for its first 4 to 5 s: `skip` them when the build
  is shorter.
- The composition `SoundCheck` in `src/town/demo/sound-entry.tsx` is the
  demo's sound with no picture, 65 s long so that the bed passes its loop
  point. `npx remotion render src/town/demo/sound-entry.tsx SoundCheck
  <file>.wav` takes well under a minute. Its output is, sample for sample,
  the sum of the files: the loop point is seamless and every cue starts on
  its frame. The only difference is that a changing volume (the bed's
  fades, a `skip` fade) moves in steps of one frame.
- On a phone speaker the low notes are gone: of the bed mostly the bells
  and the upper notes remain, and the hit is a soft thud. A bed volume up
  to 2 is safe.
- On a phone the relief's low root is gone, and its major colour rests on
  its upper notes against the bed's. Lowering the bed a little while it
  plays makes it clearer.
- Change a volume over 8 frames or more. A jump in one frame clicks.
