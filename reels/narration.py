"""Bound Gemini readings by word count and cache them before local alignment."""
from pathlib import Path
from tempfile import TemporaryDirectory

from . import gemini, takes
from .common import read, save
from .planning import signature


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
        out.rename(job / "voice")


def run(root, items, cfg):
    if cfg["take_size"] > 1:
        takes.run(root, items, cfg["take_size"])
        return
    path = root / "pronunciations.json"
    dictionary = read(path) if path.is_file() else {}
    for item in items:
        record(root / "jobs" / item["id"], item, cfg, dictionary)
