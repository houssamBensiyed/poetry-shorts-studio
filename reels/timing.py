"""Fit a complete PCM reading and its timestamps to a user-specified frame clock."""
import subprocess


def fit(path, tracks, boundaries, seconds, rate):
    # atempo changes tempo without pitch shifting. A protected pause at the end
    # absorbs the filter's small windowing error. Never cut into the last word.
    original = boundaries[-1]
    factor = original / seconds
    if not .70 <= factor <= 1.40:
        raise ValueError(f"Reading is {original:.2f}s for a {seconds}s target. "
                         "Re-record at a closer pace before rendering.")
    target = round(seconds * rate)
    if path.stat().st_size != target * 2:
        adjusted = path.with_suffix(".adjusted")
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "s16le", "-ar", str(rate),
                        "-ac", "1", "-i", path, "-af", f"atempo={factor}", "-f", "s16le", adjusted],
                       check=True)
        length = adjusted.stat().st_size // 2
        final_word = (boundaries[-2] + tracks[-1]["words"][-1]["end"]) / factor
        if length < rate * final_word or (length > target and seconds - final_word < .1):
            raise ValueError("Not enough trailing silence to preserve the last word")
        # Grow with silence or remove only excess tail after tempo adjustment.
        with adjusted.open("r+b") as stream:
            stream.truncate(target * 2)
        adjusted.replace(path)
    new_tracks = []
    for track in tracks:
        words = [dict(w, start=w["start"] / factor, end=w["end"] / factor) for w in track["words"]]
        new_tracks.append(dict(track, words=words))
    return new_tracks, [t / factor for t in boundaries[:-1]] + [float(seconds)]
