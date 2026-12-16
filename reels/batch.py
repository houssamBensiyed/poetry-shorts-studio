"""Run a private collection of scripts without uploading or publishing anything."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory
from urllib.error import HTTPError

from . import footage, gemini, piano, render, takes
from .common import pause_marks, read, save

STYLE = Path(__file__).resolve().parents[1] / "examples/reel/style.json"
FIELDS = ("id", "title", "description")
STAGES = ("script", "voice", "footage", "render")


def validate_header(item, cues):
    if not all(isinstance(item.get(key), str) and item[key].strip() for key in FIELDS):
        raise ValueError("Each script needs id, title and description strings")
    name = item["id"]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name):
        raise ValueError(f"Unsafe reel ID {name!r}")
    tags = re.findall(r"(?<!\S)#\w+(?!\w)", item["description"])
    if len(tags) != item["description"].count("#") or len(tags) > 5:
        raise ValueError(f"{name} needs at most five hashtags")
    if item.get("piano_cue") not in cues or item.get("narrator") not in gemini.PROFILES:
        raise ValueError(f"{name} needs a valid piano cue and narrator")
    if not item.get("performance_direction", "").strip():
        raise ValueError(f"{name} needs acting notes")


def validate(items):
    if not isinstance(items, list) or not items:
        raise ValueError("Supply a JSON array of scripts")
    seen = set()
    cues = set(piano.library()) | {"none"}
    for item in items:
        validate_header(item, cues)
        name = item["id"]
        if not item.get("scenes"):
            raise ValueError(f"{name} needs scenes")
        for scene in item["scenes"]:
            if not all(isinstance(scene.get(k), str) and scene[k].strip() for k in ("voice", "content")):
                raise ValueError(f"Missing voice or content in {name}")
            pause_marks(scene)
        text = " ".join(s["voice"] for s in item["scenes"])
        for field, value in (("id", name), ("title", item["title"]), ("poem", text)):
            key = (field, " ".join(value.casefold().split()))
            if key in seen:
                raise ValueError(f"Duplicate {field} in {name}")
            seen.add(key)


def write_once(path, data):
    if path.exists():
        if read(path) != data:
            raise ValueError(f"Existing {path.name} differs. Use a fresh collection for revisions.")
        return
    with TemporaryDirectory(dir=path.parent) as folder:
        temp = Path(folder) / "data.json"
        save(temp, data)
        temp.rename(path)


def prepare(root, items, handle):
    validate(items)
    if not re.fullmatch(r"@?[\w.-]{1,40}", handle):
        raise ValueError("Invalid channel handle")
    catalog = [{key: item[key] for key in FIELDS} for item in items]
    write_once(root / "settings.json", {"handle": handle, "ids": [r["id"] for r in catalog]})
    for item in items:
        path = root / "jobs" / item["id"] / "script"
        path.mkdir(parents=True, exist_ok=True)
        write_once(path / "script.json", {**item, "social_caption": item["description"]})
    write_once(root / "reels.json", catalog)


def plates(root, item, out):
    """Use the private shot library when a script explicitly selects it."""
    manifest = []
    for i, scene in enumerate(item["scenes"]):
        name = scene.get("plate", "")
        if not re.fullmatch(r"[\w-]+\.(?:png|jpg|jpeg)", name):
            raise ValueError("Each scene must select a local plate or all must omit it")
        src = root / "plates" / name
        target = out / f"{i}{src.suffix}"
        shutil.copyfile(src, target)
        manifest.append({"image": target.name, "content": scene["content"], "plate": name})
    save(out / "manifest.json", manifest)


def process(root, item, handle, stage):
    name = item["id"]
    job = root / "jobs" / name
    target = job / stage
    if not target.exists():
        with TemporaryDirectory(dir=job) as temp:
            out = Path(temp) / stage
            out.mkdir()
            if stage == "footage":
                if any("plate" in scene for scene in item["scenes"]):
                    plates(root, item, out)
                else:
                    footage.run(job, STYLE, out)
            elif stage == "voice":
                gemini.run(job, out)
            elif stage == "render":
                render.run(job, out, handle=handle)
            else:
                raise ValueError(f"Unknown stage {stage}")
            out.rename(target)
        print(json.dumps({"id": name, "completed": stage}), flush=True)
    if stage == "render":
        dest = root / "reels" / f"{name}.mp4"
        dest.parent.mkdir(exist_ok=True)
        src = target / "reel.mp4"
        if not dest.exists():
            os.link(src, dest)
        elif not dest.samefile(src):
            raise ValueError(f"Unrelated file at {dest}")


def run(root, stage, handle="@Lyrune", ids=(), take_size=1):
    if (root / "profile.json").exists() or (root / "written.json").exists():
        raise ValueError("This is a studio production. Use python3 -m reels.studio.")
    if not 1 <= take_size <= 20 or (take_size > 1 and stage != "voice"):
        raise ValueError("Use --take-size 2 through 20 only with the voice stage")
    items = read(root / "plan.json")
    with (root / ".batch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        prepare(root, items, handle)
        if set(ids) - {item["id"] for item in items}:
            raise ValueError("Unknown reel ID in selection")
        selected = [item for item in items if not ids or item["id"] in ids]
        stages = STAGES[1:] if stage == "all" else () if stage == "plan" else (stage,)
        if take_size > 1:
            takes.run(root, selected, take_size)
            stages = ()
        for item in selected:
            for part in stages:
                try:
                    process(root, item, handle, part)
                except HTTPError as exc:
                    if exc.code == 429:
                        raise RuntimeError(f"Quota or rate limit at {item['id']} ({part}). Stopped.") from None
                    raise RuntimeError(f"HTTP {exc.code} at {item['id']} ({part}). Stopped.") from None
        return {s: sum((root / "jobs" / item["id"] / s).is_dir() for item in selected) for s in STAGES}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="Private directory containing plan.json")
    parser.add_argument("stage", choices=["plan", "all", *STAGES[1:]])
    parser.add_argument("--handle", default="@Lyrune")
    parser.add_argument("--ids", nargs="+", default=[])
    parser.add_argument("--take-size", type=int, default=1,
                        help="Group up to 20 short poems per narrator in the voice stage")
    args = parser.parse_args()
    print(json.dumps(run(args.folder.resolve(), args.stage, args.handle, args.ids, args.take_size)))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        sys.exit(1)
