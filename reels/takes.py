"""Optional grouped Gemini recordings for short poems with the same narrator."""
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
import wave

from . import gemini
from .common import read, save

TAKE_DIRECTION = (
    "These are separate short poems. Read every line exactly, slowly and thoughtfully, "
    "in order. Aim for around one hundred and ten words a minute. Keep the voice deep, "
    "warm and poetic even in the shortest lines. Give each a fresh breath and a moment "
    "of silence before the next. Leave a beat of recognition before each final line. "
    "Let tenderness, mischief or grief come through the timing."
)


def request_for(items):
    voice, direction = gemini.performance({"narrator": items[0]["narrator"],
                                          "performance_direction": TAKE_DIRECTION})
    poems = [gemini.transcript_for([gemini.reading_line(s) for s in it["scenes"]]) for it in items]
    return {"model": gemini.MODEL, "voice": voice, "direction": direction,
            "ids": [it["id"] for it in items], "transcript": "\n<long pause>\n".join(poems)}


def take_path(root, request):
    key = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()[:24]
    return root / "takes" / key


def repair_boundary(samples, rate, times, k, name):
    """An aligner can assign the first syllable to the previous poem's tail."""
    import numpy as np

    left, end = times[k - 1]
    start, right = times[k]
    if start - end >= .24:
        return
    limit = times[k + 1][0] if k + 1 < len(times) else right
    # Search within the neighbouring words. A mislabelled short word can sit
    # entirely before the silence, so include the gap to the following word.
    offset = round(left * rate)
    step = max(1, round(.01 * rate))
    span = samples[offset:round(limit * rate)]
    blocks = span[:len(span) // step * step].reshape(-1, step)
    quiet = np.max(np.abs(blocks.astype(float)), axis=1) < 260
    edges = np.flatnonzero(np.diff(np.r_[False, quiet, False])).reshape(-1, 2)
    gaps = [(a, b) for a, b in edges if b - a >= 24 and a >= 2 and b <= len(blocks) - 2]
    if len(gaps) != 1:
        raise ValueError(f"Check the saved take before {name}. No unambiguous pause was found.")
    a, b = gaps[0]
    times[k - 1] = (left, (offset + a * step) / rate)
    start = (offset + b * step) / rate
    times[k] = (start, right if right > start else limit)


def extract(root, folder, items, request, raw, lines, timings):
    import numpy as np

    with wave.open(io.BytesIO(raw)) as source:
        rate = source.getframerate()
        if source.getsampwidth() != 2 or source.getnchannels() != 1:
            raise ValueError("Expected mono PCM16 from Gemini")
        total = source.getnframes()
        samples = np.frombuffer(source.readframes(total), dtype="<i2")
        starts = [0]
        for poem in lines:
            starts.append(starts[-1] + sum(len(gemini.labels(s)) for s in poem))
        if starts[-1] != len(timings):
            raise ValueError("Missing word timings in grouped take")
        times = list(timings)
        save(folder / "alignment.json", times)
        edits = folder / "boundaries.json"
        overrides = read(edits) if edits.is_file() else {}
        if not isinstance(overrides, dict) or set(overrides) - set(request["ids"][1:]):
            raise ValueError(f"Unknown incoming reel in {edits}")
        for k, item in zip(starts[1:-1], items[1:]):
            name = item["id"]
            if name in overrides:
                end, start = overrides[name]
                right = times[k + 1][0] if k + 1 < len(times) else total / rate
                if not times[k - 1][0] < end < start < right:
                    raise ValueError(f"Invalid pause for {name} in {edits}")
                times[k - 1] = (times[k - 1][0], end)
                times[k] = (start, times[k][1] if times[k][1] > start else right)
            else:
                repair_boundary(samples, rate, times, k, name)
        save(folder / "checked.json", times)
        for it, poem, i, j in zip(items, lines, starts, starts[1:]):
            job = root / "jobs" / it["id"]
            if (job / "voice").exists():
                continue
            lead, tail = times[i][0], times[j - 1][1]
            left = (lead + times[i - 1][1]) / 2 if i else 0
            right = (tail + times[j][0]) / 2 if j < len(times) else total / rate
            a = round(rate * max(left, lead - .16))
            b = round(rate * min(right, tail + .24))
            buf = io.BytesIO()
            with wave.open(buf, "wb") as out:
                out.setparams(source.getparams())
                out.writeframes(samples[a:b].tobytes())
            wav = buf.getvalue()
            local = [(t - a / rate, u - a / rate) for t, u in times[i:j]]
            if request["voice"] == gemini.POETRY_VOICE:
                wav = gemini.balance_poetry_voice(wav)
            wav, local = gemini.pace_recording(wav, poem, local)
            with TemporaryDirectory(dir=job) as temp:
                output = Path(temp) / "voice"
                output.mkdir()
                gemini.split_recording(wav, poem, local, output)
                save(output / "performance.json", {
                    "voice": request["voice"], "model": request["model"],
                    "direction": request["direction"], "take": folder.name,
                    "transcript": gemini.transcript_for([gemini.reading_line(s) for s in it["scenes"]]),
                    "start": a / rate, "stop": b / rate,
                })
                output.rename(job / "voice")
            print(json.dumps({"id": it["id"], "completed": "voice"}), flush=True)


def record(root, group, pronunciations):
    pending = [it for it in group if not (root / "jobs" / it["id"] / "voice").exists()]
    if not pending:
        return
    # The path is stable across retries, including an interrupted local split.
    folder = take_path(root, request_for(group))
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "take.wav"
    if path.exists():
        request = read(folder / "request.json")
        items = [it for it in group if it["id"] in request["ids"]]
        if request != request_for(items) or any(it not in items for it in pending):
            raise ValueError(f"Saved take differs from plan in {folder}")
    else:
        items = pending
        request = request_for(items)
    lines = [[s["voice"] for s in it["scenes"]] for it in items]
    decoder, tokens = gemini.aligner([line for poem in lines for line in poem], pronunciations)
    if not path.exists():
        save(folder / "request.json", request)
        try:
            raw = gemini.synthesize([request["transcript"]], request["voice"], request["direction"])
        except HTTPError as exc:
            reason = "Quota or rate limit" if exc.code == 429 else f"HTTP {exc.code}"
            raise RuntimeError(f"{reason} at {items[0]['id']} (voice). Stopped.") from None
        tmp = folder / "take.part"
        tmp.write_bytes(raw)
        tmp.rename(path)
    raw = path.read_bytes()
    times = gemini.align(raw, decoder, tokens)
    try:
        extract(root, folder, items, request, raw, lines, times)
    except ValueError as exc:
        raise ValueError(f"{exc} Review {folder}") from exc


def groups(items, size, word_limit=None):
    """Keep each voice together and preserve group boundaries across retries."""
    for narrator in dict.fromkeys(it["narrator"] for it in items):
        group, words = [], 0
        for item in items:
            if item["narrator"] != narrator:
                continue
            count = sum(len(s["voice"].split()) for s in item["scenes"])
            if group and (len(group) == size or (word_limit and words + count > word_limit)):
                yield group
                group, words = [], 0
            group.append(item)
            words += count
        if group:
            yield group


def run(root, items, size):
    path = root / "pronunciations.json"
    pronunciations = read(path) if path.is_file() else {}
    for group in groups(items, size):
        record(root, group, pronunciations)
