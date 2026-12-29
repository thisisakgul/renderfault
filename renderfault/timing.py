"""Opt-in exact packet presentation cadence check for local MP4/MOV.

Not a frame decoder, not a general CFR detector; supports integral ticks only.
Uses the existing private snapshot and bounded FFprobe runner.
"""
from __future__ import annotations

import argparse
import json
from fractions import Fraction
from pathlib import Path

from .executables import find_tool
from typing import Any

from .checker import (MAX_MEDIA_BYTES, SCHEMA_VERSION, STATUSES,
                      parse_profile, parse_ratio)
from .process import ProbeError, bounded_process
from .safeio import InputError, media_snapshot, read_json, strict_json


def probe_packet_timing(path: Path) -> dict:
    ffprobe = find_tool("ffprobe")
    if not ffprobe:
        raise ProbeError("PROBE_UNAVAILABLE")
    argv = [str(Path(ffprobe).resolve()), "-v", "error", "-protocol_whitelist", "file",
            "-f", "mov", "-enable_drefs", "0", "-use_absolute_path", "0",
            "-select_streams", "V", "-show_packets",
            "-show_entries", "stream=time_base,nb_frames:packet=stream_index,pts,duration",
            "-of", "json", str(path)]
    try:
        result = strict_json(bounded_process(argv, cwd=path.parent, linux_limits=True))
    except (ValueError, UnicodeError):
        raise ProbeError("PROBE_INVALID_JSON") from None
    if not isinstance(result, dict):
        raise ProbeError("PROBE_INVALID_JSON")
    return result


def _integer(value: Any) -> int | None:
    # FFprobe PTS/duration are integer JSON; nb_frames may be a string.
    if type(value) is int and -(2**63) <= value < 2**63:
        return value
    if isinstance(value, str) and len(value) <= 19 and value.isascii() and value.isdigit():
        val = int(value)
        if val < 2**63:
            return val
    return None


def result(status: str, error: str | None, **measurement: Any) -> dict:
    return {"schema_version": SCHEMA_VERSION, "check": "video.packet_cadence",
            "status": status, "error": error, **measurement}


def measure_packet_timing(data: dict, fps: Fraction) -> dict:
    streams, packets = data.get("streams"), data.get("packets")
    unknown = result("error", "METADATA_UNAVAILABLE")
    if not isinstance(streams, list) or len(streams) != 1 or not isinstance(streams[0], dict):
        return unknown
    stream = streams[0]
    try:
        time_base = parse_ratio(stream.get("time_base"), "time_base")
        if time_base <= 0:
            return unknown
        ticks = 1 / (fps * time_base)
    except (InputError, ZeroDivisionError):
        return unknown
    # Refuse a nonintegral target rather than guess a tolerance.
    if ticks.denominator != 1 or ticks <= 0:
        return result("error", "METADATA_UNAVAILABLE", reason="non_integral_target_ticks")
    frame_count = _integer(stream.get("nb_frames"))
    if not isinstance(packets, list) or frame_count is None or frame_count < 2 or len(packets) != frame_count:
        return result("error", "METADATA_UNAVAILABLE", reason="packet_count_not_verified")
    values = []
    durations = []
    stream_indexes = set()
    for packet in packets:
        if not isinstance(packet, dict):
            return unknown
        pts, duration = _integer(packet.get("pts")), _integer(packet.get("duration"))
        idx = _integer(packet.get("stream_index"))
        if pts is None or duration is None or duration <= 0 or idx is None or idx < 0:
            return unknown
        values.append(pts)
        durations.append(duration)
        stream_indexes.add(idx)
    if len(stream_indexes) != 1:
        return unknown
    # Decode-order B-frame packets are common; only compare presentation order.
    sorted_pts = sorted(values)
    gaps = [b-a for a,b in zip(sorted_pts, sorted_pts[1:])]
    target = int(ticks)
    bad_gaps = sum(gap != target for gap in gaps)
    bad_durations = sum(duration != target for duration in durations)
    return result("fail" if bad_gaps or bad_durations else "pass", None,
                  target_fps=str(fps), time_base=str(time_base),
                  target_ticks=target, packet_count=len(values),
                  bad_pts_gaps=bad_gaps, bad_packet_durations=bad_durations,
                  min_pts_gap=min(gaps), max_pts_gap=max(gaps))


def check_timing(path: Path, profile: dict) -> dict:
    fps = parse_profile(profile)["fps"]
    try:
        with media_snapshot(path, MAX_MEDIA_BYTES) as snap:
            return measure_packet_timing(probe_packet_timing(snap), fps)
    except InputError:
        return result("error", "UNSUPPORTED_INPUT")
    except OSError:
        return result("error", "INPUT_UNAVAILABLE")
    except ProbeError as exc:
        return result("error", exc.code)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("media", type=Path)
    parser.add_argument("--profile", type=Path, required=True)
    args = parser.parse_args()
    try:
        profile, _ = read_json(args.profile)
        if isinstance(profile, dict) and "profile" in profile:
            profile = profile["profile"]
        measured = check_timing(args.media, profile)
    except (OSError, ValueError):
        parser.exit(2, "Invalid profile or arguments\n")
    print(json.dumps(measured, sort_keys=True, indent=2, allow_nan=False))
    return STATUSES[measured["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
