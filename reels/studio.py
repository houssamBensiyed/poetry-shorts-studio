"""Codex batch workflow for private channel productions. No publishing stage."""
import argparse
import fcntl
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.error import HTTPError

from . import artwork, batch, cloud, cloud_writer, narration, planning, render
from .common import file_digest, read, save, signature

STAGES = ("estimate", "remember", "cloud", "work-cloud", "finish", "write-cloud", "write",
          "images-cloud", "next-images", "accept-image", "images", "voice", "render",
          "verify", "status", "run")


def status(root, cfg):
    total = cfg["count"] * cfg["shots"]
    complete = (root / "written.json").is_file()
    folder = root / ("scripts" if (root / "scripts").exists() else "writing")
    names = planning.ids(cfg)
    images = 0
    for name in names:
        saved = root / "images" / name
        if saved.is_dir():
            for i in range(cfg["shots"]):
                path = saved / f"{name}-{i+1:04d}.png"
                images += path.is_file() and path.with_suffix(".json").is_file()
    return {
        "videos": cfg["count"], "scripts": sum((folder / f"{k}.json").is_file() for k in names),
        "review_pending": (root / "drafted.json").is_file() and not (root / "scripted.json").is_file(),
        "scripts_complete": complete or (root / "scripted.json").is_file(),
        "prompts": total if complete else sum(len(read(p)) for p in (root / "visuals").glob("*.json")),
        "writing_complete": complete,
        "images": images, "required_images": total,
        "voices": sum((root / "jobs" / k / "voice/manifest.json").is_file() for k in names),
        "finished": sum((root / "videos" / f"{k}.mp4").is_file() for k in names),
    }


def inspect(movie, cfg):
    info = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_streams", "-of", "json", movie]))
    streams = {s["codec_type"]: s for s in info["streams"]}
    if len(info["streams"]) != 2 or set(streams) != {"video", "audio"}:
        raise ValueError(f"Expected exactly one video and one audio stream: {movie}")
    v, a = streams["video"], streams["audio"]
    seconds = cfg["duration_seconds"]
    if ((v["width"], v["height"]) != render.dimensions(cfg["format"] == "long")
            or v["codec_name"] != "h264" or a["codec_name"] != "aac"
            or v["pix_fmt"] != "yuv420p" or int(a["sample_rate"]) != render.SAMPLE_RATE
            or int(v["nb_frames"]) != seconds * render.FPS
            or abs(float(v["duration"]) - seconds) > .001
            or abs(float(a["duration"]) - seconds) > 1 / render.FPS):
        raise ValueError(f"Failed format or duration check: {movie}")
    return {"frames": int(v["nb_frames"]), "seconds": seconds, "width": v["width"],
            "height": v["height"], "bytes": movie.stat().st_size, "sha256": file_digest(movie)}


def export(root, cfg, item, verify=False):
    name = item["id"]
    job = root / "jobs" / name
    out = job / "render"
    destination = root / "videos" / f"{name}.mp4"
    narration_hash = narration.validate(job / "voice", item)
    inputs = signature([cfg, item, read(job / "footage/manifest.json"), narration_hash])
    master = out / "reel.mp4"
    if not out.exists() and not verify:
        if destination.exists():
            raise ValueError(f"Unrelated video: {name}")
        with TemporaryDirectory(dir=job) as tmp:
            stage = Path(tmp) / "render"
            stage.mkdir()
            render.run(job, stage, cfg["captions"], handle=cfg["handle"],
                       landscape=cfg["format"] == "long", duration=cfg["duration_seconds"])
            report = inspect(stage / "reel.mp4", cfg)
            save(stage / "check.json", {**report, "inputs": inputs})
            stage.rename(out)
    else:
        report = read(out / "check.json")
        if report.get("inputs") != inputs:
            raise ValueError(f"Changed or unverified render inputs for {name}. Archive the old render and rerender.")
        if master.is_symlink() or {**inspect(master, cfg), "inputs": inputs} != report:
            raise ValueError(f"Changed output: {name}")
    if not destination.exists() and not verify:
        destination.parent.mkdir(exist_ok=True)
        os.link(master, destination)
    if not destination.is_file() or destination.is_symlink() or not destination.samefile(master):
        raise ValueError(f"Missing or unrelated video: {name}")


