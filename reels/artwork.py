"""Save individual GPT Image outputs and reject repeated or visually similar paintings."""
from contextlib import closing
import io
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from . import batch, footage, planning
from .common import decode, openai, read

MODEL = "gpt-image-1.5"


def fingerprint(data, *, library=False):
    import numpy as np
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(data)) as source:
        if source.format not in (("PNG", "JPEG") if library else ("PNG",)) or getattr(source, "is_animated", False):
            raise ValueError("Expected a single PNG image")
        source.load()
        rgb = source.convert("RGB")
    # Compare both decoded pixels and a low-frequency perceptual hash. Include
    # a reflected view so horizontal flips cannot count as fresh compositions.
    gray = rgb.convert("L").resize((32, 32), Image.Resampling.LANCZOS)
    basis = np.cos(np.pi / 32 * np.arange(8)[:, None] * (np.arange(32) + .5))

    def phash(view):
        spectrum = (basis @ np.asarray(view, dtype=float) @ basis.T).ravel()[1:]
        return int.from_bytes(np.packbits(spectrum > np.median(spectrum)).tobytes(), "big") >> 1

    return (planning.digest(data), planning.digest(rgb.tobytes()), phash(gray),
            phash(ImageOps.mirror(gray)), rgb.size)


def database(root, cfg):
    # Sibling batches for the same handle share only fingerprints and opaque IDs.
    channel = planning.digest(cfg["handle"].lstrip("@").casefold().encode())[:20]
    db = sqlite3.connect(root.parent / f".studio-{channel}.sqlite3", timeout=60)
    db.execute("CREATE TABLE IF NOT EXISTS images (owner TEXT PRIMARY KEY, file TEXT UNIQUE, "
               "pixels TEXT UNIQUE, perceptual INTEGER, flipped INTEGER)")
    db.execute("CREATE TABLE IF NOT EXISTS bands (bucket INTEGER, owner TEXT)")
    db.execute("CREATE INDEX IF NOT EXISTS by_bucket ON bands(bucket)")
    return db


def bands(value):
    # Six disjoint sections: hashes <=5 bits apart share at least one section.
    return [(i << 11) | ((value >> (i * 11)) & 2047) for i in range(6)]


def owner(root, shot):
    return planning.signature([str(root), shot["id"], shot["prompt"]])


class DuplicateImage(ValueError):
    pass


def reserve(db, key, hashes):
    file, pixels, visual, flipped = hashes[:4]
    with db:
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("SELECT file FROM images WHERE owner=?", (key,)).fetchone()
        if previous:
            if previous[0] != file:
                raise ValueError("An accepted image is missing or changed. Restore it before resuming.")
            return
        # A 63-bit Hamming distance of five or less is treated as a near match.
        if db.execute("SELECT 1 FROM images WHERE file=? OR pixels=?", (file, pixels)).fetchone():
            raise DuplicateImage("Duplicate image. Generate a fresh composition for this prompt.")
        nearby = db.execute("SELECT perceptual, flipped FROM bands JOIN images USING(owner) "
                            "WHERE bucket IN (?,?,?,?,?,?)", bands(visual))
        if any(min((a ^ visual).bit_count(), (b ^ visual).bit_count()) <= 5 for a, b in nearby):
            raise DuplicateImage("Near-duplicate image. Generate a fresh composition for this prompt.")
        db.execute("INSERT INTO images VALUES (?,?,?,?,?)", (key, file, pixels, visual, flipped))
        db.executemany("INSERT INTO bands VALUES (?,?)",
                       [(b, key) for b in set(bands(visual) + bands(flipped))])


def remember(root, cfg, folder):
    """Index previous originals locally without copying or uploading any artwork."""
    if not folder.is_dir():
        raise ValueError("Supply --file with an existing directory of earlier paintings")
    processed = 0
    with closing(database(root, cfg)) as db:
        for path in folder.rglob("*"):
            if path.suffix.lower() not in (".png", ".jpg", ".jpeg") or not path.is_file():
                continue
            data = path.read_bytes()
            hashes = fingerprint(data, library=True)
            try:
                reserve(db, "prior:" + hashes[0], hashes)
            except DuplicateImage:
                pass
            processed += 1
    return {"prior_files_checked": processed}


def references(root, cfg, shot):
    refs = list(cfg["references"])
    if "previous" in shot:
        key = shot["previous"]
        if not shot["index"] or key != f"{shot['video']}-{shot['index']:04d}":
            raise ValueError("Invalid same-video continuity link")
        prior = planning.checked_shot(root, cfg, key)
        path, receipt = paths(root, prior)
        if not path.is_file() or not receipt.is_file():
            raise ValueError(f"Accept the previous frame {key} first")
        saved = read(receipt)
        if any(saved.get(k) != v for k, v in prior.items()) or planning.digest(path.read_bytes()) != saved["sha256"]:
            raise ValueError(f"Changed previous frame {key}")
        refs.append(str(path))
    return refs


