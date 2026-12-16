import math
import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from .common import media, read, scenes
from .piano import soundtrack, fit_piano
from . import timing


def timestamp(seconds):
    cs = round(seconds * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def caption_header(preset, landscape=False):
    width, height = dimensions(landscape)
    style = "Word,Open Sans,108,&H00E5F3FF,&H00FFFFFF,&H00202020,&H80000000,-1,0,0,0,100,100,1,0,1,4,1,2,65,65,490,1"
    if preset == "reference":
        style = "Word,Liberation Mono,64,&H00F7FBFF,&H00FFFFFF,&H60201920,&H60000000,-1,-1,0,0,90,100,-3,0,1,1.1,1.8,5,80,80,0,1"
    if landscape and preset == "pop":
        style = style.replace("Open Sans,108", "Open Sans,78").replace(",490,1", ",160,1")
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: {style}
Style: Handle,Liberation Mono,40,&H15F7FBFF,&H00FFFFFF,&H60201920,&H50000000,-1,-1,0,0,92,100,-2,0,1,1.1,1.4,5,50,50,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def caption_lines(words, length, offset, preset):
    lines = []
    previous = 0
    for word in words:
        start, end = word["start"], word["end"]
        if not (0 <= previous <= start < end <= length + 0.15):
            raise ValueError(f"Invalid word alignment: {word}")
        previous = start
        if preset == "reference":
            continue
        label = word["text"].upper().replace("\\", "＼").replace("{", "｛").replace("}", "｝")
        size = min(108, 1160 // max(1, len(label)))
        motion = r"{\fs%d\fscx87\fscy87\t(0,85,\fscx104\fscy104)\t(85,140,\fscx100\fscy100)}" % size
        lines.append(f"Dialogue: 0,{timestamp(offset + start)},{timestamp(offset + min(end, length))},Word,,0,0,0,,{motion}{label}")
    if preset == "reference":
        # Invisible future words reserve their final positions as the line builds.
        page_start = 0
        while page_start < len(words):
            page_end = page_start + 1
            while page_end < len(words) and sum(len(w["text"]) + 1 for w in words[page_start:page_end + 1]) <= 68:
                page_end += 1
            page = words[page_start:page_end]
            labels = [w["text"].lower().replace("\\", "＼").replace("{", "｛").replace("}", "｝") for w in page]
            for i, word in enumerate(page):
                next_index = page_start + i + 1
                end = words[next_index]["start"] if next_index < len(words) else length
                visible = " ".join(labels[:i + 1])
                hidden = " ".join(labels[i + 1:])
                line = visible + (r"{\alpha&HFF&} " + hidden if hidden else "")
                lines.append(f"Dialogue: 0,{timestamp(offset + word['start'])},{timestamp(offset + end)},Word,,0,0,0,,{line}")
            page_start = page_end
    if not lines:
        raise ValueError("Missing word timings")
    return lines


def write_captions(tracks, boundaries, path, preset, handle, landscape=False):
    lines = []
    for index, track in enumerate(tracks):
        start = boundaries[index]
        # ASS resolves centiseconds, while the first incoming frame may be
        # a few milliseconds earlier than the audio split. Clear the old line
        # by that frame even when the split falls between two frames.
        stop = boundaries[index + 1]
        cut = math.floor(round(stop * FPS) * 100 / FPS) / 100
        length = min(stop, cut) - start if index + 1 < len(tracks) else stop - start
        lines.extend(caption_lines(track["words"], length, start, preset))
    if handle:
        if not re.fullmatch(r"@?[\w.-]{1,40}", handle):
            raise ValueError("Use a channel handle of up to 40 letters, digits, dots, underscores or hyphens")
        label = "@" + handle.removeprefix("@")
        x, y = (960, 976) if landscape else (540, 1696)
        lines.append(fr"Dialogue: 1,0:00:00.00,{timestamp(boundaries[-1])},Handle,,0,0,0,,{{\pos({x},{y})}}{label}")
    path.write_text(caption_header(preset, landscape) + "\n".join(lines) + "\n")


FPS = 30
SAMPLE_RATE = 48000
PAPER = ("format=yuv420p,eq=contrast=1.12:brightness=0.025:saturation=1.18,"
         "noise=c0s=13:c0f=u:c0_seed=46")

def dimensions(landscape):
    return (1920, 1080) if landscape else (1080, 1920)


def fit_filter(landscape):
    w, h = dimensions(landscape)
    return f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},setsar=1"



def join_audio(job, tracks, path):
    # Use cumulative sample counts. Padding individual scenes to whole frames
    # inserts a small pause at every cut and shifts subsequent word times.
    boundaries = [0.0]
    with path.open("wb") as stream:
        for track in tracks:
            source = (job / "voice" / track["audio"]).resolve()
            subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", source,
                            "-map", "0:a:0", "-ar", str(SAMPLE_RATE), "-ac", "1",
                            "-f", "s16le", "pipe:1"], stdout=stream, check=True)
            end = stream.tell() / (2 * SAMPLE_RATE)
            if end - boundaries[-1] < 1 / FPS:
                raise ValueError(f"Audio shorter than one frame: {source.name}")
            boundaries.append(end)
    return boundaries


