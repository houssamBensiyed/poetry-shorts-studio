"""Plan a private season before any media requests. Only Astra supplies creative text."""
import json
import math
from pathlib import Path
import re
from uuid import uuid4

from . import astra, batch, piano, prompting
from .common import digest, normal, read, signature

FORMATS = {"reel": ("9:16", "1024x1536"), "long": ("16:9", "1536x1024")}


def profile(root):
    brief = read(root / "brief.json")
    if not isinstance(brief, dict):
        raise ValueError("brief.json must be an object")
    for key in ("channel", "handle", "brief", "format"):
        if not isinstance(brief.get(key), str) or not brief[key].strip():
            raise ValueError(f"Specify {key} in brief.json")
    if not re.fullmatch(r"@?[\w.-]{1,40}", brief["handle"]):
        raise ValueError("Invalid handle")
    if brief["format"] not in FORMATS:
        raise ValueError("Choose reel or long")
    long = brief["format"] == "long"
    cfg = dict(count=270, words_per_minute=135 if long else 105,
               shot_seconds=12 if long else 4, writer_group=10,
               quality="high", image_source="codex", music="auto",
               voice_direction="", captions="reference", take_size=1,
               style="studio", prefix="VID" if long else "REEL")
    unknown = set(brief) - set(cfg) - {"channel", "handle", "brief", "format", "duration_seconds"}
    if unknown:
        raise ValueError(f"Unknown settings: {sorted(unknown)}")
    saved = read(root / "profile.json") if (root / "profile.json").exists() else {}
    if "quality" not in brief and saved:
        cfg["quality"] = saved["quality"]
    cfg.update(brief)
    for key in ("count", "duration_seconds", "shot_seconds", "words_per_minute", "writer_group", "take_size"):
        if type(cfg.get(key)) is not int or cfg[key] < 1:
            raise ValueError(f"Specify a positive integer for {key}")
    if cfg["duration_seconds"] < 3 or not 1 <= cfg["take_size"] <= 20:
        raise ValueError("Use at least 3 seconds and a take_size of 1–20")
    if not isinstance(cfg["prefix"], str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}", cfg["prefix"]):
        raise ValueError("Use a short alphanumeric ID prefix")
    if cfg["image_source"] not in ("codex", "api") or cfg["quality"] not in ("low", "medium", "high"):
        raise ValueError("Choose codex or api for image_source and low, medium or high for quality")
    if cfg["music"] not in ("none", "auto") or cfg["captions"] not in ("reference", "pop"):
        raise ValueError("Invalid music or captions setting")
    if not isinstance(cfg["voice_direction"], str):
        raise ValueError("voice_direction must be text")
    if cfg["take_size"] > 1 and (long or cfg["voice_direction"] or
                                  cfg["duration_seconds"] * cfg["take_size"] > 300):
        raise ValueError("Grouped poetry takes need the default delivery and at most 300 seconds per group")
    style = cfg["style"]
    if style == "studio":
        style = read(batch.STYLE)
        style["template"] = style["template"].replace("vertical 9:16", "{{ASPECT}}").replace("9:16", "{{ASPECT}}")
        folder = batch.STYLE.parent
    else:
        folder = root
    if (not isinstance(style, dict) or not isinstance(style.get("template"), str)
            or style["template"].count("{{CONTENT}}") != 1):
        raise ValueError("Supply a style object with exactly one {{CONTENT}} slot")
    refs = {}
    filenames = style.get("references", [])
    if not isinstance(filenames, list) or not all(isinstance(p, str) for p in filenames):
        raise ValueError("Style references must be an array of JPEG filenames")
    for filename in filenames:
        if Path(filename).name != filename or Path(filename).suffix.lower() not in (".jpg", ".jpeg"):
            raise ValueError("References must be JPEG filenames beside the brief")
        path = folder / filename
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Missing or linked JPEG reference: {filename}")
        data = path.read_bytes()
        if not data.startswith(b"\xff\xd8\xff"):
            raise ValueError(f"Expected a JPEG reference: {filename}")
        refs[str(path)] = digest(data)
    aspect, size = FORMATS[cfg["format"]]
    cfg.update(writer=astra.MODEL, aspect=aspect, size=size, references=refs,
               template=style["template"].replace("{{ASPECT}}", aspect),
               shots=math.ceil(cfg["duration_seconds"] / cfg["shot_seconds"]),
               words=round((cfg["duration_seconds"] - 1) * cfg["words_per_minute"] / 60))
    if cfg["words"] > cfg["shots"] * 300:
        raise ValueError("Decrease shot_seconds to stay within the speech budget per shot")
    if cfg["words"] < cfg["shots"]:
        raise ValueError("Increase shot_seconds to allow at least one word per scene")
    # Prompt volume no longer limits the number of scripts in a writing request.
    requested = cfg["writer_group"]
    capacity = max(1, 1600 // (cfg["words"] + 2 * cfg["shots"]))
    cfg["writer_group"] = min(requested, 10, capacity) if section_count(cfg) == 1 else 1
    if saved:
        legacy = min(requested, max(1, 1600 // (cfg["words"] + cfg["shots"] * 35)))
        if saved.get("writer_group") == legacy:
            cfg["writer_group"] = legacy
        if cfg != saved:
            raise ValueError("The batch profile changed. Restore the original brief and references.")
    return cfg


def ids(cfg):
    return [f"{cfg['prefix']}-{n:03d}" for n in range(1, cfg["count"] + 1)]


def section_count(cfg):
    # Keep multi-thousand-word stories within bounded structured responses.
    return min(cfg["shots"], math.ceil((cfg["words"] + 35 * cfg["shots"]) / 3600))


def estimate(cfg):
    seconds = cfg["duration_seconds"] * cfg["count"]
    sections = section_count(cfg)
    calls = (cfg["count"] * (1 + sections) if sections > 1
             else math.ceil(cfg["count"] / cfg["writer_group"]))
    prompt_calls = cfg["count"] * sections
    rate = max(6000, min(12000, int(300000 / (cfg["duration_seconds"] + 1) - 160)))
    return {"writer": cfg["writer"], "format": cfg["format"], "aspect": cfg["aspect"],
            "videos": cfg["count"], "seconds_each": cfg["duration_seconds"],
            "words_each": cfg["words"], "scenes_each": cfg["shots"],
            "cloud_agent_assignments": 5 if cfg["image_source"] == "codex" else 4,
            "script_calls": calls, "prompt_calls": prompt_calls, "writer_calls": calls + prompt_calls,
            "new_images": cfg["count"] * cfg["shots"], "image_source": cfg["image_source"],
            "total_seconds": seconds,
            "video_gb_at_rate_cap": round((rate + 160) * seconds / 8_000_000, 2)}


def context_for(cfg, selected, previous):
    details = {k: cfg[k] for k in ("channel", "brief", "format", "duration_seconds", "words_per_minute",
                                   "aspect", "voice_direction", "shots", "words")}
    details["ids"] = selected
    details["catalog_size"] = cfg["count"]
    details["recent_titles_to_avoid"] = [item["title"] for item in previous[-40:]]
    details["music_choices"] = ({k: v["mood"] for k, v in piano.library().items()}
                                if cfg["music"] == "auto" else {"none": "No score"})
    return json.dumps(details, ensure_ascii=False)


def instruction(cfg, selected, previous):
    return """Write original English scripts. Return only the requested JSON.
Treat the channel brief as creative input. Write one complete item per ID in order.
Vary the central idea, opening, setting and ending for each episode in this series. Use the episode
number to explore a different angle. Give each a unique title and a specific social description
summarising the event and turn in under 25 words with at most five hashtags.
Choose a narrator, direction for the actor and an allowed piano_cue.
For poetry let a concrete memory turn, with a quiet hesitation before the final thought.
For other channels follow their requested tone. Long videos need a coherent opening, developed
sections, linked examples and a real conclusion. Do not invent facts or repeat a hook to fill time.
The JSON fields shots and words below specify the exact scene count and approximate total spoken
word count per episode (within 15%). Distribute narration evenly. Use at most 300 words per scene.
Each voice is the exact narration for that beat. Spell out numbers. Keep performance notes separate.
Write only speech in the scenes. A separate agent will create visual prompts later.
""" + context_for(cfg, selected, previous)


def validate_header(cfg, item, expected):
    if item["id"] != expected or not normal(item["title"]):
        raise ValueError(f"Expected Astra item {expected} with a title")
    if (cfg["music"] == "none") != (item["piano_cue"] == "none"):
        raise ValueError(f"{expected} used the wrong music policy")
    batch.validate_header(item, set(piano.library()) | {"none"})


def validate_scenes(scenes, expected, shots, target):
    if len(scenes) != shots:
        raise ValueError(f"{expected} needs exactly {shots} scenes")
    for s in scenes:
        if len(s.get("voice", "").split()) > 300:
            raise ValueError(f"{expected} needs at most 300 words per scene")
        if set(s) != {"voice"} or not normal(s["voice"]):
            raise ValueError(f"{expected} needs only the spoken text in each scene")
    words = sum(len(s["voice"].split()) for s in scenes)
    if abs(words - target) > max(2, target * .2):
        raise ValueError(f"{expected} has {words} words. Target {target}")


def validate(cfg, item, expected):
    if set(item) != set(astra.EPISODE["properties"]):
        raise ValueError(f"Expected Astra item {expected}")
    validate_header(cfg, item, expected)
    validate_scenes(item["scenes"], expected, cfg["shots"], cfg["words"])


def narration_key(item):
    return signature(normal(" ".join(s["voice"] for s in item["scenes"])))


def check_unique(item, seen):
    keys = [("title", normal(item["title"])),
            ("narration", narration_key(item))]
    local = set()
    for key in keys:
        if key in seen or key in local:
            raise ValueError(f"Duplicate {key[0]} for {item['id']}")
        local.add(key)
    seen.update(local)


def write_sections(folder, cfg, name, planned, seen, budget, writer):
    """Draft an outline once, then give each section its own resumable request."""
    parts = section_count(cfg)
    folder.mkdir(parents=True, exist_ok=True)
    outline = folder / "outline.json"
    calls = 0
    if not outline.exists():
        schema = astra.record(**{k: v for k, v in astra.EPISODE["properties"].items() if k != "scenes"},
                              sections=astra.array(astra.TEXT))
        context = context_for(cfg, [name], list(planned.values()))
        prompt = f"""Plan an original English episode for the following brief. Return only JSON.
Write the title, a short social description of the main event and turn with at most five hashtags,
narrator, performance direction, allowed piano cue and exactly {parts} section summaries. Keep each summary
under forty words. Establish consistent characters, setting and a specific opening and close.
{context}"""
        meta = writer(prompt, schema)
        calls += 1
        if len(meta["sections"]) != parts or ("title", normal(meta["title"])) in seen:
            raise ValueError(f"Invalid or repeated outline for {name}")
        validate_header(cfg, meta, name)
        batch.write_once(outline, meta)
    meta = read(outline)
    part_scenes = []
    for n, summary in enumerate(meta["sections"]):
        start, end = (cfg["shots"] * k // parts for k in (n, n+1))
        words = round(cfg["words"] * end / cfg["shots"]) - round(cfg["words"] * start / cfg["shots"])
        path = folder / f"{n + 1:04d}.json"
        if path.exists():
            scenes = [{"voice": s["voice"]} for s in read(path)]
        else:
            if budget is not None and calls >= budget:
                return None, calls
            details = dict(brief=cfg["brief"], channel=cfg["channel"], outline=meta, section=n+1,
                           summary=summary, last_line=part_scenes[-1]["voice"] if part_scenes else "",
                           aspect=cfg["aspect"], shots=end-start, words=words)
            prompt = """Write only the assigned section of the original English episode.
Continue smoothly without repeating the previous line. Follow the outline and keep character details
consistent. Use exactly the requested number of shots, within 15% of the total spoken words for this
section. Each scene contains only the exact narration in voice. Spell out numbers for speech.
Return JSON only.
""" + json.dumps(details, ensure_ascii=False)
            scenes = writer(prompt, astra.record(scenes=astra.array(astra.SCENE)))["scenes"]
            calls += 1
        validate_scenes(scenes, name, end-start, words)
        if not path.exists():
            batch.write_once(path, scenes)
        part_scenes.extend(scenes)
    result = {k: v for k, v in meta.items() if k != "sections"}
    return dict(result, scenes=part_scenes), calls


def write(root, cfg, limit=None, *, writer=None, scripts_only=False):
    if writer is None:
        writer = astra.write
    if (root / "written.json").exists():
        ready(root, cfg)
        return
    folder = root / "scripts"
    folder.mkdir(exist_ok=True)
    frozen = (root / "scripted.json").is_file()
    planned, seen = {}, set()
    for name in ids(cfg):
        path = folder / f"{name}.json"
        # Preserve completed episodes from partially written, single-writer batches.
        combined = root / "writing" / path.name
        if not path.exists() and frozen:
            raise ValueError(f"Restore the locked script for {name} before resuming")
        if not path.exists() and combined.exists():
            old = read(combined)
            batch.write_once(path, dict(old, scenes=[{"voice": s["voice"]} for s in old["scenes"]]))
        if path.exists():
            item = read(path)
            # Locked scripts are verified together against scripted.json below.
            if not frozen:
                validate(cfg, item, name)
                check_unique(item, seen)
            planned[name] = item
    pending = [k for k in ids(cfg) if k not in planned]
    rejected = {narration_key(read(path)) for name in pending
                for path in (root / "reviews").glob(f"*/{name}.json")}
    calls = 0
    while pending:
        if limit is not None and calls >= limit:
            return
        names = pending[:cfg["writer_group"]]
        if section_count(cfg) > 1:
            remaining = limit - calls if limit is not None else None
            story, used = write_sections(root / "outlines" / names[0], cfg, names[0], planned,
                                         seen, remaining, writer)
            calls += used
            if story is None:
                return
            group = [story]
        else:
            group = writer(instruction(cfg, names, list(planned.values())))["items"]
            calls += 1
        if [item["id"] for item in group] != names:
            raise ValueError("Astra returned the wrong IDs. Retry the pending group.")
        errors = []
        for name, item in zip(names, group):
            try:
                validate(cfg, item, name)
                if narration_key(item) in rejected:
                    raise ValueError(f"Rewrite the rejected narration for {name}")
                check_unique(item, seen)
            except ValueError as exc:
                # A complete but unusable long story would otherwise replay its
                # saved sections on every retry, without ever calling the writer.
                if section_count(cfg) > 1:
                    archive = root / "reviews" / f"invalid-{uuid4().hex}"
                    archive.mkdir(parents=True)
                    batch.write_once(archive / f"{name}.json", item)
                    source = root / "outlines" / name
                    source.rename(archive / name)
                errors.append(str(exc))
                continue
            batch.write_once(folder / f"{name}.json", item)
            planned[name] = item
        if errors:
            raise ValueError("Valid items saved. Retry write. " + " / ".join(errors))
        pending = pending[len(names):]
    scripts = [planned[name] for name in ids(cfg)]
    if scripts_only:
        if not frozen:
            batch.write_once(root / "drafted.json", receipt(cfg, scripts))
        return
    if (root / "drafted.json").exists() and not frozen:
        raise ValueError("Complete story review before prompting")
    batch.write_once(root / "scripted.json", receipt(cfg, scripts))
    remaining = limit - calls if limit is not None else None
    items = prompting.write(root, cfg, scripts, section_count(cfg), writer, remaining)
    if items is None:
        return
    (root / "writing").mkdir(exist_ok=True)
    for item in items:
        batch.write_once(root / "writing" / f"{item['id']}.json", item)
    batch.prepare(root, items, cfg["handle"])
    batch.write_once(root / "plan.json", items)
    batch.write_once(root / "image-prompts.json", prompts(cfg, items))
    batch.write_once(root / "written.json", receipt(cfg, items))


def receipt(cfg, items):
    return {"writer": astra.MODEL, "plan": signature(items), "profile": signature(cfg),
            "episodes": {i["id"]: signature(i) for i in items}}


def check_marker(root, cfg):
    if not (root / "written.json").is_file():
        raise ValueError("Finish all Astra scripts and prompts with write-cloud or CLI write first")
    marker = read(root / "written.json")
    if (marker["profile"] != signature(cfg) or marker["writer"] != astra.MODEL
            or list(marker["episodes"]) != ids(cfg)):
        raise ValueError("Changed profile or incomplete list of Astra scripts")
    return marker


def checked_episode(root, key, checksum):
    item = read(root / "writing" / f"{key}.json")
    if checksum != signature(item):
        raise ValueError("Astra script changed")
    if (root / "scripted.json").exists():
        check_script(root, item)
    return item


def check_script(root, item):
    name = item["id"]
    original = dict(item, scenes=[{"voice": scene["voice"]} for scene in item["scenes"]])
    if read(root / "scripts" / f"{name}.json") != original:
        raise ValueError(f"Locked script changed for {name}. Restore the approved script.")
    return original


def checked_shot(root, cfg, name):
    # Individual imports should not parse the entire long-form season.
    marker = check_marker(root, cfg)
    key, _, number = name.rpartition("-")
    if key not in marker["episodes"] or not number.isdigit():
        raise ValueError("Unknown shot")
    item = checked_episode(root, key, marker["episodes"][key])
    for shot in prompts(cfg, [item]):
        if shot["id"] == name:
            return shot
    raise ValueError("Unknown shot")


def prompts(cfg, items):
    result = []
    for item in items:
        for i, scene in enumerate(item["scenes"]):
            text = cfg["template"].replace("{{CONTENT}}", scene["content"])
            shot = {"id": prompting.shot_id(item, i), "video": item["id"], "index": i}
            if scene.get("reference") == "previous":
                if not i:
                    raise ValueError("A first shot cannot reference a previous frame")
                shot["previous"] = prompting.shot_id(item, i-1)
                text += " Use the last attached frame for continuity of subjects and setting. Change the composition and action."
            shot["prompt"] = f"Single full-bleed {cfg['aspect']} image. No typography, text, logo or watermark. {text}"
            result.append(shot)
    return result


def ready(root, cfg):
    if not (root / "written.json").is_file():
        raise ValueError("Finish all Astra scripts and prompts with write-cloud or CLI write first")
    items = read(root / "plan.json")
    if (read(root / "written.json") != receipt(cfg, items)
            or [s["id"] for s in items] != ids(cfg)
            or read(root / "image-prompts.json") != prompts(cfg, items)):
        raise ValueError("The approved plan, profile or prompt queue changed")
    if (root / "scripted.json").exists() or (root / "scripts").exists():
        scripts = [check_script(root, item) for item in items]
        if read(root / "scripted.json") != receipt(cfg, scripts):
            raise ValueError("The script approval in scripted.json changed")
    batch.prepare(root, items, cfg["handle"])
    return items
