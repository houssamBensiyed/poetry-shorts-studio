import base64
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from urllib.request import Request, urlopen


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def signature(value):
    return digest(json.dumps(value, sort_keys=True, ensure_ascii=False).encode())


def normal(text):
    return " ".join(re.findall(r"\w+", text.casefold()))


def read(path):
    return json.loads(Path(path).read_text())


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def post(url, payload, headers):
    request = Request(url, data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json", **headers})
    with urlopen(request, timeout=300) as response:
        return json.load(response)


def openai(route, payload):
    return post("https://api.openai.com/v1/" + route, payload,
                {"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]})


def decode(value):
    return base64.b64decode(value, validate=True)


def media(*args, cwd=None):
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *map(str, args)],
                   cwd=cwd, check=True)


def scenes(job):
    items = read(job / "script/script.json")["scenes"]
    if not isinstance(items, list) or not items:
        raise ValueError("Script requires at least one scene")
    for scene in items:
        for key in ("voice", "content"):
            if not isinstance(scene[key], str) or not scene[key].strip():
                raise ValueError(f"Each scene needs {key}")
    return items


def pause_marks(scene):
    """Map unique text anchors to character offsets in the original narration."""
    pauses = scene.get("speech_pauses", {})
    if not isinstance(pauses, dict):
        raise ValueError("speech_pauses must map phrases to short or linger")
    marks = {}
    for phrase, kind in pauses.items():
        if not phrase.strip() or kind not in ("short", "linger"):
            raise ValueError("Use a nonempty phrase and a short or linger pause")
        matches = list(re.finditer(r"(?<!\S)" + re.escape(phrase) + r"(?=\s)", scene["voice"].strip()))
        if len(matches) != 1 or matches[0].end() in marks:
            raise ValueError(f"Pause needs one unique phrase inside the line: {phrase}")
        marks[matches[0].end()] = kind
    return marks
