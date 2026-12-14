"""Generate one continuous reading and align the original English script locally."""
import io
import os
import re
import subprocess
import wave

from .common import decode, post, read, save, scenes

MODEL = "gemini-3.8-flash-tts"
PROFILES = {
    "male": ("en-gb-storyteller-1", "A young man in his twenties with a gentle Bristol accent. "
             "Keep the voice youthful, smooth and quietly charming, with a hint of a smile."),
    "female": ("en-gb-commercial-9", "A young woman in her twenties with a soft southern English accent. "
               "Warm, intimate and quietly expressive, speaking from her own experience."),
}
DIRECTION = (
    "Speak softly and clearly, as if telling a close friend a memory. "
    "Keep a natural British rhythm, about 125 words per minute. "
    "Give ordinary details room to land. Connect the lines without long gaps. "
    "Let the last thought fall away gently. Avoid a theatrical or sales cadence."
)


def synthesize(lines, voice, direction):
    transcript = "\n".join(lines)
    if len(lines) > 1:
        transcript = "\n".join(lines[:-1]) + "\n<short pause> " + lines[-1]
    response = post("https://generativelanguage.googleapis.com/v1beta/interactions", {
        "model": MODEL,
        "input": [{"type": "user_input", "content": [{
            "type": "text", "text": transcript,
            "annotations": [{"type": "speech_metadata", "style": direction}],
        }]}],
        "response_format": {"type": "audio"},
        "generation_config": {"speech_config": [{"voice": voice}]},
    }, {"x-goog-api-key": os.environ["GEMINI_API_KEY"]})
    chunks = [part for step in response["steps"] if step["type"] == "model_output"
              for part in step["content"] if part["type"] == "audio"]
    if len(chunks) != 1:
        raise ValueError("Expected one WAV recording from Gemini")
    return decode(chunks[0]["data"])


def aligner(lines):
    # Check the local model and dictionary before making any API request.
    from pocketsphinx import Decoder

    decoder = Decoder(lm=None, loglevel="ERROR")
    tokens = [word.strip(".,!?;:—“”‘’()[]\"").lower().replace("’", "'")
              for line in lines for word in line.split()]
    missing = sorted({token for token in tokens if not token or not decoder.lookup_word(token)})
    if missing:
        raise ValueError(f"Spell out these words for English alignment: {missing}")
    decoder.set_align_text(" ".join(tokens))
    return decoder, tokens


def align(recording, decoder, tokens):
    pcm = subprocess.check_output(
        ["ffmpeg", "-v", "error", "-i", "pipe:0", "-ar", "16000", "-ac", "1", "-f", "s16le", "-"],
        input=recording,
    )
    decoder.start_utt()
    decoder.process_raw(pcm, full_utt=True)
    decoder.end_utt()
    segments = [s for s in decoder.seg() if not s.word.startswith("<")]
    if [re.sub(r"\(\d+\)$", "", s.word) for s in segments] != tokens:
        raise ValueError("The recording could not be aligned to the complete script")
    return [(s.start_frame / 100, (s.end_frame + 1) / 100) for s in segments]


def split_recording(recording, lines, timings, out):
    with wave.open(io.BytesIO(recording)) as audio:
        rate = audio.getframerate()
        total = audio.getnframes()
        tracks = []
        word_index = 0
        for i, line in enumerate(lines):
            labels = line.split()
            start = audio.tell()
            words = []
            for label in labels:
                begin, end = timings[word_index]
                words.append({"text": label, "start": begin - start / rate, "end": end - start / rate})
                word_index += 1

            # Split in the silence between phrases, keeping the breath before the next line.
            stop = total
            if word_index < len(timings):
                next_start = timings[word_index][0]
                stop = round(rate * max(end, next_start - 0.18))
            path = out / f"{i}.wav"
            with wave.open(str(path), "wb") as clip:
                clip.setparams(audio.getparams())
                clip.writeframes(audio.readframes(stop - start))
                if word_index == len(timings):
                    # Hold the last caption for a beat after the last syllable.
                    silence = max(0, round(rate * (end + 1.0)) - total)
                    clip.writeframes(bytes(silence * audio.getsampwidth() * audio.getnchannels()))
            tracks.append({"audio": path.name, "words": words})
    save(out / "manifest.json", tracks)


def run(job, out):
    lines = [scene["voice"] for scene in scenes(job)]
    decoder, tokens = aligner(lines)
    narrator = read(job / "script/script.json").get("narrator", "male")
    if narrator not in PROFILES:
        raise ValueError("Use male or female for the script narrator")
    default_voice, character = PROFILES[narrator]
    voice = os.getenv("GEMINI_VOICE", default_voice)
    direction = os.getenv("GEMINI_DIRECTION", character + " " + DIRECTION)
    recording = synthesize(lines, voice, direction)
    split_recording(recording, lines, align(recording, decoder, tokens), out)
    save(out / "performance.json", {"model": MODEL, "voice": voice, "direction": direction})