def picture_timeline(boundaries, landscape=False):
    """Cut on the nearest frame to each cumulative audio boundary."""
    fit = fit_filter(landscape)
    ends = [round(t * FPS) for t in boundaries]
    ends[-1] = math.ceil(boundaries[-1] * FPS)
    graph, sources = [], []
    for i, (start, end) in enumerate(zip(ends, ends[1:])):
        graph.append(f"[{i}:v]{fit},format=yuv420p,loop=loop={end-start-1}:size=1:start=0,"
                     f"settb=1/{FPS},setpts=N[still{i}]")
        sources.append(f"[still{i}]")
    return (";".join(graph) + ";" + "".join(sources) +
            f"concat=n={len(sources)}:v=1:a=0,settb=1/{FPS},setpts=N,fps={FPS},")


def still_sequence(job, shots, boundaries, work, landscape):
    """Use one input stream for the entire story, keeping decoder memory bounded."""
    from PIL import Image

    paths = [job / "footage" / shot["image"] for shot in shots]
    formats = set()
    for path in paths:
        with Image.open(path) as image:
            formats.add((image.size, image.mode))
    ends = [round(t * FPS) for t in boundaries]
    lines = ["ffconcat version 1.0"]
    for n, source in enumerate(paths):
        name = f"plate-{n}.png"
        target = work / name
        if len(formats) == 1:
            os.link(source, target)
        else:
            # A format change mid-stream would reset the fps and captions filters.
            media("-i", source, "-vf", fit_filter(landscape), "-frames:v", 1,
                  "-pix_fmt", "rgb24", "-threads", 1, target)
        frames = ends[n + 1] - ends[n]
        if frames < 1:
            raise ValueError("A shot is shorter than one frame")
        lines.extend([f"file {name}", f"option framerate {FPS}", f"duration {frames/FPS:.9f}"])
    # The sentinel supplies the last image's end timestamp. Discard it after fps.
    lines.extend([f"file {name}", f"option framerate {FPS}"])
    (work / "shots.ffconcat").write_text("\n".join(lines) + "\n")
    # Grade the picture once per shot before repeating frames. Only the
    # independently animated grain needs to be recomputed during each hold.
    return f"[0:v]{fit_filter(landscape)},{PAPER},fps={FPS},trim=end_frame={ends[-1]}"


def music_mix(voice, music, duration):
    fade = min(1.5, duration / 3)
    # loudnorm can introduce a timestamp jump when flushing its final block.
    # Rebuild continuous timestamps from the actual samples on both tracks.
    clock = f"aresample={SAMPLE_RATE},asetpts=N/SR/TB"
    return (
        f"[{voice}]highpass=f=65,acompressor=threshold=0.06:ratio=3:attack=8:release=180:makeup=2,"
        f"loudnorm=I=-16:TP=-2:LRA=6,{clock}[narrator];"
        f"[{music}:a]atrim=duration={duration},loudnorm=I=-28:TP=-8:LRA=10,"
        f"{clock},afade=t=out:st={duration-fade}:d={fade}[music];"
        "[narrator][music]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.90:latency=1,"
        f"atrim=end_sample={round(duration * SAMPLE_RATE)},asetpts=N/SR/TB[mix]"
    )


