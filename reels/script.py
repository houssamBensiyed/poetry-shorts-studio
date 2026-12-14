import json
import os
from .common import openai, pause_marks, save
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
For a deliberate beat inside a spoken line you may add speech_pauses to its scene.
Map a unique exact phrase (including punctuation) to "short" for a distinct pause or
"linger" for a slight hesitation. Example: {"voice":"The books, the records.",
"speech_pauses":{"books,":"short"}}. Leave most lines unmarked. Never mark a line ending.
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
    result = openai("chat/completions", {
        "model": os.getenv("SCRIPT_MODEL", "gpt-4.1-mini"),
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": direction},
                     {"role": "user", "content": brief}]})
    script = json.loads(result["choices"][0]["message"]["content"])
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
        pause_marks(scene)
    save(out / "script.json", script)
