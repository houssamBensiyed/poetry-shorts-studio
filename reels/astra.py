"""Shared Astra model and schemas, plus the optional Codex CLI transport."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .common import read, save

MODEL = "gpt-6.3-astra"


def record(**fields):
    return {"type": "object", "properties": fields, "required": list(fields),
            "additionalProperties": False}


def array(item):
    return {"type": "array", "items": item}


TEXT = {"type": "string"}
SCENE = record(voice=TEXT)
CAST = {"type": "string", "enum": ["male", "female"]}
EPISODE = record(id=TEXT, title=TEXT, description=TEXT, narrator=CAST,
                 performance_direction=TEXT, piano_cue=TEXT, scenes=array(SCENE))
GROUP = record(items=array(EPISODE))
PROMPTS = record(items=array(record(id=TEXT, content=TEXT, reference={"type": "string", "enum": ["none", "previous"]})))


def write(prompt, schema=GROUP):
    # No shell interpolation, repo context, saved chat history or follow-up model.
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        save(folder / "schema.json", schema)
        cmd = ["codex", "exec", "--model", MODEL, "--ephemeral", "--sandbox", "read-only",
               "-c", 'model_reasoning_effort="low"', "--skip-git-repo-check", "--output-schema", "schema.json",
               "--output-last-message", "answer.json", "-"]
        try:
            result = subprocess.run(cmd, input="Use no tools.\n" + prompt, cwd=folder, text=True,
                                    capture_output=True, timeout=1800)
        except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError(f"Could not run {MODEL}. Check codex exec and your Codex login.") from exc
        answer = folder / "answer.json"
        if result.returncode or not answer.exists():
            raise RuntimeError(f"{MODEL} did not finish. Check Codex login, model access and quota. "
                               "No alternate writer was used.")
        try:
            return read(answer)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON from {MODEL}") from exc
