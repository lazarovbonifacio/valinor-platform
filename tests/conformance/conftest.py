from pathlib import Path
from typing import Any

import yaml

REPO: Path = Path(__file__).resolve().parents[2]


def load_yaml_docs(path: str | Path) -> list[dict[str, Any]]:
    """Load all non-empty YAML documents from a path relative to REPO (or absolute)."""
    target = Path(path)
    if not target.is_absolute():
        target = REPO / target
    with target.open("r", encoding="utf-8") as fh:
        return [doc for doc in yaml.safe_load_all(fh) if doc is not None]
