"""Capture Schwab trader console output and save on session stop.

Graceful stop (q / Ctrl+C): also writes ``{timestamp}_Log.txt`` under DEFAULT_LOG_DIR.
Every line is appended immediately to ``logs/schwab_trader_YYYY-MM-DD.log`` so force-kill
(Task Manager, Stop-Process) still leaves a full console trace in the repo.
"""

from __future__ import annotations

import io
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import TextIO
from zoneinfo import ZoneInfo

DEFAULT_LOG_DIR = Path(
    r"C:\Users\devuk\OneDrive\Coding Projects\Schwab_Trader\Documentation\Logs"
)
_REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_RUNTIME_LOG_DIR = _REPO_ROOT / "logs"
_ET = ZoneInfo("America/New_York")


class _TeeStream:
    def __init__(
        self,
        original: io.TextIOBase,
        buffer: io.StringIO,
        runtime_fp: TextIO | None = None,
    ) -> None:
        self._original = original
        self._buffer = buffer
        self._runtime_fp = runtime_fp

    def write(self, data: str) -> int:
        if not data:
            return 0
        self._original.write(data)
        self._buffer.write(data)
        if self._runtime_fp is not None:
            self._runtime_fp.write(data)
            self._runtime_fp.flush()
        return len(data)

    def flush(self) -> None:
        self._original.flush()

    def isatty(self) -> bool:
        try:
            return self._original.isatty()
        except Exception:
            return False

    def fileno(self) -> int:
        return self._original.fileno()

    def __getattr__(self, name: str):
        return getattr(self._original, name)


class SessionLogCapture:
    """Mirror stdout/stderr; append live to repo logs/; archive on graceful stop."""

    def __init__(
        self,
        log_dir: Path | None = None,
        runtime_log_dir: Path | None = None,
    ) -> None:
        raw = os.environ.get("SCHWAB_SESSION_LOG_DIR", "").strip()
        self.log_dir = Path(raw) if raw else (log_dir or DEFAULT_LOG_DIR)
        raw_rt = os.environ.get("SCHWAB_RUNTIME_LOG_DIR", "").strip()
        if raw_rt:
            self.runtime_log_dir = Path(raw_rt)
        else:
            self.runtime_log_dir = runtime_log_dir or DEFAULT_RUNTIME_LOG_DIR
        self._buffer = io.StringIO()
        self._orig_stdout: io.TextIOBase | None = None
        self._orig_stderr: io.TextIOBase | None = None
        self._runtime_fp: TextIO | None = None
        self._runtime_path: Path | None = None
        self._installed = False
        self._saved_path: Path | None = None

    def _open_runtime_log(self) -> TextIO:
        self.runtime_log_dir.mkdir(parents=True, exist_ok=True)
        day = datetime.now(_ET).strftime("%Y-%m-%d")
        path = self.runtime_log_dir / f"schwab_trader_{day}.log"
        fp = open(path, "a", encoding="utf-8", newline="\n")
        fp.write(f"\n=== Session started {datetime.now(_ET).isoformat()} ===\n")
        fp.flush()
        self._runtime_path = path
        return fp

    def install(self) -> None:
        if self._installed:
            return
        self._orig_stdout = sys.stdout
        self._orig_stderr = sys.stderr
        self._runtime_fp = self._open_runtime_log()
        tee_kw = {"buffer": self._buffer, "runtime_fp": self._runtime_fp}
        sys.stdout = _TeeStream(self._orig_stdout, **tee_kw)  # type: ignore[assignment]
        sys.stderr = _TeeStream(self._orig_stderr, **tee_kw)  # type: ignore[assignment]
        self._installed = True
        err = self._orig_stderr or sys.__stderr__
        if self._runtime_path is not None:
            err.write(f"Runtime log (every line, survives force-kill): {self._runtime_path}\n")
            err.flush()

    def save(self) -> Path | None:
        if self._saved_path is not None:
            return self._saved_path
        text = self._buffer.getvalue()
        if not text.strip():
            return None
        self.log_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(_ET).strftime("%Y-%m-%d_%H%M%S")
        path = self.log_dir / f"{stamp}_Log.txt"
        path.write_text(text, encoding="utf-8", newline="\n")
        self._saved_path = path
        err = self._orig_stderr or sys.__stderr__
        err.write(f"Session log saved: {path}\n")
        err.flush()
        return path

    def restore(self) -> None:
        if not self._installed:
            return
        if self._orig_stdout is not None:
            sys.stdout = self._orig_stdout
        if self._orig_stderr is not None:
            sys.stderr = self._orig_stderr
        if self._runtime_fp is not None:
            try:
                self._runtime_fp.write(
                    f"=== Session ended {datetime.now(_ET).isoformat()} ===\n"
                )
                self._runtime_fp.flush()
            finally:
                self._runtime_fp.close()
                self._runtime_fp = None
        self._installed = False