def api_image(root, cfg, shot):
    values = {"model": MODEL, "prompt": shot["prompt"], "quality": cfg["quality"],
              "size": cfg["size"], "output_format": "png"}
    refs = [Path(p).read_bytes() for p in references(root, cfg, shot)]
    result = (footage.reference_edit(values, refs) if refs
              else openai("images/generations", values))
    return decode(result["data"][0]["b64_json"])


def shots(root):
    return read(root / "image-prompts.json")


def paths(root, shot):
    folder = root / "images" / shot["video"]
    return folder / (shot["id"] + ".png"), folder / (shot["id"] + ".json")


def pending(root, cfg, db, shot):
    """Repair an interrupted import locally before requesting another generation."""
    path, receipt = paths(root, shot)
    partial = path.with_suffix(".pending")
    if partial.is_file():
        accept(root, cfg, db, shot, partial.read_bytes())
    if path.is_file() and receipt.is_file():
        return False
    if receipt.exists() or path.exists() or db.execute(
            "SELECT 1 FROM images WHERE owner=?", (owner(root, shot),)).fetchone():
        # Recover lost hard links or receipts, but never replace a previously
        # reserved painting with a new model result.
        original = root / "jobs" / shot["video"] / "footage" / path.name
        if not path.exists() and original.is_file() and receipt.is_file():
            if planning.digest(original.read_bytes()) == read(receipt)["sha256"]:
                os.link(original, path)
                return False
        if path.is_file() and not receipt.exists():
            saved = db.execute("SELECT file FROM images WHERE owner=?", (owner(root, shot),)).fetchone()
            data = path.read_bytes()
            if saved and saved[0] == planning.digest(data):
                accept(root, cfg, db, shot, data)
                return False
        raise ValueError(f"Missing image or receipt for {shot['id']}. Restore the original before resuming.")
    return True


def next_images(root, cfg, limit, *, stop_after=None):
    marker = planning.check_marker(root, cfg)
    with closing(database(root, cfg)) as db:
        return page(root, cfg, db, marker, limit, stop_after)


def page(root, cfg, db, marker, limit, stop_after):
    requests = []
    refs = list(cfg["references"])
    for index, (key, checksum) in enumerate(marker["episodes"].items()):
        offset = index * cfg["shots"]
        if stop_after is not None and offset >= stop_after:
            break
        done = root / "images" / key / ".complete"
        # Directory entries change when an image or receipt is removed. Never
        # trust the completion hint at the final handoff (checked below).
        if done.is_file() and done.stat().st_mtime_ns >= done.parent.stat().st_mtime_ns:
            continue
        item = planning.checked_episode(root, key, checksum)
        for shot in planning.prompts(cfg, [item]):
            if stop_after is not None and offset + shot["index"] >= stop_after:
                break
            if pending(root, cfg, db, shot):
                if "previous" in shot:
                    if requests:
                        limit = len(requests)
                        break
                    refs = references(root, cfg, shot)
                    limit = 1
                requests.append(shot)
                if len(requests) == limit:
                    break
        if len(requests) == limit:
            break
    if not requests:
        # Validate every accepted shot before a preview or stage can succeed.
        for shot in planning.prompts(cfg, planning.ready(root, cfg))[:stop_after]:
            if pending(root, cfg, db, shot):
                (paths(root, shot)[0].parent / ".complete").unlink(missing_ok=True)
                return page(root, cfg, db, marker, limit, stop_after)
            check_image(root, db, shot)
    return {"references": refs, "size": cfg["size"], "quality": cfg["quality"],
            "requests": requests}


def cloud_request(root, cfg, limit, *, stop_after=None):
    """Give the image agent exact prompts and references without filling the parent chat."""
    if cfg["image_source"] != "codex":
        raise ValueError("images-cloud requires image_source codex")
    if limit > 4:
        raise ValueError("Request at most four shots per page")
    group = next_images(root, cfg, limit, stop_after=stop_after)
    if not group["requests"]:
        return {"stage": "images_complete"}
    packet = {"agent": "image_generator", "tool": "GPT Image", "batch": str(root),
              "checkout": str(Path(__file__).resolve().parents[1]), "aspect": cfg["aspect"],
              "quality": group["quality"], "references": group["references"], "requests": group["requests"]}
    folder = root / "image-requests"
    folder.mkdir(exist_ok=True)
    path = folder / f"{planning.signature(packet)}.json"
    batch.write_once(path, packet)
    return {"stage": "waiting_for_gpt_image", "agent": packet["agent"], "tool": packet["tool"],
            "request": str(path), "shots": [shot["id"] for shot in group["requests"]]}


