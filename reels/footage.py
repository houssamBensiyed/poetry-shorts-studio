import json
import os
from pathlib import Path
from urllib.request import Request, urlopen
from uuid import uuid4

from .common import decode, openai, read, save, scenes


def reference_edit(fields, references):
    boundary = uuid4().hex
    parts = []
    for key, value in fields.items():
        parts.append(f'Content-Disposition: form-data; name="{key}"\r\n\r\n{value}'.encode())
    for index, data in enumerate(references):
        ext, mime = ("png", "png") if data.startswith(b"\x89PNG") else ("jpg", "jpeg")
        header = (f'Content-Disposition: form-data; name="image[]"; filename="ref{index}.{ext}"\r\n'
                  f'Content-Type: image/{mime}\r\n\r\n')
        parts.append(header.encode() + data)
    marker = b"--" + boundary.encode()
    body = b"".join(marker + b"\r\n" + part + b"\r\n" for part in parts)
    request = Request("https://api.openai.com/v1/images/edits", data=body + marker + b"--\r\n",
                      headers={"Content-Type": f"multipart/form-data; boundary={boundary}",
                               "Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]})
    with urlopen(request, timeout=300) as response:
        return json.load(response)


def generate(style, content, out, index, references=()):
    template = style["template"]
    if template.count("{{CONTENT}}") != 1:
        raise ValueError("Style template must have exactly one {{CONTENT}} slot")
    prompt = template.replace("{{CONTENT}}", content)
    model = os.getenv("IMAGE_MODEL", "gpt-image-1.5")
    fields = {"model": model, "prompt": prompt, "size": "1024x1536",
              "quality": "medium", "output_format": "png"}
    if references:
        result = reference_edit(fields, references)
    else:
        result = openai("images/generations", fields)
    (out / f"{index}.png").write_bytes(decode(result["data"][0]["b64_json"]))
    return {"image": f"{index}.png", "model": model, "prompt": prompt, "content": content}


def run(job, style_path, out, sample=None):
    style = read(style_path)
    references = []
    for filename in style.get("references", []):
        if Path(filename).name != filename or Path(filename).suffix.lower() not in (".jpg", ".jpeg"):
            raise ValueError("Use JPEG reference filenames beside the style JSON")
        data = (Path(style_path).parent / filename).read_bytes()
        (out / filename).write_bytes(data)
        references.append(data)
    contents = [sample] if sample else [s["content"] for s in scenes(job)]
    manifest = [generate(style, content, out, i, references) for i, content in enumerate(contents)]
    save(out / "manifest.json", manifest)
    save(out / "style.json", style)