def run(job, out, preset="reference", overlay=None, opacity=0.25, mode="screen", handle=None, music=None,
        *, landscape=False, duration=None):
    width, height = dimensions(landscape)
    fit = fit_filter(landscape)
    if not 0 <= opacity <= 1 or mode not in {"screen", "softlight", "alpha"}:
        raise ValueError("Invalid film overlay opacity or blend mode")
    script = read(job / "script/script.json")
    cue = music if music is not None else script.get("piano_cue")
    music = soundtrack(script, music)
    shots, tracks = [read(job / name / "manifest.json") for name in ("footage", "voice")]
    inputs = []
    for scene, shot, track in zip(scenes(job), shots, tracks, strict=True):
        if scene["content"] != shot["content"]:
            raise ValueError("Footage belongs to a different script")
        if " ".join(scene["voice"].split()) != " ".join(w["text"] for w in track["words"]):
            raise ValueError("Voice timestamps belong to a different script")
        if duration is None:
            inputs.extend(["-framerate", str(FPS), "-i", (job / "footage" / shot["image"]).resolve()])

    with TemporaryDirectory(dir=out) as temp:
        work = Path(temp).resolve()
        boundaries = join_audio(job, tracks, work / "voice.pcm")
        if duration is not None:
            tracks, boundaries = timing.fit(work / "voice.pcm", tracks, boundaries, duration, SAMPLE_RATE)
            inputs.extend(["-f", "concat", "-safe", "0", "-threads", "1", "-i", "shots.ffconcat"])
            sequence = still_sequence(job, shots, boundaries, work, landscape)
            voice_index = 1
        else:
            sequence = picture_timeline(boundaries, landscape) + PAPER
            voice_index = len(shots)
        write_captions(tracks, boundaries, work / "words.ass", preset, handle, landscape)
        inputs.extend(["-f", "s16le", "-ar", str(SAMPLE_RATE), "-ac", "1", "-i", "voice.pcm"])
        graph = sequence + (
            # Keep fine paper texture at native resolution. Size moving grain
            # for phone playback and sharpen only the grain, never the art.
            "[still];"
            f"color=c=gray:s={width*2//5}x{height*2//5}:r={FPS // 2},lutyuv=y=128,"
            f"noise=c0s=30:c0f=t+u:c0_seed=203,scale={width}:{height}:flags=lanczos,"
            f"unsharp=3:3:0.5:3:3:0,fps={FPS}[grain];"
            "[still][grain]blend=c0_mode=grainmerge:c1_mode=normal:c2_mode=normal:shortest=1"
        )
        if overlay is not None:
            inputs.extend(["-stream_loop", "-1", "-i", Path(overlay).resolve(strict=True)])
            film = f"[{voice_index+1}:v]fps={FPS},setpts=PTS-STARTPTS,{fit}"
            if mode == "alpha":
                graph += f"[art];{film},format=rgba,colorchannelmixer=aa={opacity}[film];[art][film]overlay=shortest=1"
            else:
                graph += (f",format=gbrp[art];{film},format=gbrp[film];"
                          f"[art][film]blend=all_mode={mode}:all_opacity={opacity}:shortest=1")
        graph += ",format=yuv420p,ass=words.ass[video]"
        audio = f"{voice_index}:a"
        if music is not None:
            # A short score stretched across a documentary leaves minutes of silence.
            fitted = fit_piano(cue, tracks, boundaries, work) if boundaries[-1] <= 40 else None
            if fitted:
                inputs.extend(["-i", fitted])
            else:
                inputs.extend(["-stream_loop", "-1", "-i", Path(music).resolve(strict=True)])
            music_index = voice_index + 1 + int(overlay is not None)
            graph += ";" + music_mix(audio, music_index, boundaries[-1])
            audio = "[mix]"
        # Budget 37.5 MB for short previews, including audio and one second
        # of VBV headroom. Preserve a quality floor for longer productions.
        rate = max(6000, min(12000, int(300000 / (boundaries[-1] + 1) - 160)))
        # Encode every new painting independently to avoid prediction from the previous shot.
        cuts = ",".join(f"{round(t * FPS) / FPS:.6f}" for t in boundaries[1:-1])
        keyframes = ["-force_key_frames", cuts, "-sc_threshold", "0"] if cuts else []
        media(*inputs, "-filter_complex_threads", "3", "-filter_complex", graph,
              "-map", "[video]", "-map", audio, "-fps_mode", "cfr", "-r", FPS,
              "-c:v", "libx264", "-threads", "3", "-preset", "veryfast", "-tune", "grain", "-crf", "19",
              *keyframes, "-maxrate", f"{rate}k", "-bufsize", f"{rate}k", "-g", "60", "-pix_fmt", "yuv420p",
              "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
              (out / "reel.mp4").resolve(), cwd=work)
