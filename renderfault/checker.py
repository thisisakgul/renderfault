"""Read a local MP4/MOV metadata contract; report defects separately from probe failures."""
from __future__ import annotations

import argparse
import json
import re
from fractions import Fraction
from pathlib import Path

from .executables import find_tool
from typing import Any


from .safeio import InputError, read_json, strict_json, media_snapshot
from .process import ProbeError, bounded_process


FIELDS = {
    "width", "height", "fps", "sar", "duration", "duration_tolerance",
    "audio_count", "sample_rate", "channels",
}
NUMERIC = re.compile(r"(?:[0-9]+(?:\.[0-9]+)?|[0-9]+[/ :][0-9]+)\Z")
MAX_MEDIA_BYTES = 1024 * 1024 * 1024
STATUSES = {"pass": 0, "fail": 1, "error": 3}
SCHEMA_VERSION = 2
IDENTITY_MATRIX = (65536, 0, 0, 0, 65536, 0, 0, 0, 1073741824)
ERROR_CODES = frozenset({
    "UNSUPPORTED_INPUT", "INPUT_UNAVAILABLE", "PROBE_UNAVAILABLE",
    "PROBE_TIMEOUT", "PROBE_OUTPUT_LIMIT", "PROBE_PIPE_ERROR",
    "PROBE_LIMIT_SETUP", "PROBE_TERMINATED", "PROBE_FAILED",
    "PROBE_INVALID_JSON", "PROBE_INVALID_STREAMS", "METADATA_UNAVAILABLE",
    "VALIDATOR_ERROR",
})


def parse_ratio(value: Any, name: str) -> Fraction:
    if not isinstance(value, str) or len(value) > 32 or not NUMERIC.fullmatch(value):
        raise InputError(f"Invalid {name}")
    try:
        f = Fraction(value.replace(":", "/").replace(" ", "/"))
    except (ValueError, ZeroDivisionError):
        raise InputError(f"Invalid {name}") from None
    if f < 0:
        raise InputError(f"Invalid {name}")
    return f


def parse_profile(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict) or set(data) != FIELDS:
        raise InputError("Profile must contain exactly the nine documented fields")
    out = dict(data)
    for k in ("width", "height", "audio_count", "sample_rate", "channels"):
        v = data[k]
        low, high = {"width": (1, 16384), "height": (1, 16384), "audio_count": (0, 32),
                     "sample_rate": (1, 768000), "channels": (1, 64)}[k]
        if type(v) is not int or not low <= v <= high:
            raise InputError(f"Invalid profile field: {k}")
    for k in ("fps", "sar", "duration", "duration_tolerance"):
        out[k] = parse_ratio(data[k], k)
    if not 0 < out["fps"] <= 240 or not 0 < out["sar"] <= 32:
        raise InputError("FPS or SAR outside supported range")
    if not 0 < out["duration"] <= 86400 or not 0 <= out["duration_tolerance"] <= out["duration"]:
        raise InputError("Invalid duration or tolerance")
    return out


def probe(path: Path) -> dict:
    with media_snapshot(path, MAX_MEDIA_BYTES) as snap:
        return probe_snapshot(snap)


def probe_snapshot(file: Path) -> dict:
    """Internal: only call with a private snapshot created by safeio."""
    ffprobe = find_tool("ffprobe")
    if not ffprobe:
        raise ProbeError("PROBE_UNAVAILABLE")
    # Restrict demuxer and protocol; external MOV data references explicitly off.
    entries = ("stream=codec_type,width,height,sample_aspect_ratio,display_aspect_ratio,"
               "avg_frame_rate,sample_rate,channels:stream_disposition=attached_pic:"
               "stream_side_data=side_data_type,displaymatrix:format=duration")
    args = [str(Path(ffprobe).resolve()), "-v", "error", "-protocol_whitelist", "file", "-f", "mov",
            "-enable_drefs", "0", "-use_absolute_path", "0", "-show_entries", entries,
            "-of", "json", str(file)]
    try:
        value = strict_json(bounded_process(args, cwd=file.parent, linux_limits=True))
    except (ValueError, UnicodeError):
        raise ProbeError("PROBE_INVALID_JSON") from None
    if not isinstance(value, dict) or not isinstance(value.get("streams"), list):
        raise ProbeError("PROBE_INVALID_JSON")
    return value



def display_transform(stream: dict) -> str | None:
    """Conservative MOV display-matrix gate: absent or exact identity only.

    FFprobe emits a textual 3x3 signed fixed-point matrix. A nonidentity
    matrix may mean rotation, mirroring, scaling, or translation; never
    infer a rendered size from it. Malformed metadata is unmeasurable.
    """
    side_data = stream.get("side_data_list", [])
    if not isinstance(side_data, list) or any(
            not isinstance(row, dict) or not isinstance(row.get("side_data_type"), str)
            for row in side_data):
        return None
    matrices = [row.get("displaymatrix") for row in side_data
                if row["side_data_type"] == "Display Matrix"]
    if not matrices:
        return "identity"
    if len(matrices) != 1 or not isinstance(matrices[0], str) or len(matrices[0]) > 512:
        return None
    lines = matrices[0].strip().splitlines()
    if len(lines) != 3:
        return None
    values = []
    for i, line in enumerate(lines):
        match = re.fullmatch(rf"{i:08x}:[ \t]+(-?[0-9]{{1,10}})[ \t]+(-?[0-9]{{1,10}})[ \t]+(-?[0-9]{{1,10}})[ \t]*", line)
        if not match:
            return None
        values.extend(int(token) for token in match.groups())
    if any(not -(2**31) <= value < 2**31 for value in values):
        return None
    return "identity" if tuple(values) == IDENTITY_MATRIX else "non_identity"

