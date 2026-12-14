"""Generate one continuous reading and align the original English script locally."""
import io
import os
import re
import subprocess
import wave

from .common import decode, pause_marks, post, read, save, scenes

MODEL = "gemini-3.8-flash-tts"
POETRY_VOICE = "en-gb-concierge-1"
PROFILES = {
    "male": (
        POETRY_VOICE,
        "Intimate, low-register spoken poetry for one listener at night. "
        "A clear resonant voice, mellow with a trace of huskiness. Read slowly and legato. "
        "Stretch the stressed vowel, then let each short phrase drift down in pitch. "
        "A small silence between images. Keep the feeling just beneath the surface.",
    ),
    "female": (
        "en-gb-commercial-9",
        "British woman in her twenties. Natural southern English. "
        "Use a warm, clear, supported speaking voice, with a little texture when the memory catches you. "
        "Confide a real memory to one person close to the microphone. "
        "Speak in conversational British English at about 125 words per minute. "
        "Start matter-of-factly. Give each thought one honest stress and a falling end. "
        "Leave a breath at the emotional turn. Slow the last line and let the final word settle. "
        "Hold back the feeling so it comes through the timing. Avoid sing-song verse and advertising cadence.",
    ),
}
PAUSES = {"short": "<short pause>", "linger": "..."}


def performance(script):
    narrator = script.get("narrator", "male")
    if narrator not in PROFILES:
        raise ValueError("Use male or female for the script narrator")
    default_voice, character = PROFILES[narrator]
    notes = script.get("performance_direction", "").strip()
    direction = " ".join(part for part in (character, notes) if part)
    return os.getenv("GEMINI_VOICE", default_voice), os.getenv("GEMINI_DIRECTION", direction)


def reading_line(scene):
    """Place optional beats in the TTS input only. Anchors quote the printed line."""
    line = scene["voice"].strip()
    for position, kind in sorted(pause_marks(scene).items(), reverse=True):
        line = line[:position] + " " + PAUSES[kind] + line[position:]
    return line


def transcript_for(lines):
    if len(lines) == 1:
        return lines[0]
    return "\n".join(lines[:-1]) + "\n<short pause> " + lines[-1]


def synthesize(lines, voice, direction):
    transcript = transcript_for(lines)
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


def balance_poetry_voice(recording):
    # Reduce proximity bass and bring forward consonants without retuning pitch.
    with wave.open(io.BytesIO(recording)) as source:
        rate = source.getframerate()
    samples = subprocess.check_output([
        "ffmpeg", "-v", "error", "-i", "pipe:0", "-af",
        "volume=-3.5dB,highpass=f=85,equalizer=f=2800:t=q:w=0.88:g=3.25",
        "-ac", "1", "-ar", str(rate), "-f", "s16le", "pipe:1"
    ], input=recording)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", ""))
        wav.writeframes(samples)
    return buffer.getvalue()


def run(job, out):
    shots = scenes(job)
    lines = [scene["voice"] for scene in shots]
    reading = [reading_line(scene) for scene in shots]
    decoder, tokens = aligner(lines)
    voice, direction = performance(read(job / "script/script.json"))
    recording = synthesize(reading, voice, direction)
    if voice == POETRY_VOICE:
        recording = balance_poetry_voice(recording)
    split_recording(recording, lines, align(recording, decoder, tokens), out)
    save(out / "performance.json", {"model": MODEL, "voice": voice, "direction": direction,
                                    "transcript": transcript_for(reading)})
