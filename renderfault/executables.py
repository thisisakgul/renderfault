"""Discover trusted tools from explicitly absolute PATH entries only."""
from __future__ import annotations

import os
from pathlib import Path
import shutil


def find_tool(name: str) -> str | None:
    if name not in {"ffmpeg", "ffprobe"}:
        raise ValueError("Unsupported native tool")
    # Calling which with a fully qualified candidate avoids implicit cwd
    # search (also important on Windows). Ignore empty/relative PATH entries.
    # PATH remains a trust boundary: an absolute directory must be user trusted.
    for entry in os.environ.get("PATH", os.defpath).split(os.pathsep):
        directory = Path(entry)
        if not entry or not directory.is_absolute() or entry.startswith(("//", "\\\\")):
            continue
        candidate = directory / (name + ".exe" if os.name == "nt" else name)
        found = shutil.which(str(candidate))
        if not found or not Path(found).is_absolute():
            continue
        try:
            resolved = Path(found).resolve(strict=True)
            if resolved.is_file():
                return str(resolved)
        except (OSError, RuntimeError):
            continue
    return None
