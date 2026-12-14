import json
import os
from .common import openai, save


def run(brief, out):
    direction = """Write a short vertical reel for the supplied audience and duration.
Open with a specific curiosity hook, build through distinct visual beats, then pay off
the opening promise. Speak naturally. Omit invented facts, statistics and filler.
Return JSON with title, social_caption, narrator and scenes. Set narrator to
"female" when the protagonist is a woman or girl and "male" otherwise.
Follow explicit casting choices in the brief. Spell out numbers for speech. Each scene has voice (exact spoken
words) and content (visible subject, action and setting only). Leave visual style
to the art director. Keep each beat to one short spoken sentence."""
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
    for scene in script["scenes"]:
        if not all(isinstance(scene.get(k), str) and scene[k].strip() for k in ("voice", "content")):
            raise ValueError("Incomplete scene")
    save(out / "script.json", script)
