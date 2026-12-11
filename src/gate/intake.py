import json
from pathlib import Path

import yaml
from pydantic import ValidationError

from gate.errors import IntakeError
from gate.models import Manifest, Submission

MANIFEST_FILE = "tool.yaml"
MAX_FILE_BYTES = 200_000  # files are read whole and sent to a model


def load_submission(folder: Path) -> Submission:
    """A submission is a folder: tool.yaml plus the tool's own file(s)."""
    manifest_path = folder / MANIFEST_FILE
    if not manifest_path.is_file():
        raise IntakeError(f"{folder}: missing {MANIFEST_FILE}")
    try:
        manifest = Manifest.model_validate(yaml.safe_load(manifest_path.read_text()))
    except (yaml.YAMLError, ValidationError) as exc:
        raise IntakeError(f"{manifest_path}: invalid manifest: {exc}") from exc

    for p in sorted(folder.rglob("*")):
        if p.is_symlink():
            raise IntakeError(f"{folder}: {p.name} is a link, which could point outside the tool")
        if p.name == ".env" or (p.name.startswith(".env.") and p.name != ".env.example"):
            raise IntakeError(f"{folder}: remove {p.name}, a tool must not be submitted with its secrets")
        if p.is_file() and p.stat().st_size > MAX_FILE_BYTES:
            raise IntakeError(f"{folder}: {p.name} is larger than {MAX_FILE_BYTES // 1000} KB")

    try:
        files = {
            str(p.relative_to(folder)): p.read_text()
            for p in sorted(folder.rglob("*"))
            if p.is_file() and p.name != MANIFEST_FILE
        }
    except UnicodeDecodeError as exc:
        raise IntakeError(f"{folder}: a file is not text, so it cannot be checked ({exc.reason})") from exc
    if manifest.artifact_file not in files:
        raise IntakeError(f"{folder}: missing {manifest.artifact_file} for a {manifest.type} tool")
    if manifest.type == "workflow":
        try:
            nodes = json.loads(files[manifest.artifact_file])["nodes"]
            assert all(isinstance(n["name"], str) and isinstance(n["type"], str) for n in nodes)
        except (ValueError, KeyError, TypeError, AssertionError) as exc:
            raise IntakeError(f"{folder}: {manifest.artifact_file} is not a readable workflow (each node needs a name and a type)") from exc
    return Submission(manifest=manifest, files=files)
