from pathlib import Path

import yaml
from pydantic import ValidationError

from gate.errors import IntakeError
from gate.models import Manifest, Submission

MANIFEST_FILE = "tool.yaml"


def load_submission(folder: Path) -> Submission:
    """A submission is a folder: tool.yaml plus the tool's own file(s)."""
    manifest_path = folder / MANIFEST_FILE
    if not manifest_path.is_file():
        raise IntakeError(f"{folder}: missing {MANIFEST_FILE}")
    try:
        manifest = Manifest.model_validate(yaml.safe_load(manifest_path.read_text()))
    except (yaml.YAMLError, ValidationError) as exc:
        raise IntakeError(f"{manifest_path}: invalid manifest: {exc}") from exc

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
    return Submission(manifest=manifest, files=files)
