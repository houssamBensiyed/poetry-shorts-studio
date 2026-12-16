"""Exchange one bounded writing request at a time with a native Codex agent."""
import json

from . import astra, batch, planning
from .common import read


class AwaitingAstra(Exception):
    """Pause the planner and release the batch lock while the agent writes."""


def check_shape(value, schema, path="answer"):
    """Enforce the JSON shapes used in astra.py without CLI structured output."""
    kind = schema["type"]
    if kind == "object":
        fields = schema["properties"]
        if not isinstance(value, dict) or set(value) != set(fields):
            raise ValueError(f"{path} needs exactly {', '.join(fields)}")
        for key, field in fields.items():
            check_shape(value[key], field, f"{path}.{key}")
    elif kind == "array":
        if not isinstance(value, list):
            raise ValueError(f"{path} must be an array")
        for index, item in enumerate(value):
            check_shape(item, schema["items"], f"{path}[{index}]")
    elif kind != "string" or not isinstance(value, str) or not value.strip():
        raise ValueError(f"{path} needs nonempty text")
    elif "enum" in schema and value not in schema["enum"]:
        raise ValueError(f"{path} must be one of {schema['enum']}")


def advance(root, cfg, *, role):
    """Import saved replies. Expose paths only, keeping the script out of the parent chat."""
    last_request = None

    def request(prompt, schema=astra.GROUP):
        nonlocal last_request
        agent = "prompt_writer" if schema == astra.PROMPTS else "script_writer"
        if role != agent:
            raise ValueError(f"This assignment is for {role}. The next work requires {agent}.")
        rejected = []
        if role == "script_writer" and (root / "reviews").exists():
            instructions, _, raw = prompt.rpartition("\n")
            context = json.loads(raw)
            rejected = [read(p) for name in context.get("ids", [])
                        for p in sorted((root / "reviews").glob(f"*/{name}.json"))]
            if rejected:
                context["rejected_stories_to_replace"] = [s["description"] for s in rejected]
                prompt = (instructions + "\nUse entirely different events and endings from rejected stories.\n"
                          + json.dumps(context, ensure_ascii=False))
        packet = {"agent": agent, "model": astra.MODEL, "prompt": prompt, "schema": schema}
        folder = root / "astra" / planning.signature(packet)
        folder.mkdir(parents=True, exist_ok=True)
        source, answer = folder / "request.json", folder / "answer.json"
        batch.write_once(source, packet)
        if not answer.is_file():
            raise AwaitingAstra(source, agent)
        if answer.is_symlink():
            raise ValueError("Expected a regular Astra answer file")
        last_request = source
        result = read(answer)
        check_shape(result, schema)
        if rejected and schema == astra.GROUP:
            for item in result["items"]:
                if any(item["scenes"] == old["scenes"] for old in rejected):
                    raise ValueError(f"Rewrite the rejected narration for {item['id']}")
        return result

    try:
        planning.write(root, cfg, writer=request, scripts_only=role == "script_writer")
    except AwaitingAstra as pending:
        source, agent = pending.args
        return {"stage": "waiting_for_astra", "model": astra.MODEL, "agent": agent,
                "request": str(source), "answer": str(source.with_name("answer.json"))}
    except ValueError as exc:
        if last_request is None:
            raise
        raise ValueError(f"{exc} Last request was {last_request}. Repeat the same command. "
                         "If still rejected, have Astra repair the answer.") from exc
    return {"stage": "scripts_complete" if role == "script_writer" else "writing_complete"}
