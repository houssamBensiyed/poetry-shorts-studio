"""Map a script's choice of piano cue to a bundled recording."""
from pathlib import Path

from .common import read

ROOT = Path(__file__).resolve().parent.parent / "examples/audio"


def library():
    return read(ROOT / "library.json")


def soundtrack(script, override=None):
    # Only a CLI argument can name a local file. Generated scripts can only
    # request a known library ID, so a prompt cannot select arbitrary audio.
    key = str(override) if override is not None else script.get("piano_cue")
    if key is None or key == "none":
        return None
    if key in library():
        return (ROOT / f"{key}.flac").resolve(strict=True)
    if override is not None:
        return Path(override).resolve(strict=True)
    raise ValueError(f"Unknown piano cue: {key}")


def phrase_gaps(tracks, boundaries):
    """Silences between spoken phrases, in seconds on the joined audio clock."""
    for index, (left, right) in enumerate(zip(tracks, tracks[1:])):
        yield (boundaries[index] + left["words"][-1]["end"],
               boundaries[index + 1] + right["words"][0]["start"])


def arrange(score, gaps, duration):
    """Place a harmonic change inside the last breath and resolve near the last word."""
    import numpy as np

    chords = score["chords"]
    original = [start for start, _ in chords]
    final = max(.1, duration - 1.85)
    positions = [0, original[-1]]
    targets = [0., final]
    if gaps and gaps[-1][1] - gaps[-1][0] >= .6 and final >= 6:
        left, right = gaps[-1]
        point = left + .4 * (right - left)
        if 2 < point < final - .8:
            # Choose the chord nearest the turn, leaving time for a resolution.
            pivot = min(original[1:-1], key=lambda t: abs(t / original[-1] - point / final))
            positions.insert(1, pivot)
            targets.insert(1, point)
    beats = np.interp(original, positions, targets)
    for i in range(1, len(beats) - 1):
        if original[i] in positions:
            continue
        for start, stop in gaps[:-1]:
            target = start + .56 * (stop - start)
            if stop - start > .45 and abs(target - beats[i]) < .68 and beats[i-1] + .9 < target < beats[i+1] - .9:
                beats[i] = target
                break
    # Move note attacks with the harmony. Each string still rings at its original pitch.
    return {"chords": [(beat, c[1]) for beat, c in zip(beats, chords)],
            "melody": [(float(np.interp(t, original, beats)) if t <= original[-1]
                        else final + (t - original[-1]), note) for t, note in score["melody"]],
            "roll": [v * min(1., min(np.diff(beats)) / 1.9) for v in score["roll"]]}


def fit_piano(cue, tracks, boundaries, work):
    """Perform a library score to the voice. Custom audio files play as supplied."""
    if cue not in library():
        return None
    import wave
    import numpy as np
    from examples.audio.compose import RATE, SCORES, compose

    gaps = list(phrase_gaps(tracks, boundaries))
    duration = boundaries[-1]
    samples = compose(arrange(SCORES[cue], gaps, duration), duration)
    # Allow the piano to answer in long rests, with no gain change on syllables.
    for start, stop in gaps:
        if stop - start >= .7:
            section = samples[round(start * RATE):round(stop * RATE)]
            section *= 1 + .48 * np.sin(np.linspace(0, np.pi, len(section))) ** 2
    path = work / "piano.wav"
    with wave.open(str(path), "wb") as output:
        output.setparams((1, 2, RATE, 0, "NONE", ""))
        output.writeframes((samples * 32767).astype("<i2").tobytes())
    return path