def accept(root, cfg, db, shot, data):
    if "previous" in shot:
        references(root, cfg, shot)
    path, receipt = paths(root, shot)
    hashes = fingerprint(data)
    width, height = hashes[-1]
    if (width > height) != (cfg["format"] == "long") or width == height:
        raise ValueError(f"Expected {cfg['aspect']} orientation for {shot['id']}")
    entry = {**shot, "image": path.name, "sha256": hashes[0], "pixels": hashes[1],
             "perceptual": hashes[2], "flipped": hashes[3],
             "model": MODEL if cfg["image_source"] == "api" else "GPT Image via Codex"}
    if receipt.exists() and read(receipt) != entry:
        raise ValueError("This scene already has an accepted image")
    if path.exists() and planning.digest(path.read_bytes()) != hashes[0]:
        raise ValueError("Restore the original accepted file before continuing")
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".pending")
    if partial.exists() and planning.digest(partial.read_bytes()) != hashes[0]:
        raise ValueError("Resume the interrupted image import first")
    with TemporaryDirectory(dir=path.parent) as tmp:
        temp = Path(tmp) / "image.png"
        temp.write_bytes(data)
        temp.replace(partial)
        try:
            reserve(db, owner(root, shot), hashes)
        except ValueError:
            partial.unlink()
            raise
        if not path.exists():
            os.link(partial, path)
        batch.write_once(receipt, entry)
        partial.unlink()
    if all((path.parent / f"{shot['video']}-{i+1:04d}.json").is_file()
           for i in range(cfg["shots"])):
        (path.parent / ".complete").touch()


def generate(root, cfg, limit=None):
    if cfg["image_source"] != "api":
        raise ValueError("Use next-images and accept-image with the Codex GPT Image tool")
    with closing(database(root, cfg)) as db:
        calls = 0
        for shot in shots(root):
            if limit is not None and calls >= limit:
                break
            if not pending(root, cfg, db, shot):
                check_image(root, db, shot)
                continue
            data = api_image(root, cfg, shot)
            calls += 1
            try:
                accept(root, cfg, db, shot, data)
            except ValueError as exc:
                raise ValueError(f"{shot['id']}: {exc}") from exc


def ingest(root, cfg, name, file, *, stop_after=None):
    if cfg["image_source"] != "codex":
        raise ValueError("This batch is configured for the GPT Image API")
    shot = planning.checked_shot(root, cfg, name)
    if stop_after is not None:
        offset = planning.ids(cfg).index(shot["video"]) * cfg["shots"] + shot["index"]
        if offset >= stop_after:
            raise ValueError("Shot exceeds the authorised image preview")
    with closing(database(root, cfg)) as db:
        accept(root, cfg, db, shot, file.read_bytes())


def check_image(root, db, shot):
    path, receipt = paths(root, shot)
    info = read(receipt)
    if (any(info.get(k) != v for k, v in shot.items()) or path.name != info["image"]
            or not path.is_file() or path.is_symlink() or receipt.is_symlink()):
        raise ValueError(f"Missing or mismatched image: {shot['id']}")
    key = owner(root, shot)
    saved = db.execute("SELECT file FROM images WHERE owner=?", (key,)).fetchone()
    data = path.read_bytes()
    if planning.digest(data) != info["sha256"]:
        raise ValueError(f"Image changed: {shot['id']}")
    if not saved:
        reserve(db, key, fingerprint(data))
    if saved and saved[0] != info["sha256"]:
        raise ValueError(f"Image receipt changed: {shot['id']}")
    return info


def materialize(root, cfg, items):
    queue = iter(shots(root))
    seen = set()
    with closing(database(root, cfg)) as db:
        for item in items:
            job = root / "jobs" / item["id"]
            folder = job / "footage"
            folder.mkdir(exist_ok=True)
            manifest = []
            for scene in item["scenes"]:
                shot = next(queue)
                if pending(root, cfg, db, shot):
                    raise ValueError(f"Finish all images first. Next missing shot: {shot['id']}")
                path, _ = paths(root, shot)
                info = check_image(root, db, shot)
                if info["sha256"] in seen:
                    raise ValueError(f"Duplicated image: {shot['id']}")
                seen.add(info["sha256"])
                target = folder / path.name
                if not target.exists():
                    os.link(path, target)
                elif not target.samefile(path):
                    raise ValueError(f"Footage changed: {shot['id']}")
                manifest.append({**info, "content": scene["content"]})
            batch.write_once(folder / "manifest.json", manifest)
