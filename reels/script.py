from . import astra
from .common import pause_marks, save
from .piano import library


def run(brief, out, exclude_cues=()):
    direction = """Write a short vertical reel for the supplied audience and duration.
Open with a specific curiosity hook, build through distinct visual beats, then pay off
the opening promise. Write for the ear. Omit invented facts, statistics and filler.
Return JSON with title, social_caption, narrator, performance_direction, piano_cue and scenes.
Write short, specific performance_direction for an actor. Describe the initial emotion,
the thought that changes it, one word or phrase to stress, the pause and the feeling
to hold back at the end. Keep all acting directions out of the spoken lines.
For poetry, allow around 100 spoken words per minute. Use literary phrasing and
one clear image per breath. Let ordinary early details flow, with a brief catch in
the voice when their meaning changes. Reserve the longest silence for the final line.
Choose where the narrator goes quiet and which feeling returns after the pause.
For a deliberate beat inside a spoken line, add a pause object to the scene's pauses array.
Set phrase to a unique exact phrase (including punctuation), and kind to "short" or "linger".
Use an empty array for most scenes. Never mark a line ending.
Choose a piano_cue for the feeling beneath the final line and the pace of the voice. Respect cue exclusions in the brief.
Set narrator to "female" when the protagonist is a woman or girl and "male" otherwise.
Follow explicit casting choices in the brief. Spell out numbers for speech. Each scene has voice (exact spoken
words) and content (visible subject, action and setting only). Leave visual style
to the art director. Keep each beat to one short spoken sentence."""
    cues = library()
    for key in set(exclude_cues):
        if key not in cues:
            raise ValueError(f"Unknown piano cue: {key}")
        del cues[key]
    if not cues:
        raise ValueError("No piano cues left in this selection")
    direction += "\nPiano library\n" + "\n".join(f"{k} — {v['mood']}" for k, v in cues.items())
    pause = astra.record(phrase=astra.TEXT, kind={"type": "string", "enum": ["short", "linger"]})
    scene = astra.record(voice=astra.TEXT, content=astra.TEXT, pauses=astra.array(pause))
    schema = astra.record(title=astra.TEXT, social_caption=astra.TEXT, narrator=astra.CAST,
                          performance_direction=astra.TEXT, piano_cue=astra.TEXT, scenes=astra.array(scene))
    script = astra.write(direction + "\nDo not use tools. Write an original GPT Image prompt in each content field."
                         + "\nBrief\n" + brief, schema)
    if not isinstance(script.get("social_caption"), str) or not script.get("scenes"):
        raise ValueError("Incomplete script response")
    if script.get("narrator") not in ("male", "female"):
        raise ValueError("Expected a male or female narrator")
    if not isinstance(script.get("performance_direction"), str) or not script["performance_direction"].strip():
        raise ValueError("Missing performance direction")
    if script.get("piano_cue") not in cues:
        raise ValueError("Expected a cue ID from the piano library")
    for scene in script["scenes"]:
        if not all(isinstance(scene.get(k), str) and scene[k].strip() for k in ("voice", "content")):
            raise ValueError("Incomplete scene")
        pauses = scene.pop("pauses", [])
        if pauses:
            scene["speech_pauses"] = {p["phrase"]: p["kind"] for p in pauses}
            if len(scene["speech_pauses"]) != len(pauses):
                raise ValueError("Repeated pause anchor")
        pause_marks(scene)
    save(out / "script.json", script)
