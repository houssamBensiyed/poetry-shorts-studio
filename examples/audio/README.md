# Piano library

[Listen to all six themes in 42 seconds](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/examples/audio/sampler.mp3)

Each piece is an original 24-second mono recording at 48 kHz. The sampler plays seven seconds from each piece in the order below. Download a FLAC file to use the full track.

| Sampler | Title | Cue ID | Character |
| --- | --- | --- | --- |
| 0:00 | [Rain Waltz](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/examples/audio/rain-waltz.flac) | `rain-waltz` | Wry romance, a missed bus or a small confession. A lilting three-beat pulse in G. |
| 0:07 | [Blue Thread](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/examples/audio/blue-thread.flac) | `blue-thread` | Gratitude and family keepsakes. A high answering pair of notes over slowly changing chords in F. |
| 0:14 | [August](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/examples/audio/august.flac) | `august` | Childhood and bittersweet departures. Open fifths, a low repeating figure and generous pauses in D. |
| 0:21 | [Lamplight](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/examples/audio/lamplight.flac) | `lamplight` | Independence and quiet relief. An ascending figure in A that gradually opens out. |
| 0:28 | [Low Tide](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/examples/audio/low-tide.flac) | `low-tide` | Loss and memory. A slow, descending C minor melody and a returning bass like waves. |
| 0:35 | [An Hour Early](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/examples/audio/an-hour-early.flac) | `an-hour-early` | Waiting and tender regret. The original railway piano theme, with slowly rolled chords in D minor. |

## Choose a score

The script stage selects a `piano_cue` from [the catalogue](library.json). The renderer uses the selected score and times its chords to the recorded performance. It lets the piano come forward gently between phrases and resolve near the final word. The FLAC files are standalone versions for auditioning each theme. A legacy script without a cue renders with narration alone.

To reserve different pieces for several reels, pass each previously selected ID to the next script command. For instance, after using Rain Waltz and August, run the following in the project root.

```bash
python3 -m reels --job jobs/home script --brief "A twenty-second poem about moving into a first flat." --exclude-cue rain-waltz --exclude-cue august
```

Use `render --music lamplight` to override the script choice, `render --music /path/to/file.wav` to play another recording or `render --music none` for narration alone.

## Edit the music

[compose.py](compose.py) specifies note times, chord voicings and the melody for each score. It synthesizes slightly detuned strings and a decaying harmonic envelope. With NumPy and FFmpeg installed, run `python3 examples/audio/compose.py` from the project root to rebuild the six FLAC files. For a new cue, add the same ID to the score dictionary and the catalogue.