def measure(data: dict, profile: dict) -> dict:
    rows: list[dict] = []

    def record(code: str, expected: Any, value: Any, status: str) -> None:
        rows.append({"rule": code, "status": status, "expected": expected,
                     "actual": value, "source": "ffprobe metadata"})

    def integer(value: Any) -> int | None:
        if type(value) is int:
            return value if value >= 0 else None
        if isinstance(value, str) and len(value) <= 12 and value.isascii() and value.isdigit():
            return int(value)
        return None

    def number(value: Any, code: str) -> Fraction | None:
        try:
            return parse_ratio(value, code)
        except InputError:
            return None

    def check(code: str, expected: Any, actual: Any) -> None:
        record(code, str(expected) if isinstance(expected, Fraction) else expected,
               str(actual) if isinstance(actual, Fraction) else actual,
               "error" if actual is None else "pass" if actual == expected else "fail")

    streams = data.get("streams")
    if not isinstance(streams, list) or any(not isinstance(s, dict) for s in streams):
        raise ProbeError("PROBE_INVALID_STREAMS")
    video = [s for s in streams if s.get("codec_type") == "video" and
             not (isinstance(s.get("disposition"), dict) and s["disposition"].get("attached_pic") == 1)]
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    check("video.count", 1, len(video))
    if len(video) == 1:
        v = video[0]
        dims = [integer(v.get("width")), integer(v.get("height"))]
        check("video.dimensions", [profile["width"], profile["height"]],
              dims if all(n is not None and n > 0 for n in dims) else None)
        check("video.sar", profile["sar"], number(v.get("sample_aspect_ratio"), "sar"))
        check("video.fps", profile["fps"], number(v.get("avg_frame_rate"), "fps"))
        check("video.display_transform", "identity", display_transform(v))
    else:
        for rule in ("video.dimensions", "video.sar", "video.fps", "video.display_transform"):
            record(rule, None, None, "skip")
    fmt = data.get("format") if isinstance(data.get("format"), dict) else {}
    duration = number(fmt.get("duration"), "duration")
    expected_duration = profile["duration"]
    tolerance = profile["duration_tolerance"]
    record("container.duration", {"seconds": str(expected_duration), "tolerance": str(tolerance)},
           str(duration) if duration is not None else None,
           "error" if duration is None else "pass" if abs(duration - expected_duration) <= tolerance else "fail")
    check("audio.count", profile["audio_count"], len(audio))
    if len(audio) == profile["audio_count"] and audio:
        for key in ("sample_rate", "channels"):
            values = [integer(s.get(key)) for s in audio]
            check(f"audio.{key}", [profile[key]] * len(audio),
                  values if all(v is not None and v > 0 for v in values) else None)
    else:
        for key in ("sample_rate", "channels"):
            record(f"audio.{key}", profile[key], None, "skip")
    status = "error" if any(r["status"] == "error" for r in rows) else (
        "fail" if any(r["status"] == "fail" for r in rows) else "pass")
    return {"schema_version": SCHEMA_VERSION, "status": status, "results": rows,
            "error": "METADATA_UNAVAILABLE" if status == "error" else None}


def check_media(path: Path, profile: dict) -> dict:
    parsed = parse_profile(profile)
    return check_with_probe(path, parsed, probe)


def check_snapshot(path: Path, profile: dict) -> dict:
    return check_with_probe(path, parse_profile(profile), probe_snapshot)


def check_with_probe(path: Path, parsed: dict, probe_func: Any) -> dict:
    try:
        return measure(probe_func(path), parsed)
    except InputError:
        return {"schema_version": SCHEMA_VERSION, "status": "error", "error": "UNSUPPORTED_INPUT", "results": []}
    except OSError:
        return {"schema_version": SCHEMA_VERSION, "status": "error", "error": "INPUT_UNAVAILABLE", "results": []}
    except ProbeError as exc:
        return {"schema_version": SCHEMA_VERSION, "status": "error", "error": exc.code, "results": []}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("media", type=Path)
    parser.add_argument("--profile", required=True, type=Path, help="JSON profile or corpus manifest")
    args = parser.parse_args()
    try:
        # Bounded profile read. This command never accepts executable code.
        doc, _ = read_json(args.profile)
        if isinstance(doc, dict) and "profile" in doc:
            doc = doc["profile"]
        result = check_media(args.media, doc)
    except (OSError, ValueError):
        parser.exit(2, "Invalid profile or arguments\n")
    print(json.dumps(result, sort_keys=True, indent=2, allow_nan=False))
    return STATUSES[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
