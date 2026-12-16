"""Bound Gemini readings by word count and cache them before local alignment."""
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import wave

from . import batch, gemini, takes
from .common import digest, read, save, signature


def audio_path(folder, track, name):
    relative = Path(track["audio"])
    path = folder / relative
    if (relative.is_absolute() or ".." in relative.parts or relative.suffix != ".wav"
            or folder.is_symlink() or path.is_symlink() or not path.resolve().is_relative_to(folder.resolve())):
        raise ValueError(f"Invalid narration file for {name}")
    return path


def validate(folder, item):
    """Bind a voice to its approved words, sample lengths and actual audio bytes."""
    name = item["id"]
    manifest = folder / "manifest.json"
    if not manifest.is_file() or manifest.is_symlink():
        raise ValueError(f"Missing narration manifest for {name}")
    tracks = read(manifest)
    if not isinstance(tracks, list) or len(tracks) != len(item["scenes"]):
        raise ValueError(f"Wrong number of narration tracks for {name}")
    hashes = {}
    for scene, track in zip(item["scenes"], tracks):
        path = audio_path(folder, track, name)
        if not path.is_file() or path in hashes:
            raise ValueError(f"Missing, reused or invalid narration file for {name}")
        data = path.read_bytes()
        hashes[path] = digest(data)
        with wave.open(io.BytesIO(data)) as clip:
            frames = clip.getnframes()
            length = frames / clip.getframerate()
            if (clip.getnchannels() != 1 or clip.getsampwidth() != 2
                    or not frames or len(clip.readframes(frames)) != frames * 2):
                raise ValueError(f"Invalid or truncated narration for {name}")
        words = track["words"]
        if " ".join(w["text"] for w in words) != " ".join(scene["voice"].split()):
            raise ValueError(f"Narration does not match the approved script for {name}")
        previous = 0
        for word in words:
            if not previous <= word["start"] < word["end"] <= length:
                raise ValueError(f"Invalid narration timing for {name}")
            previous = word["end"]
    checksum = signature([tracks, list(hashes.values())])
    check = folder / "check.json"
    if check.exists() and read(check) != checksum:
        raise ValueError(f"Narration changed for {name}. Restore the original audio and timings.")
    return checksum


def complete(root, items):
    """A partially written directory must never trigger another paid request."""
    ready = True
    for item in items:
        folder = root / "jobs" / item["id"] / "voice"
        if folder.exists():
            validate(folder, item)
        else:
            ready = False
    return ready


def chapters(scenes, budget=300):
    section, count = [], 0
    for scene in scenes:
        size = len(scene["voice"].split())
        if size > budget:
            raise ValueError("One shot exceeds the speech budget. Use shorter shots.")
        if section and count + size > budget:
            yield section
            section, count = [], 0
        section.append(scene)
        count += size
    if section:
        yield section


def record(job, item, cfg, dictionary):
    if (job / "voice" / "manifest.json").is_file():
        return
    voice, direction = gemini.performance(item)
    delivery = cfg["voice_direction"]
    if not delivery and cfg["format"] == "long":
        delivery = "Natural British documentary narration. Speak clearly with an unhurried conversational rhythm."
    if delivery:
        direction = delivery + " " + item["performance_direction"]
    direction += f" Aim for {cfg['words_per_minute']} words per minute. Read each line exactly."
    cache = job / "recordings"
    cache.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=job) as tmp:
        out = Path(tmp) / "voice"
        out.mkdir()
        tracks, requests = [], []
        for number, section in enumerate(chapters(item["scenes"])):
            lines = [s["voice"] for s in section]
            reading = [gemini.reading_line(s) for s in section]
            if cfg["format"] == "long":
                reading = ["\n".join(reading)]
            decoder, tokens = gemini.aligner(lines, dictionary)
            req = dict(model=gemini.MODEL, voice=voice, direction=direction,
                       transcript=gemini.transcript_for(reading))
            path = cache / (signature(req) + ".wav")
            if not path.exists():
                raw = gemini.synthesize(reading, voice, direction)
                part = path.with_suffix(".part")
                part.write_bytes(raw)
                part.replace(path)
            raw = path.read_bytes()
            timings = gemini.align(raw, decoder, tokens)
            if voice == gemini.POETRY_VOICE:
                raw = gemini.balance_poetry_voice(raw)
            if cfg["format"] == "reel" and not delivery:
                raw, timings = gemini.pace_recording(raw, lines, timings)
            folder = out / str(number)
            folder.mkdir()
            gemini.split_recording(raw, lines, timings, folder)
            for track in read(folder / "manifest.json"):
                tracks.append({**track, "audio": f"{number}/{track['audio']}"})
            requests.append({**req, "recording": path.name})
        save(out / "performance.json", {"chapters": requests})
        save(out / "manifest.json", tracks)
        save(out / "check.json", validate(out, item))
        out.rename(job / "voice")


def run(root, items, cfg):
    if complete(root, items):
        return
    path = root / "pronunciations.json"
    dictionary = read(path) if path.is_file() else {}
    if not isinstance(dictionary, dict):
        raise ValueError("pronunciations.json must map words to pronunciations")
    # Check all outstanding chapters before the first Gemini request. Use a
    # single dictionary lookup pass without building a season-sized alignment.
    pending = [i for i in items if not (root / "jobs" / i["id"] / "voice").exists()]
    if len(pending) > 1 or sum(len(s["voice"].split()) for s in pending[0]["scenes"]) > 300:
        gemini.aligner((s["voice"] for it in pending for s in it["scenes"]),
                       dictionary, vocabulary_only=True)
    if cfg["take_size"] > 1:
        for group in takes.groups(items, cfg["take_size"], word_limit=300):
            if len(group) == 1 and len(list(chapters(group[0]["scenes"]))) > 1:
                record(root / "jobs" / group[0]["id"], group[0], cfg, dictionary)
            else:
                takes.record(root, group, dictionary)
            for item in group:
                folder = root / "jobs" / item["id"] / "voice"
                batch.write_once(folder / "check.json", validate(folder, item))
    else:
        for item in pending:
            record(root / "jobs" / item["id"], item, cfg, dictionary)
