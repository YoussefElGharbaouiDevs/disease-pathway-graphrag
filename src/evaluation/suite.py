"""Load evaluation questions without exposing gold answers to the answering system."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SUITE = ROOT / "evaluation/v1"


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_questions(split="development", *, final_config_path=None, directory=SUITE):
    """Reserved questions require a configuration explicitly locked to this suite.

    This is an accidental-use guard, not filesystem access control. This loader
    does not execute retrieval, generation or scoring.
    """
    directory = Path(directory)
    if split not in ("development", "reserved_final"):
        raise ValueError("Unknown evaluation split")
    manifest_path = directory / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    filename = split + ".json"
    for frozen, expected in manifest["files"].items():
        if file_hash(directory / frozen) != expected:
            raise ValueError("Frozen evaluation file changed: " + frozen)
    if split == "reserved_final":
        if final_config_path is None:
            raise ValueError("Reserved final questions require a locked final configuration")
        release = json.loads(Path(final_config_path).read_text(encoding="utf-8"))
        if (release.get("locked") is not True or not release.get("retrieval_configuration")
                or release.get("suite_manifest_sha256") != file_hash(manifest_path)):
            raise ValueError("Final configuration is not locked to this suite manifest")
    payload = json.loads((directory / filename).read_text(encoding="utf-8"))
    return [{key: case[key] for key in ("case_id", "question", "input_fixture") if key in case}
            for case in payload["cases"]]
