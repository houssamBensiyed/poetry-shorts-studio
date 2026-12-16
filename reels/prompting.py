"""Astra's visual pass. Only a matching shot ID and scene description can be added."""
import json

from . import astra, batch
from .common import normal, read, signature


def shot_id(script, index):
    return f"{script['id']}-{index+1:04d}"


def groups(cfg, scripts, sections):
    # A long section gets the preceding composition as continuity context.
    for script in scripts:
        episodes = [script]
        for part in range(sections):
            first = cfg["shots"] * part // sections
            end = cfg["shots"] * (part + 1) // sections
            yield episodes, first, end


def instruction(cfg, episodes, first, end, known):
    context = {"channel": cfg["channel"], "brief": cfg["brief"], "aspect": cfg["aspect"],
               "episodes": []}
    ids = []
    for script in episodes:
        shots = []
        for i in range(first, end):
            key = shot_id(script, i)
            if key not in known:
                shots.append({"id": key, "voice": script["scenes"][i]["voice"]})
                ids.append(key)
        if shots:
            anchors = [known[shot_id(script, i)] for i in sorted({0, first-1, end-1})
                       if i >= 0 and shot_id(script, i) in known]
            context["episodes"].append({"title": script["title"], "narrator": script["narrator"],
                                        "continuity": anchors, "shots": shots})
    if not ids:
        return [], ""
    return ids, """Write one distinct GPT Image scene description per supplied shot ID in order.
Use the narration as the story. Return id, content and reference for each shot.
Use reference "previous" only when this shot relies on the preceding image for character, object
or setting continuity. Use "none" for independent scenes and always for the first shot (-0001).
Preserve the IDs exactly.
Aim for 35 to 50 words per prompt. Include the subject, action, setting, light and framing.
Maintain character details across a story, using available continuity examples. Vary the action,
viewpoint and composition at every cut. Give each episode distinct settings and visual motifs.
Keep the main gesture inside the central crop. Omit style boilerplate. Never request captions,
writing, logos, borders, panels or watermarks. Do not repeat or revise the narration.
""" + json.dumps(context, ensure_ascii=False)


def write(root, cfg, scripts, sections, writer, remaining):
    folder = root / "visuals"
    folder.mkdir(exist_ok=True)
    known, seen = {}, set()
    allowed = {shot_id(script, i) for script in scripts for i in range(len(script["scenes"]))}
    for path in folder.glob("*.json"):
        part = read(path)
        if path.stem != signature(part) or known.keys() & part.keys():
            raise ValueError("Visual prompt checkpoint changed or overlaps another group")
        for key, entry in part.items():
            entry = {"content": entry} if isinstance(entry, str) else entry
            if (key not in allowed or not isinstance(entry, dict)
                    or set(entry) - {"content", "reference"}
                    or not isinstance(entry.get("content"), str) or not normal(entry["content"])
                    or ("reference" in entry and (entry["reference"] != "previous" or key.endswith("-0001")))):
                raise ValueError(f"Invalid visual prompt checkpoint for {key}")
            known[key] = entry
            seen.add(normal(entry["content"]))
    if not known:
        # Recover prior combined answers if an older run paused mid-season.
        for path in (root / "writing").glob("*.json"):
            item = read(path)
            for i, scene in enumerate(item["scenes"]):
                known[shot_id(item, i)] = {k: scene[k] for k in ("content", "reference") if k in scene}
        if known:
            batch.write_once(folder / f"{signature(known)}.json", known)
            seen.update(normal(entry["content"]) for entry in known.values())
    if len(known) != len(seen):
        raise ValueError("Duplicate image prompt in saved work")
    for episodes, first, end in groups(cfg, scripts, sections):
        ids, prompt = instruction(cfg, episodes, first, end, known)
        if not ids:
            continue
        if remaining == 0:
            return None
        reply = writer(prompt, astra.PROMPTS)["items"]
        if remaining is not None:
            remaining -= 1
        if [row["id"] for row in reply] != ids:
            raise ValueError("Prompt writer returned the wrong shot IDs or order")
        accepted, rejected = {}, []
        for row in reply:
            key, content = row["id"], row["content"]
            normalized = normal(content)
            ref = row.get("reference")
            if (set(row) != {"id", "content", "reference"} or not normalized or normalized in seen
                    or ref not in ("none", "previous") or (ref == "previous" and key.endswith("-0001"))):
                rejected.append(key)
                continue
            accepted[key] = {"content": content}
            if ref == "previous":
                accepted[key]["reference"] = ref
            seen.add(normalized)
        if accepted:
            batch.write_once(folder / f"{signature(accepted)}.json", accepted)
            known.update(accepted)
        if rejected:
            raise ValueError(f"Duplicate image prompt or invalid content for {rejected}. Resume writing.")
    return [dict(script, scenes=[dict(scene, **known[shot_id(script, i)])
                                 for i, scene in enumerate(script["scenes"])])
            for script in scripts]
