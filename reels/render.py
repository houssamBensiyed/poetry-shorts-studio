import json
import math
import re
import subprocess
from tempfile import TemporaryDirectory
from pathlib import Path
from .common import media, read, scenes


def timestamp(seconds):
    cs = round(seconds * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def captions(words, length, path, preset="reference", handle=None):
    style = "Word,Open Sans,108,&H00E5F3FF,&H00FFFFFF,&H00202020,&H80000000,-1,0,0,0,100,100,1,0,1,4,1,2,65,65,490,1"
    if preset == "reference":
        style = "Word,Liberation Mono,64,&H00F7FBFF,&H00FFFFFF,&H60201920,&H60000000,-1,-1,0,0,90,100,-3,0,1,1.1,1.8,5,80,80,0,1"
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: {style}
Style: Handle,Liberation Mono,40,&H15F7FBFF,&H00FFFFFF,&H60201920,&H50000000,-1,-1,0,0,92,100,-2,0,1,1.1,1.4,5,50,50,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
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
        lines.append(f"Dialogue: 0,{timestamp(start)},{timestamp(min(end,length))},Word,,0,0,0,,{motion}{label}")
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
                lines.append(f"Dialogue: 0,{timestamp(word['start'])},{timestamp(end)},Word,,0,0,0,,{line}")
            page_start = page_end
    if not lines:
        raise ValueError("Missing word timings")
    if handle:
        if not re.fullmatch(r"@?[\w.-]{1,40}", handle):
            raise ValueError("Use a channel handle of up to 40 letters, digits, dots, underscores or hyphens")
        label = "@" + handle.removeprefix("@")
        lines.append(fr"Dialogue: 1,0:00:00.00,{timestamp(length)},Handle,,0,0,0,,{{\pos(540,1696)}}{label}")
    path.write_text(header + "\n".join(lines) + "\n")


def run(job, out, preset="reference", overlay=None, opacity=0.25, mode="screen", handle=None):
    if not 0 <= opacity <= 1 or mode not in {"screen", "softlight", "alpha"}:
        raise ValueError("Invalid film overlay opacity or blend mode")
    if overlay is not None:
        overlay = Path(overlay).resolve(strict=True)
    shots, tracks = [read(job / name / "manifest.json") for name in ("footage", "voice")]
    script = scenes(job)
    with TemporaryDirectory(dir=out) as temp:
        work = Path(temp).resolve()
        playlist = []
        elapsed_frames = 0
        for i, (scene, shot, track) in enumerate(zip(script, shots, tracks, strict=True)):
            if scene["content"] != shot["content"]:
                raise ValueError("Footage belongs to a different script")
            if " ".join(scene["voice"].split()) != " ".join(w["text"] for w in track["words"]):
                raise ValueError("Voice timestamps belong to a different script")
            image = (job / "footage" / shot["image"]).resolve()
            audio = (job / "voice" / track["audio"]).resolve()
            info = subprocess.check_output(["ffprobe", "-v", "error", "-show_format",
                                            "-of", "json", audio])
            duration = float(json.loads(info)["format"]["duration"])
            frames = math.ceil(duration * 30)
            captions(track["words"], frames / 30, work / "words.ass", preset, handle)
            fit = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1"
            # Enlarge the grain separately so the illustration keeps its original detail.
            base = (f"[0:v]{fit},format=yuv420p,eq=contrast=1.12:brightness=0.025:saturation=1.18[still];"
                    f"color=c=gray:s=360x640:r=15,lutyuv=y=128,"
                    f"noise=c0s=24:c0f=t+u:c0_seed={101+i},"
                    "scale=1080:1920:flags=bilinear[grain];"
                    "[still][grain]blend=c0_mode=grainmerge:c1_expr=A:c2_expr=A")
            inputs = []
            graph = base
            if overlay is not None:
                inputs = ["-stream_loop", "-1", "-i", overlay]
                film = f"[2:v]fps=30,trim=start_frame={elapsed_frames},setpts=PTS-STARTPTS,{fit}"
                if mode == "alpha":
                    graph = (base + "[art];" + film + f",format=rgba,colorchannelmixer=aa={opacity}[film];"
                             "[art][film]overlay")
                else:
                    graph = (base + ",format=gbrp[art];" + film + ",format=gbrp[film];"
                             f"[art][film]blend=all_mode={mode}:all_opacity={opacity}")
            elapsed_frames += frames
            graph += ",format=yuv420p,ass=words.ass[video]"
            media("-loop", "1", "-framerate", "30", "-i", image, "-i", audio, *inputs,
                  "-filter_complex_threads", "3", "-filter_complex", graph, "-map", "[video]", "-map", "1:a:0",
                  "-af", "aresample=48000,apad", "-ac", "1",
                  "-t", str(frames / 30), "-c:v", "libx264", "-threads", "3",
                  "-preset", "veryfast", "-crf", "19", "-maxrate", "10M", "-bufsize", "16M", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le",
                  f"{i}.mkv", cwd=work)
            playlist.append(f"file '{i}.mkv'")
        (work / "clips.txt").write_text("\n".join(playlist))
        media("-f", "concat", "-safe", "1", "-i", "clips.txt", "-c:v", "copy",
              "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
              (out / "reel.mp4").resolve(), cwd=work)
