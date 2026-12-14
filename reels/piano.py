"""Map a script's choice of piano cue to a bundled recording."""
from pathlib import Path

from .common import read

ROOT = Path(__file__).resolve().parent.parent / "examples/audio"


def library():
    return read(ROOT / "library.json")


def soundtrack(script, override=None):
    # Only a CLI argument can name a local file. Generated scripts can only
    # request a known library ID, so a prompt cannot select arbitrary audio.
    key = str(override) if override is not None else script.get("piano_cue")
    if key is None or key == "none":
        return None
    if key in library():
        return (ROOT / f"{key}.flac").resolve(strict=True)
    if override is not None:
        return Path(override).resolve(strict=True)
    raise ValueError(f"Unknown piano cue: {key}")
