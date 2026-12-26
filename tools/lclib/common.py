"""Small helpers: user-facing errors, dates and safe file writes."""
from __future__ import annotations

import datetime as dt
import os
import re
import tempfile
from pathlib import Path

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class LcError(Exception):
    """An error whose message is shown to the user and says how to fix it."""


def parse_date(text: object) -> dt.date:
    """Parse a strict YYYY-MM-DD string; raise ValueError otherwise."""
    if not isinstance(text, str) or not _DATE_RE.match(text):
        raise ValueError(f"expected a date like 2026-01-31, got {text!r}")
    return dt.date.fromisoformat(text)


def today() -> dt.date:
    """Local date, overridable with LC_TODAY=YYYY-MM-DD (tests, back-filling)."""
    override = os.environ.get("LC_TODAY")
    if override:
        try:
            return parse_date(override)
        except ValueError:
            raise LcError(f"LC_TODAY must be YYYY-MM-DD, got {override!r}") from None
    return dt.date.today()


def write_text(path: Path, text: str, exclusive: bool = False) -> None:
    """Write UTF-8 text with LF line endings.

    exclusive=True refuses to touch an existing file (used for scaffolding so a
    solution can never be overwritten). Otherwise the write is atomic: a temp
    file is written and then renamed over the target.
    """
    if exclusive:
        with open(path, "x", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        return
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
