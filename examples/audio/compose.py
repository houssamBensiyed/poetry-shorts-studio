"""Rebuild the six original piano pieces. Requires NumPy and FFmpeg."""
from pathlib import Path
import json
import subprocess

import numpy as np

ROOT = Path(__file__).parent
RATE = 48_000

# Times are in seconds. Each chord starts with its bass, then the remaining
# voices enter at the offsets in 'roll'. The melody has independent timing.
SCORES = {
    "rain-waltz": {
        "roll": [0, .74, .79, 1.49],
        "chords": [
            (0, [43, 59, 62, 59]), (2.24, [42, 57, 62, 57]), (4.51, [40, 55, 59, 55]),
            (6.82, [36, 55, 60, 55]), (9.12, [45, 60, 64, 60]), (11.44, [38, 57, 62, 54]),
            (13.89, [43, 59, 62, 55]), (16.31, [48, 55, 64, 55]), (18.66, [43, 55, 59, 62])
        ],
        "melody": [(0.42, 67), (1.12, 69), (1.88, 71), (2.49, 69), (3.62, 66),
                   (4.65, 67), (5.3, 64), (7.12, 64), (7.86, 67), (8.54, 71),
                   (9.33, 72), (10.59, 69), (11.55, 66), (12.32, 64), (14.07, 67),
                   (15.22, 69), (16.5, 64), (18.11, 62), (18.95, 67)]
    },
    "blue-thread": {
        "roll": [0, .16, .31, .51],
        "chords": [(0, [41, 53, 57, 60]), (3.89, [40, 52, 55, 60]), (6.77, [38, 53, 57, 62]),
                   (10.62, [34, 53, 58, 62]), (13.41, [41, 53, 60, 65]),
                   (16.92, [36, 55, 60, 64]), (20.08, [41, 53, 57, 65])],
        "melody": [(.93, 69), (1.44, 72), (3.15, 67), (4.45, 64), (5.25, 67),
                   (7.42, 65), (7.99, 69), (10.87, 65), (11.4, 70), (12.74, 69),
                   (13.98, 72), (14.59, 69), (16.57, 67), (18.52, 64), (20.41, 65)]
    },
    "august": {
        "roll": [0, .055, .97, 1.06],
        "chords": [(0, [38, 45, 57, 62]), (3.18, [36, 43, 55, 64]), (6.02, [43, 50, 59, 62]),
                   (8.93, [47, 54, 62, 66]), (12.04, [43, 50, 59, 62]),
                   (14.51, [38, 45, 57, 66]), (17.62, [36, 43, 55, 64]), (20.47, [38, 45, 57, 62])],
        "melody": [(.46, 54), (1.76, 57), (2.34, 62), (4.77, 60), (5.5, 55), (6.56, 59),
                   (7.72, 62), (9.41, 54), (10.68, 57), (11.26, 62),
                   (12.56, 67), (14.09, 62), (15.91, 57), (18.21, 60), (19.91, 57), (21.04, 54)]
    },
    "lamplight": {
        "roll": [0, .39, .84, 1.28],
        "chords": [(0, [42, 49, 57, 61]), (2.79, [38, 45, 54, 61]), (5.55, [45, 52, 57, 61]),
                   (8.39, [40, 47, 56, 59]), (11.15, [38, 45, 54, 62]),
                   (13.95, [45, 52, 61, 64]), (16.89, [40, 47, 56, 64]), (19.65, [45, 52, 57, 61])],
        "melody": [(1.89, 64), (2.31, 66), (4.53, 69), (5.32, 66), (6.15, 64), (7.45, 61),
                   (8.84, 59), (10.21, 64), (11.8, 66), (12.61, 69), (13.09, 73), (14.22, 71),
                   (15.24, 69), (17.3, 68), (18.56, 64), (20.31, 69)]
    },
    "low-tide": {
        "roll": [0, .22, .81, 1.27],
        "chords": [(0, [36, 43, 51, 58]), (3.72, [32, 39, 51, 60]), (7.3, [39, 46, 55, 62]),
                   (10.9, [34, 41, 53, 62]), (14.39, [36, 43, 51, 58]),
                   (17.89, [32, 39, 51, 60]), (21.38, [36, 43, 51, 55])],
        "melody": [(.75, 67), (2.02, 63), (2.86, 62), (4.46, 60), (5.55, 55), (7.84, 67),
                   (9.13, 63), (10.02, 62), (11.74, 58), (13.25, 53),
                   (15.03, 63), (16.41, 62), (18.84, 60), (21.66, 55)]
    },
    "an-hour-early": {
        "roll": [0, .115, .23, .345],
        "chords": [(0, [50, 57, 65, 69]), (4.12, [46, 53, 62, 69]), (7.75, [41, 53, 60, 65]),
                   (10.3, [48, 55, 64, 67]), (13.9, [46, 53, 62, 65]), (17.5, [50, 57, 64, 69]),
                   (20.7, [41, 53, 60, 65])],
        "melody": [(1.72, 76), (2.65, 74), (5.6, 72), (7.2, 69), (9.4, 67), (12.4, 64),
                   (15.62, 69), (16.42, 72), (19.2, 76), (20.1, 74), (21.3, 72)]
    },
}


def compose(score, duration=None):
    mix = np.zeros(round(RATE * (duration if duration is not None else 24)))
    time = np.arange(6 * RATE) / RATE
    samples = {}

    def note(start, key, amplitude):
        if key not in samples:
            freq = 440 * 2 ** ((key - 69) / 12)
            sound = np.zeros_like(time)
            for h, weight in enumerate([1, .42, .16, .055, .031, .009], 1):
                phase = 2 * np.pi * freq * time * h * (1 + .0001 * h * h)
                strings = np.sin(phase) + .45 * np.sin(phase * 1.0014)
                sound += weight * np.exp(-time * (.52 + h * .27)) * strings
            samples[key] = sound * (1 - np.exp(-time * 60))
        start = round(start * RATE)
        section = mix[start:start + len(time)]
        section += amplitude * samples[key][:len(section)]

    for start, chord in score["chords"]:
        for delay, key, level in zip(score["roll"], chord, [.47, .27, .23, .18], strict=True):
            note(start + delay, key, level)
    for beat, key in score["melody"]:
        note(beat, key, .28)
    if duration is None:
        mix *= np.clip((22.6 - np.arange(len(mix)) / RATE) / 1.8, 0, 1)
    return (mix / np.max(abs(mix)) * .55).astype("<f4")


if __name__ == "__main__":
    assert SCORES.keys() == json.loads((ROOT / "library.json").read_text()).keys()
    for name, score in SCORES.items():
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(RATE),
                        "-ac", "1", "-i", "-", "-c:a", "flac", ROOT / f"{name}.flac"],
                       input=compose(score).tobytes(), check=True)
