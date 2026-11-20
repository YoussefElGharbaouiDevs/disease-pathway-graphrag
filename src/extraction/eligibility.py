"""One source-eligibility policy for every pipeline that reads the paper register.

A source is eligible only when its register status is allowed by an explicitly
chosen deployment profile. File existence alone never makes a source eligible.
"""
import hashlib
from pathlib import Path

KNOWN_STATUSES = frozenset({"available", "local_research", "pending_access"})
PROFILES = {
    # Local research machine: open-licensed papers plus local-only research copies.
    "local": frozenset({"available", "local_research"}),
    # Anything published or redistributed: open-licensed papers only.
    "public": frozenset({"available"}),
}


def check_profile(profile):
    if profile not in PROFILES:
        raise ValueError(f"Unknown deployment profile {profile!r}; choose one of {sorted(PROFILES)}")
    return profile


def is_eligible(source, profile):
    """Status-only decision. Raises on an unknown status instead of guessing."""
    check_profile(profile)
    status = source.get("status")
    if status not in KNOWN_STATUSES:
        raise ValueError(f"Unknown source status {status!r} for {source.get('source_id')}")
    return status in PROFILES[profile]


def select_sources(sources, profile, root):
    """Return (eligible, excluded) and verify every eligible source file.

    excluded is a list of {source_id, status, reason}. An eligible status with a
    missing, changed or duplicate PDF is an error, not a silent exclusion.
    """
    root = Path(root)
    eligible, excluded, seen = [], [], set()
    for source in sources:
        if not is_eligible(source, profile):
            excluded.append({"source_id": source["source_id"], "status": source["status"],
                             "reason": f"status not allowed by profile {profile!r}"})
            continue
        if not source.get("file"):
            raise ValueError(f"Eligible source has no registered file: {source['source_id']}")
        path = root / source["file"]
        if not path.is_file():
            raise FileNotFoundError(path)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != source.get("sha256"):
            raise ValueError(f"Source changed: {source['source_id']}")
        if digest in seen:
            raise ValueError(f"Duplicate PDF registered: {source['source_id']}")
        seen.add(digest)
        eligible.append(source)
    return eligible, excluded
