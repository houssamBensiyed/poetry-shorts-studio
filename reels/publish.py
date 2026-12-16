import base64
import hashlib
import os
from urllib.request import Request, urlopen
import json
from .common import digest, read, save, post

MUTATION = """mutation Publish($input: CreatePostInput!) {
  createPost(input: $input) {
    ... on PostActionSuccess { post { id } }
    ... on MutationError { message }
  }
}"""


def run(job, channel, organization, mode, instagram):
    if mode not in ("draft", "queue") or not channel.strip() or not organization.strip():
        raise ValueError("Specify a Buffer channel, organization and draft or queue mode")
    video = job / "render/reel.mp4"
    if video.is_symlink() or not video.is_file() or not video.stat().st_size:
        raise ValueError("Expected a completed video")
    if video.stat().st_size > 100 * 1024**2:
        raise ValueError("Single-request Buffer upload supports files up to 100 MiB")
    data = video.read_bytes()
    check = job / "render/check.json"
    if check.exists() and read(check).get("sha256") != digest(data):
        raise ValueError("Unverified or changed video. Verify the studio export before publishing.")
    text = read(job / "script/script.json")["social_caption"]
    key = hashlib.sha256(channel.encode() + b"\0" + data).hexdigest()
    directory = job / "publish"
    directory.mkdir(exist_ok=True)
    receipt = directory / f"{key}.json"
    if receipt.exists():
        existing = read(receipt)
        if existing.get("post_id"):
            return existing
        raise ValueError(f"Previous post outcome unknown. Check Buffer before clearing {receipt}")
    bearer = {"Authorization": "Bearer " + os.environ["BUFFER_API_KEY"]}
    metadata = {"filename": video.name, "organizationId": organization}
    encoded = ",".join(k + " " + base64.b64encode(v.encode()).decode() for k, v in metadata.items())
    req = Request("https://uploads.buffer.com/uploads", data=data, headers={
        **bearer, "Tus-Resumable": "1.0.0", "Content-Type": "application/offset+octet-stream",
        "Upload-Length": str(len(data)), "Upload-Metadata": encoded})
    with urlopen(req, timeout=300) as response:
        asset = json.load(response)
    if asset.get("status") != "ready" or not asset.get("id"):
        raise ValueError("Buffer did not return a ready asset")
    payload = {"text": text, "channelId": channel, "mode": "addToQueue",
               "schedulingType": "automatic", "assets": [{"video": {"id": asset["id"]}}]}
    if instagram:
        payload["metadata"] = {"instagram": {"type": "reel"}}
    if mode == "draft":
        payload["saveToDraft"] = True
    state = {"asset_id": asset["id"], "channel": channel, "mode": mode}
    save(receipt, state)
    result = post("https://api.buffer.com", {"query": MUTATION, "variables": {"input": payload}}, bearer)
    action = (result.get("data") or {}).get("createPost") or {}
    if result.get("errors"):
        raise ValueError(f"Buffer reported an uncertain post outcome. Check Buffer and {receipt}")
    if action.get("message") and not action.get("post"):
        receipt.unlink()
        raise ValueError(action["message"])
    if not (action.get("post") or {}).get("id"):
        raise ValueError(f"Buffer returned no post ID. Check Buffer and {receipt}")
    state["post_id"] = action["post"]["id"]
    save(receipt, state)
    return state
