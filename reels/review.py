"""Review only story summaries and suspected matches before locking a cloud batch."""
from . import batch, planning
from .common import read, signature


def summaries(items):
    result = {}
    for item in items:
        words = [w for w in item["description"].split() if not w.startswith("#")]
        result[item["id"]] = item["title"] + " — " + " ".join(words[:28])
    return result


def history(root, cfg):
    """Load only compact indexes or older studio catalogs for this channel."""
    earlier = {}
    channel = cfg["handle"].lstrip("@").casefold()
    for folder in sorted(root.parent.iterdir()):
        if folder == root or folder.is_symlink() or not (folder / "scripted.json").is_file():
            continue
        fingerprints = {}
        if (folder / "story-index.json").is_file():
            index = read(folder / "story-index.json")
            if index["channel"] != channel:
                continue
            stories = index["stories"]
            fingerprints = index.get("narration", {})
        elif (folder / "settings.json").is_file() and (folder / "reels.json").is_file():
            if read(folder / "settings.json")["handle"].lstrip("@").casefold() != channel:
                continue
            stories = summaries(read(folder / "reels.json"))
        else:
            continue
        marker = read(folder / "scripted.json")
        if list(stories) != list(marker["episodes"]):
            raise ValueError(f"Story index does not match {folder.name}")
        for name, text in stories.items():
            earlier[f"prior_{len(earlier)}"] = (text, folder, name, marker["episodes"][name],
                                               fingerprints.get(name))
    return channel, earlier


def historical_script(entry):
    text, folder, name, checksum, _ = entry
    path = folder / "scripts" / f"{name}.json"
    if path.resolve().parent != folder / "scripts":
        raise ValueError("Invalid historical script path")
    item = read(path)
    if signature(item) != checksum or summaries([item]).get(name) != text:
        raise ValueError("Historical script changed")
    return item


def archive(root, folder, names):
    """Resume safely if interrupted while moving rejected drafts and their outlines."""
    for name in names:
        outline = root / "outlines" / name
        if outline.exists():
            outline.rename(folder / name)
        path = root / "scripts" / f"{name}.json"
        if not (folder / path.name).exists():
            path.rename(folder / path.name)
    (root / "drafted.json").unlink()
    return {"stage": "rewrite", "ids": names}


def advance(root, cfg):
    if (root / "scripted.json").exists():
        return {"stage": "stage_complete", "agent": "story_reviewer"}
    draft = root / "drafted.json"
    if not draft.exists():
        raise ValueError("Finish the pending script drafts before review")
    marker = read(draft)
    names = planning.ids(cfg)
    folder = root / "reviews" / signature(marker)
    folder.mkdir(parents=True, exist_ok=True)
    retry = folder / "rewrite.json"
    if retry.exists():
        rejected = read(retry)
        if not rejected or not set(rejected).issubset(names):
            raise ValueError("Invalid rewrite checkpoint")
        return archive(root, folder, rejected)

    scripts = {k: read(root / "scripts" / f"{k}.json") for k in names}
    if marker != planning.receipt(cfg, list(scripts.values())):
        raise ValueError("Drafts changed during review")
    current = summaries(scripts.values())
    channel, earlier = history(root, cfg)
    fingerprints = {k: planning.narration_key(s) for k, s in scripts.items()}
    # Exact repeats need no extra model call. Open a historical script only
    # on a hit to check that the stored index still matches its contents.
    by_hash = {entry[4]: entry for entry in earlier.values() if entry[4]}
    repeated = []
    for name, key in fingerprints.items():
        if key in by_hash:
            if planning.narration_key(historical_script(by_hash[key])) != key:
                raise ValueError("Historical narration index changed")
            repeated.append(name)
    if repeated:
        batch.write_once(retry, repeated)
        return archive(root, folder, repeated)
    index = {"earlier": {k: v[0] for k, v in earlier.items()}, "current": current}
    # Keep a new screen separate if another production finished during review.
    screen = folder / signature(index)
    screen.mkdir(exist_ok=True)
    source = screen / "summaries.json"
    batch.write_once(source, index)
    candidates = screen / "candidates.json"
    if not candidates.exists():
        return {"stage": "screen", "source": str(source), "answer": str(candidates)}
    pairs = read(candidates)
    if not isinstance(pairs, list):
        raise ValueError("Expected a list of candidate pairs")
    rejected = set()
    for pair in pairs:
        if not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(k, str) for k in pair):
            raise ValueError("Expected [earlier_id, current_id]")
        old, new = pair
        if new not in scripts or (old not in earlier and old not in names[:names.index(new)]):
            raise ValueError("Compare an earlier story to a later draft")
        if new in rejected:
            continue
        comparison = screen / f"pair-{signature(pair)}.json"
        verdict = comparison.with_suffix(".decision.json")
        if not verdict.exists() or not comparison.exists():
            previous = historical_script(earlier[old]) if old in earlier else scripts[old]
            batch.write_once(comparison, {k: [s["voice"] for s in item["scenes"]]
                                          for k, item in [(old, previous), (new, scripts[new])]})
            return {"stage": "compare", "source": str(comparison), "answer": str(verdict)}
        decision = read(verdict)
        if decision not in ("duplicate", "distinct"):
            raise ValueError("Decision must be duplicate or distinct")
        if decision == "duplicate":
            rejected.add(new)
    if rejected:
        batch.write_once(retry, sorted(rejected))
        return archive(root, folder, sorted(rejected))
    batch.write_once(root / "story-index.json", {"channel": channel, "stories": current,
                                                "narration": fingerprints})
    batch.write_once(root / "scripted.json", marker)
    return {"stage": "stage_complete", "agent": "story_reviewer", "output": str(root / "scripted.json")}