def execute(root, stage, *, limit=None, ids=(), shot=None, file=None):
    root = root.resolve()
    cfg = planning.profile(root)
    if stage not in STAGES:
        raise ValueError(f"Unknown stage: {stage}")
    if stage == "estimate":
        return {**planning.estimate(cfg), "disk_free_gb": round(shutil.disk_usage(root).free / 1e9, 2)}
    if stage == "status":
        return status(root, cfg)
    if limit is not None and (limit < 1 or stage not in ("cloud", "write", "images", "images-cloud", "next-images")):
        raise ValueError("Use a positive --limit with cloud, write, images, images-cloud or next-images")
    if ids and (stage not in ("voice", "render", "verify") or set(ids) - set(planning.ids(cfg))):
        raise ValueError("Use valid --ids with voice, render or verify")
    if stage == "remember" and not file:
        raise ValueError("Specify the earlier image directory with --file")
    if stage == "accept-image" and not (shot and file):
        raise ValueError("Supply --shot ID and --file PATH")
    if root.is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError("Create a private batch directory outside the studio checkout")
    with (root / ".batch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if stage == "remember":
            if (root / "images").exists():
                raise ValueError("Index previous artwork before generating new images")
            return artwork.remember(root, cfg, file)
        if stage in ("cloud", "work-cloud", "write-cloud", "write", "run"):
            if not (root / "profile.json").exists() and (root / "plan.json").exists():
                raise ValueError("An unrelated plan exists. Use a fresh batch directory.")
            batch.write_once(root / "profile.json", cfg)
            if stage == "cloud":
                return cloud.dispatch(root, cfg, limit)
            if stage == "work-cloud":
                return cloud.work(root, cfg, file)
            if stage == "write-cloud":
                # The older page-at-a-time command must respect the same review gate.
                role = "prompt_writer" if (root / "scripted.json").exists() else "script_writer"
                progress = cloud_writer.advance(root, cfg, role=role)
                if progress["stage"] == "scripts_complete":
                    progress = cloud.dispatch(root, cfg, limit=None)
                return {**progress, **status(root, cfg)}
            if (root / "cloud").exists() and not (root / "written.json").exists():
                raise ValueError("Resume the batch with cloud first")
            if (root / "astra").exists() and not (root / "written.json").exists():
                raise ValueError("Resume the native Astra agent with write-cloud first")
            planning.write(root, cfg, limit)
            if stage == "write":
                return status(root, cfg)
        target = cloud.image_target(root, cfg)
        if stage == "accept-image":
            artwork.ingest(root, cfg, shot, file, stop_after=target)
            return {"accepted": shot}
        if stage == "next-images":
            return artwork.next_images(root, cfg, limit or 1, stop_after=target)
        if stage == "images-cloud":
            return artwork.cloud_request(root, cfg, limit or 1, stop_after=target)
        items = planning.ready(root, cfg)
        if stage in ("images", "run"):
            if cfg["image_source"] == "api":
                artwork.generate(root, cfg, limit)
            else:
                page = artwork.next_images(root, cfg, 1, stop_after=target)
                if page["requests"]:
                    return {"stage": "waiting_for_gpt_image", **page}
            if stage == "images":
                return status(root, cfg)
        if target < cfg["count"] * cfg["shots"]:
            if stage == "run":
                return {"stage": "preview_complete", "target": target}
            raise ValueError("Finish the image preview before narration or rendering")
        artwork.materialize(root, cfg, items)
        selected = [i for i in items if not ids or i["id"] in ids]
        if stage == "finish" and (root / "cloud").exists():
            if not narration.complete(root, items):
                raise ValueError("Complete the Gemini narration assignment before rendering")
        elif stage in ("voice", "run", "finish"):
            narration.run(root, selected, cfg)
        if stage in ("render", "run", "verify", "finish"):
            for item in selected:
                try:
                    export(root, cfg, item, verify=stage == "verify")
                except Exception as exc:
                    raise RuntimeError(f"{item['id']}: {exc}") from exc
        if stage == "finish":
            cloud.checkpoint(root / "finished.json", cloud.delivery(root, cfg))
            return {"stage": "complete", **status(root, cfg)}
        return status(root, cfg)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="Private batch directory with brief.json")
    parser.add_argument("stage", choices=STAGES)
    parser.add_argument("--ids", nargs="+", default=[])
    parser.add_argument("--limit", type=int, help="For cloud, first N shots in total. Otherwise maximum groups or requests")
    parser.add_argument("--shot")
    parser.add_argument("--file", type=Path)
    args = parser.parse_args()
    try:
        result = execute(args.folder, args.stage, limit=args.limit, ids=args.ids,
                         shot=args.shot, file=args.file)
    except HTTPError as exc:
        error = "Quota or rate limit" if exc.code == 429 else f"HTTP {exc.code}"
        sys.exit(json.dumps({"error": error, "stage": args.stage}))
    except Exception as exc:
        sys.exit(json.dumps({"error": str(exc), "stage": args.stage}))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
