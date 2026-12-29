"""Bounded local-file and JSON reads for untrusted *data*, not an OS sandbox."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, BinaryIO, Iterator

LIMIT_BYTES = 1024 * 1024
MAX_JSON_DEPTH = 16


class InputError(ValueError):
    """Malformed or unsupported user input."""


def regular_stat(s: os.stat_result, limit: int) -> None:
    # Windows reparse points may redirect even when reported as regular.
    reparse = getattr(s, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    if reparse or not stat.S_ISREG(s.st_mode) or not 0 < s.st_size <= limit:
        raise InputError("Expected bounded regular file, not a symlink")


def identity(s: os.stat_result) -> tuple:
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


@contextmanager
def verified_fd(path: Path, limit: int) -> Iterator[tuple[int, os.stat_result]]:
    """Open a bounded regular file once and verify its metadata around use."""
    initial = path.lstat()
    regular_stat(initial, limit)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_CLOEXEC", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    try:
        opened = os.fstat(fd)
        regular_stat(opened, limit)
        if identity(opened) != identity(initial):
            raise InputError("Input changed before open")
        yield fd, opened
        if identity(os.fstat(fd)) != identity(opened):
            raise InputError("Input changed while reading")
    finally:
        os.close(fd)


def transfer(path: Path, limit: int, out: BinaryIO | None = None) -> str:
    """Hash exactly the bytes read; optionally copy to a trusted destination."""
    digest = hashlib.sha256()
    total = 0
    with verified_fd(path, limit) as (fd, opened):
        while True:
            chunk = os.read(fd, min(65536, limit + 1 - total))
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise InputError("Input exceeded size bound")
            digest.update(chunk)
            if out is not None and out.write(chunk) != len(chunk):
                raise OSError("Incomplete snapshot write")
        if total != opened.st_size:
            raise InputError("Input changed while reading")
    return digest.hexdigest()


def read_bytes(path: Path, limit: int = LIMIT_BYTES) -> bytes:
    """Read bounded JSON through one fd; no symlink final component."""
    import io
    out = io.BytesIO()
    transfer(path, limit, out)
    return out.getvalue()


@contextmanager
def media_snapshot(path: Path, limit: int, expected_sha256: str | None = None) -> Iterator[Path]:
    """Make a private, bounded copy for the native probe. Never trust a path twice.

    This protects against later changes to the source file, not hostile same-UID
    processes, untrusted parent directories, or native parser vulnerabilities.
    """
    if path.suffix.lower() not in {".mp4", ".mov", ".m4v"}:
        raise InputError("Unsupported media extension")
    if str(path).startswith(("//", "\\")):
        raise InputError("Network paths unsupported")
    with tempfile.TemporaryDirectory(prefix="renderfault-") as tmp:
        copy = Path(tmp) / ("input" + path.suffix.lower())
        with copy.open("xb") as dst:
            digest = transfer(path, limit, dst)
        if expected_sha256 is not None and digest != expected_sha256:
            raise InputError("Fixture hash mismatch before probe")
        yield copy


def unique_dict(pairs: list[tuple[str, Any]]) -> dict:
    value = {}
    for key, item in pairs:
        if key in value:
            raise InputError("Duplicate JSON key")
        value[key] = item
    return value


def reject_constant(_: str) -> None:
    raise InputError("Non-finite JSON value")


def parse_int(value: str) -> int:
    if len(value) > 20:
        raise InputError("JSON integer too long")
    return int(value)


def reject_float(_: str) -> None:
    raise InputError("JSON decimal values must use documented strings")


def validate_depth(value: Any) -> None:
    stack = [(value, 0)]
    while stack:
        current, depth = stack.pop()
        if depth > MAX_JSON_DEPTH:
            raise InputError("JSON nesting too deep")
        if isinstance(current, dict):
            stack.extend((item, depth + 1) for item in current.values())
        elif isinstance(current, list):
            stack.extend((item, depth + 1) for item in current)


def strict_json(raw: bytes) -> Any:
    try:
        # UTF-8 only: avoid decoder/encoding disagreements in manifest hashes.
        parsed = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_dict,
                            parse_int=parse_int, parse_constant=reject_constant,
                            parse_float=reject_float)
        validate_depth(parsed)
        return parsed
    except (UnicodeError, RecursionError):
        raise InputError("Invalid JSON encoding or nesting") from None


def read_json(path: Path) -> tuple[Any, str]:
    raw = read_bytes(path)
    return strict_json(raw), hashlib.sha256(raw).hexdigest()
