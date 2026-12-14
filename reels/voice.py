import json
import os
import subprocess
from urllib.parse import quote
from .common import decode, post, save, scenes


def synthesize(text):
    voice = quote(os.environ["ELEVENLABS_VOICE_ID"], safe="")
    result = post(f"https://api.elevenlabs.io/v1/text-to-speech/{voice}/with-timestamps",
                  {"text": text, "model_id": os.getenv("VOICE_MODEL", "eleven_multilingual_v2")},
                  {"xi-api-key": os.environ["ELEVENLABS_API_KEY"]})
    a = result["alignment"]
    words, token = [], []
    for char, start, end in zip(a["characters"], a["character_start_times_seconds"],
                                a["character_end_times_seconds"], strict=True):
        if char.isspace():
            token = []
        else:
            if not token:
                words.append({"text": "", "start": start})
            token.append(char)
            words[-1].update(text="".join(token), end=end)
    return decode(result["audio_base64"]), words


def run(job, out, adapter=None):
    tracks = []
    for i, scene in enumerate(scenes(job)):
        if adapter:
            path = out / f"{i}.wav"
            response = subprocess.run([adapter], input=json.dumps({
                "text": scene["voice"], "output_wav": str(path)}),
                text=True, capture_output=True, check=True, timeout=300)
            words = json.loads(response.stdout)["words"]
            if not path.is_file() or not path.stat().st_size or not words:
                raise ValueError("Voice adapter must write audio and return word timings")
        else:
            audio, words = synthesize(scene["voice"])
            path = out / f"{i}.mp3"
            path.write_bytes(audio)
        tracks.append({"audio": path.name, "words": words})
    save(out / "manifest.json", tracks)
