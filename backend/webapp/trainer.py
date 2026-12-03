"""runs the training pipeline (analysis/train.py) for the train page, one run at a time.

a separate process, not a function call: training keeps every cpu core busy for a while, and a crash
or a memory blow-up there must not take the web app down with it.
"""

import json
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable

from backend.common.contract import ContractError

REPO = Path(__file__).resolve().parents[2]
SOURCES = ("synthetic", "influx")
FIGURES = ("tree", "forest")  # confusion_<name>.png written by analysis/train.py


class TrainerBusy(Exception):
    pass


def default_command(out: Path) -> Callable[[str], list[str]]:
    return lambda source: [sys.executable, "-m", "analysis.train", "--source", source, "--out", str(out)]


class Trainer:
    LOG_LINES = 200

    def __init__(self, out: Path, command: Callable[[str], list[str]] | None = None):
        self.out = Path(out)
        self.command = command or default_command(self.out)
        self.lock = threading.Lock()
        self.state = "idle"
        self.source: str | None = None
        self.started: float | None = None
        self.finished: float | None = None
        self.log: deque[str] = deque(maxlen=self.LOG_LINES)

    def start(self, source: str) -> None:
        if source not in SOURCES:  # it ends up on a command line: only known words
            raise ContractError(f"source: must be one of {list(SOURCES)} (got {source!r})")
        with self.lock:
            if self.state == "running":
                raise TrainerBusy("training is already running")
            self.state, self.source = "running", source
            self.started, self.finished = time.time(), None
            self.log.clear()
        threading.Thread(target=self._run, args=(source,), daemon=True).start()

    def _run(self, source: str) -> None:
        try:
            proc = subprocess.Popen(self.command(source), cwd=REPO, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
            for line in proc.stdout:  # live progress for the page
                with self.lock:
                    self.log.append(line.rstrip())
            ok = proc.wait() == 0
        except OSError as e:
            with self.lock:
                self.log.append(f"could not start training: {e}")
            ok = False
        with self.lock:
            self.state = "done" if ok else "failed"
            self.finished = time.time()

    def results(self) -> dict | None:
        """the last finished run's metrics (also from before the web app started)."""
        try:
            return json.loads((self.out / "metrics.json").read_text())
        except (OSError, ValueError):
            return None

    def figure(self, name: str) -> Path | None:
        path = self.out / f"confusion_{name}.png"
        return path if name in FIGURES and path.exists() else None

    def status(self) -> dict:
        with self.lock:
            st = {"state": self.state, "source": self.source, "started": self.started,
                  "finished": self.finished, "log": list(self.log)}
        metrics = self.out / "metrics.json"
        st["results"] = self.results()
        st["results_at"] = metrics.stat().st_mtime if st["results"] is not None else None
        return st
