"""Generate one continuous reading and align the original English script locally."""
import io
import os
import re
import subprocess
import wave

from .common import decode, pause_marks, post, read, save, scenes

MODEL = "gemini-3.8-flash-tts"
POETRY_VOICE = "en-gb-concierge-1"
DELIVERY = (
    "Intimate, low-register spoken poetry for one listener at night. "
    "Tell a real memory. Let the ordinary details flow in one breath, almost conversational. "
    "Give one image a soft stress. When the memory changes meaning, let the voice catch "
    "for an instant. Go quiet. Take a small breath and come back a shade less steady. "
    "Save the longest silence for the admission at the end. Let the last words fall close "
    "and warm. Keep it understated, with no sobbing, whispering or regular verse rhythm."
)
PROFILES = {
    "male": (
        POETRY_VOICE,
        "A young British man, mellow and resonant with a trace of huskiness. " + DELIVERY,
    ),
    "female": (
        "en-gb-tutor-12",
        "A British woman with a dark velvety alto and warm chest resonance. "
        "Stay low and clear, without a bright smile or a sing-song lilt. " + DELIVERY,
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


def aligner(lines, pronunciations=None):
    # Check the local model and dictionary before making any API request.
    from pocketsphinx import Decoder

    decoder = Decoder(lm=None, loglevel="ERROR")
    tokens = [word.strip(".,!?;:—“”‘’()[]\"").lower().replace("’", "'")
              for line in lines for word in line.split()]
    if pronunciations:
        for token in sorted(set(tokens)):
            if token in pronunciations and not decoder.lookup_word(token):
                decoder.add_word(token, pronunciations[token], True)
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


def pause_change(gap, scene, scene_count):
    """Return the desired adjustment in seconds. The last admission gets the longest rest."""
    if scene == scene_count - 1:
        low, high = 2.15, 2.75
    elif scene == scene_count - 2 and scene_count >= 4:
        low, high = 1.32, 1.65
    elif scene is not None:
        low, high = .38, (.9 if scene % 2 else .65)
    else:
        low, high = 0., .82
    return max(low, min(high, gap)) - gap


def quiet_edit(samples, rate, left, right, adjustment):
    """Find a quiet interval between two words, protecting articulation and breaths."""
    import numpy as np

    change = round(rate * adjustment)
    if not change or right - left <= .12:
        return None
    offset = round((left + .045) * rate)
    quiet = samples[offset:round((right - .045) * rate)]
    block = max(1, round(.01 * rate))
    blocks = quiet[:len(quiet) // block * block].reshape(-1, block)
    # Accept only consecutive 10 ms blocks with peaks below roughly -42 dBFS.
    mask = np.max(np.abs(blocks.astype(float)), axis=1, initial=0) < 260
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False])).reshape(-1, 2)
    if not len(edges):
        return None
    a, b = max(edges, key=lambda pair: pair[1] - pair[0])
    available = (b - a) * block
    change = max(change, -max(0, available - 2 * block))
    if available < 2 * block or not change:
        return None
    pos = offset + a * block + (available + min(0, change)) // 2
    return pos, change


def pace_recording(recording, lines, timings):
    """Move only room tone, updating word timestamps with every edit."""
    import numpy as np

    if len(lines) < 2:
        return recording, timings
    with wave.open(io.BytesIO(recording)) as source:
        params = source.getparams()
        if params.sampwidth != 2 or params.nchannels != 1:
            return recording, timings
        rate = params.framerate
        samples = np.frombuffer(source.readframes(params.nframes), dtype="<i2")
    starts = {}
    index = 0
    for scene, line in enumerate(lines):
        starts[index] = scene
        index += len(line.split())

    output, corrected = [], []
    shift = cursor = 0
    ramp = max(1, round(.005 * rate))
    for i, (begin, end) in enumerate(timings):
        left = timings[i - 1][1] if i else begin
        target = pause_change(begin - left, starts.get(i), len(lines))
        edit = quiet_edit(samples, rate, left, begin, target)
        if edit:
            pos, change = edit
            resume = pos - min(0, change)
            part = samples[cursor:pos].copy()
            # Short ramps prevent clicks at the edit.
            part[-ramp:] = part[-ramp:] * np.linspace(1, 0, ramp)
            tail = samples[resume:resume + ramp] * np.linspace(0, 1, ramp)
            output.extend((part, np.zeros(max(0, change), dtype="<i2"), tail.astype("<i2")))
            cursor = resume + ramp
            shift += change
        corrected.append((begin + shift / rate, end + shift / rate))
    output.append(samples[cursor:])
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as destination:
        destination.setparams(params)
        destination.writeframes(np.concatenate(output).astype("<i2").tobytes())
    return buffer.getvalue(), corrected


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
                # Use the same sample clock as the WAV cut to avoid tiny negative offsets.
                words.append({"text": label, "start": (round(begin * rate) - start) / rate,
                              "end": (round(end * rate) - start) / rate})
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
    recording, timings = pace_recording(recording, lines, align(recording, decoder, tokens))
    split_recording(recording, lines, timings, out)
    save(out / "performance.json", {"model": MODEL, "voice": voice, "direction": direction,
                                    "transcript": transcript_for(reading)})
