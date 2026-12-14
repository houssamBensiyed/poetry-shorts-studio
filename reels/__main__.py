import argparse
import fcntl
import json
import os
from pathlib import Path
import tempfile
import shutil
import sys
from . import script, footage, voice, render, publish, gemini


def main():
    parser = argparse.ArgumentParser(description="Run one reel workflow and emit a JSON result.")
    parser.add_argument("--job", required=True, type=Path)
    stages = parser.add_subparsers(dest="stage", required=True)
    writer = stages.add_parser("script")
    writer.add_argument("--brief", required=True)
    writer.add_argument("--exclude-cue", action="append", default=[],
                        help="Exclude a used piano cue from this script. Repeat for a batch.")
    default_style = Path(__file__).resolve().parent.parent / "examples/reel/style.json"
    stages.add_parser("footage").add_argument("--style", default=default_style)
    sample = stages.add_parser("sample")
    sample.add_argument("--style", default=default_style)
    sample.add_argument("--content", required=True)
    provider = stages.add_parser("voice").add_mutually_exclusive_group()
    provider.add_argument("--adapter", help="Path to a voice provider executable")
    provider.add_argument("--gemini", action="store_true", help="Gemini 3.8 Flash TTS with English word alignment")
    renderer = stages.add_parser("render")
    renderer.add_argument("--music", help="Piano cue ID, audio path, or none. Defaults to the script cue.")
    renderer.add_argument("--handle", default=os.getenv("CHANNEL_HANDLE"), help="Small channel name shown below the captions")
    renderer.add_argument("--film-overlay", type=Path, help="Film texture video to loop beneath captions")
    renderer.add_argument("--overlay-opacity", type=float, default=0.25)
    renderer.add_argument("--overlay-mode", choices=["screen", "softlight", "alpha"], default="screen")
    renderer.add_argument("--captions", choices=["reference", "pop"], default="reference")
    upload = stages.add_parser("publish")
    upload.add_argument("--channel", required=True)
    upload.add_argument("--organization", required=True)
    upload.add_argument("--mode", choices=["draft", "queue"], default="draft")
    upload.add_argument("--instagram-reel", action="store_true")
    args = parser.parse_args()
    job = args.job.resolve()
    job.mkdir(parents=True, exist_ok=True)
    with (job / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.stage == "publish":
            return publish.run(job, args.channel, args.organization, args.mode, args.instagram_reel)
        target = job / args.stage
        if target.exists() and args.stage != "sample":
            raise ValueError(f"Stage already exists: {target}. Use a new job for revisions.")
        out = Path(tempfile.mkdtemp(prefix=".stage-", dir=job))
        try:
            if args.stage == "script":
                script.run(args.brief, out, args.exclude_cue)
            elif args.stage in ("footage", "sample"):
                footage.run(job, args.style, out, getattr(args, "content", None))
                if args.stage == "sample":
                    target = job / ("sample-" + out.name.removeprefix(".stage-"))
            elif args.stage == "voice":
                if args.gemini:
                    gemini.run(job, out)
                else:
                    voice.run(job, out, args.adapter)
            else:
                render.run(job, out, args.captions, args.film_overlay, args.overlay_opacity, args.overlay_mode,
                           args.handle, args.music)
            os.rename(out, target)
        finally:
            if out.exists():
                shutil.rmtree(out)
    return {"stage": args.stage, "directory": str(target)}


if __name__ == "__main__":
    try:
        print(json.dumps(main()))
    except Exception as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        sys.exit(1)
