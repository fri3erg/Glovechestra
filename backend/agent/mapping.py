"""gesture x mode -> command mapping: loading, validation and live reload.

shape: {"navigate": {"swipe_right": "next_window", ...}, "media": {...}, "present": {...}}
"""

import json
import logging
import shutil
from pathlib import Path
from typing import Any

from backend.agent.shortcuts import ALLOWLIST
from backend.common import contract as c

log = logging.getLogger("agent")

HERE = Path(__file__).parent
DEFAULT_PATH = HERE / "mapping.default.json"  # committed
LIVE_PATH = HERE / "mapping.json"  # git-ignored; the web app edits this one

Mapping = dict[str, dict[str, str]]


class MappingError(ValueError):
    pass


def validate(data: Any) -> Mapping:
    """returns the mapping with every mode present, or raises MappingError naming each problem."""
    if not isinstance(data, dict):
        raise MappingError("mapping must be an object of modes")
    errors = []
    for mode, table in data.items():
        if mode not in c.MODES:
            errors.append(f"unknown mode {mode!r}")
            continue
        if not isinstance(table, dict):
            errors.append(f"{mode}: must be an object of gesture -> command")
            continue
        for gesture, command in table.items():
            if gesture not in c.GESTURES:
                errors.append(f"{mode}: unknown gesture {gesture!r}")
            if not isinstance(command, str) or command not in ALLOWLIST:
                errors.append(f"{mode}.{gesture}: {command!r} is not an allowed command")
    if errors:
        raise MappingError("; ".join(errors))
    return {mode: dict(data.get(mode, {})) for mode in c.MODES}


def load(path: Path) -> Mapping:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise MappingError(f"can't read {path}: {e}") from e
    return validate(data)


class MappingFile:
    """callable that returns the current mapping, re-reading the file only when its mtime changes."""

    def __init__(self, path: Path = LIVE_PATH, default_path: Path = DEFAULT_PATH):
        self.path = Path(path)
        if not self.path.exists():
            shutil.copyfile(default_path, self.path)
            log.info("created %s from the default mapping", self.path)
        self.mtime = None
        self.mapping = load(self.path)  # a broken file at startup is an error, not a silent default
        self.mtime = self.path.stat().st_mtime

    def __call__(self) -> Mapping:
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            return self.mapping
        if mtime != self.mtime:
            self.mtime = mtime
            try:
                self.mapping = load(self.path)
                log.info("mapping reloaded from %s", self.path)
            except MappingError as e:
                log.error("kept the previous mapping: %s", e)
        return self.mapping
