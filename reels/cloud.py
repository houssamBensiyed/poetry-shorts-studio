"""Assign one whole production stage to each Codex worker, with resumable local pages."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from . import artwork, astra, batch, cloud_writer, gemini, narration, planning, review
from .common import read, save, signature


def checkpoint(path, value):
    with TemporaryDirectory(dir=path.parent) as tmp:
        temp = Path(tmp) / "data.json"
        save(temp, value)
        temp.replace(path)


def delivery(root, cfg):
    """Identify the verified files without re-reading gigabytes on the next status check."""
    videos = {}
    for name in planning.ids(cfg):
        info = (root / "videos" / f"{name}.mp4").stat()
        videos[name] = [info.st_size, info.st_mtime_ns]
    return {"plan": read(root / "written.json")["plan"], "videos": videos}


def image_target(root, cfg, limit=None):
    """A preview covers the first N shots in the plan, even across worker restarts."""
    total = cfg["count"] * cfg["shots"]
    path = root / "cloud/image-target.json"
    if limit is not None:
        if limit > total or cfg["image_source"] != "codex":
            raise ValueError("Use a cloud preview limit within the native image queue")
        checkpoint(path, limit)
    return read(path) if path.exists() else total


def assignment(root, cfg, role):
    """Only paths to the previous stage's artifacts cross the parent conversation."""
    job = {"agent": role, "batch": str(root), "checkout": str(Path(__file__).resolve().parents[1]),
           "profile": signature(cfg), "videos": cfg["count"], "shots": cfg["count"] * cfg["shots"]}
    if role == "script_writer":
        job.update(model=astra.MODEL, source=str(root / "brief.json"), output=str(root / "scripts"))
    elif role == "story_reviewer":
        job.update(model=astra.MODEL, source=str(root / "drafted.json"), output=str(root / "scripted.json"))
    elif role == "prompt_writer":
        job.update(model=astra.MODEL, source=str(root / "scripts"), receipt=str(root / "scripted.json"),
                   output=str(root / "image-prompts.json"))
    elif role == "image_generator" and cfg["image_source"] == "codex":
        job.update(tool="GPT Image", source=str(root / "image-prompts.json"),
                   references=list(cfg["references"]), output=str(root / "images"),
                   target=image_target(root, cfg))
    elif role == "gemini_narrator":
        job.update(tool=gemini.MODEL, source=str(root / "plan.json"), output=str(root / "jobs"))
    else:
        raise ValueError("Unknown or incompatible agent")
    return job


def job_path(root, job):
    name = job["agent"]
    if "target" in job:
        name += f"-{job['target']}"
    return root / "cloud" / f"{name}.json"


def dispatch(root, cfg, limit):
    """Parent entry point. Repeated checks return the same job until its gate closes."""
    (root / "cloud").mkdir(exist_ok=True)
    target = image_target(root, cfg, limit)
    if (root / "written.json").exists():
        planning.ready(root, cfg)
        if (root / "finished.json").is_file():
            try:
                if read(root / "finished.json") == delivery(root, cfg):
                    return {"stage": "complete", "videos": cfg["count"], "output": str(root / "videos")}
            except FileNotFoundError:
                pass  # A missing export can be relinked by finish.
        if artwork.next_images(root, cfg, 1, stop_after=target)["requests"]:
            if cfg["image_source"] == "api":
                return {"stage": "api_images"}
            role = "image_generator"
        elif target < cfg["count"] * cfg["shots"]:
            return {"stage": "preview_complete", "target": target}
        elif all((root / "jobs" / name / "voice/manifest.json").is_file() for name in planning.ids(cfg)):
            return {"stage": "ready_to_finish"}
        else:
            role = "gemini_narrator"
    elif (root / "scripted.json").exists():
        role = "prompt_writer"
    elif (root / "drafted.json").exists():
        role = "story_reviewer"
    else:
        role = "script_writer"
    job = assignment(root, cfg, role)
    path = job_path(root, job)
    batch.write_once(path, job)
    return {"stage": "delegate", "agent": role, "job": str(path), "source": job["source"],
            "output": job["output"], **{k: job[k] for k in ("model", "tool", "target") if k in job}}


def writer_page(root, pending):
    """Save common instructions and schema once, returning only changing data per page."""
    packet = read(pending["request"])
    instructions, _, raw = packet["prompt"].rpartition("\n")
    data = json.loads(raw)
    # The same writer retains earlier pages. Its full title history remains in scripts/.
    if "recent_titles_to_avoid" in data:
        data["recent_titles_to_avoid"] = data["recent_titles_to_avoid"][-5:]
    shared = {key: data.pop(key) for key in ("channel", "brief", "format", "duration_seconds",
              "words_per_minute", "aspect", "voice_direction", "catalog_size", "music_choices")
              if key in data}
    guide = {"instructions": instructions, "defaults": shared, "schema": packet["schema"]}
    path = root / "cloud" / f"guide-{signature(guide)[:16]}.json"
    batch.write_once(path, guide)
    return {"stage": "write", "guide": str(path), "answer": pending["answer"], "data": data}


def work(root, cfg, path):
    """The assigned worker calls this locally until its own stage is complete."""
    if not path or path.is_symlink() or path.resolve().parent != root / "cloud":
        raise ValueError("Supply the assigned cloud job with --file")
    path = path.resolve()
    job = read(path)
    role = job["agent"]
    if job != assignment(root, cfg, role) or path != job_path(root, job):
        raise ValueError("Stale or modified cloud job. Resume from cloud.")
    if role == "story_reviewer":
        return review.advance(root, cfg)
    if role == "gemini_narrator":
        if image_target(root, cfg) < job["shots"]:
            raise ValueError("Finish the image preview before narration")
        items = planning.ready(root, cfg)
        artwork.materialize(root, cfg, items, verify=True)
        narration.run(root, items, cfg)
        if any(not (root / "jobs" / item["id"] / "voice/manifest.json").is_file() for item in items):
            raise ValueError("Gemini narration incomplete")
    elif role == "image_generator":
        packet = artwork.cloud_request(root, cfg, 1, stop_after=job["target"])
        if packet["stage"] != "images_complete":
            return {"stage": "illustrate", "request": packet["request"], "shots": packet["shots"]}
    else:
        if role == "prompt_writer" and not (root / "scripted.json").exists():
            raise ValueError("Finish the full script stage before writing prompts")
        if not (root / "written.json").exists():
            progress = cloud_writer.advance(root, cfg, role=role)
            if progress["stage"] == "waiting_for_astra":
                return writer_page(root, progress)
    return {"stage": "stage_complete", "agent": role, "output": job["output"]}
