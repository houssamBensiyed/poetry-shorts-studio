import base64
import json
import os
import subprocess
from pathlib import Path
from urllib.request import Request, urlopen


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
