"""Worked example of a deliberately incomplete independent validator adapter.

Uses RenderFault's safe I/O and process bounds, not its validator decisions.
No executable, expected rule, or command from the manifest is used.
Run from the source/expanded sdist root via python -m examples.limited_validator.
The example is not in the wheel. Linux tested; other platforms unverified.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from renderfault.checker import ERROR_CODES, SCHEMA_VERSION, parse_profile, parse_ratio
from renderfault.executables import find_tool
from renderfault.harness import MAX_CORPUS_BYTES, corpus, outcome
from renderfault.process import ProbeError, bounded_process
from renderfault.safeio import InputError, media_snapshot, strict_json


def inspect(path: Path, profile: dict) -> tuple[str, list[str], str | None]:
    binary = find_tool("ffprobe")
    if not binary:
        return "error", [], "PROBE_UNAVAILABLE"
    # Fixed command; only checked local fixture snapshots are passed as paths.
    args = [binary, "-v", "error", "-protocol_whitelist", "file", "-f", "mov",
            "-enable_drefs", "0", "-use_absolute_path", "0", "-select_streams", "V",
            "-show_entries", "stream=width,height:format=duration", "-of", "json",
            str(path)]
    try:
        raw = bounded_process(args, cwd=path.parent, linux_limits=True)
    except ProbeError as exc:
        code = exc.code
        return "error", [], code if code in ERROR_CODES else "VALIDATOR_ERROR"
    try:
        data = strict_json(raw)
    except (ValueError, UnicodeError):
        return "error", [], "PROBE_INVALID_JSON"
    if not isinstance(data, dict):
        return "error", [], "PROBE_INVALID_JSON"
    streams = data.get("streams")
    if not isinstance(streams, list) or not all(isinstance(s, dict) for s in streams):
        return "error", [], "PROBE_INVALID_STREAMS"
    rules = []
    if len(streams) != 1:
        rules.append("video.count")
    else:
        dims = [streams[0].get(k) for k in ("width", "height")]
        if any(type(n) is not int or n <= 0 for n in dims):
            return "error", [], "METADATA_UNAVAILABLE"
        if dims != [profile["width"], profile["height"]]:
            rules.append("video.dimensions")
    fmt = data.get("format")
    if not isinstance(fmt, dict):
        return "error", [], "METADATA_UNAVAILABLE"
    try:
        duration = parse_ratio(fmt.get("duration"), "duration")
    except InputError:
        return "error", [], "METADATA_UNAVAILABLE"
    if abs(duration - profile["duration"]) > profile["duration_tolerance"]:
        rules.append("container.duration")
    return ("fail" if rules else "pass"), sorted(rules), None


def observe_limited(root: Path) -> dict:
    manifest, digest, cases = corpus(root)
    profile = parse_profile(manifest["profile"])
    observations = []
    for cid, case in cases.items():
        # Snapshot digest is checked against the manifest after copying.
        # Abort on source changes; never construct a falsely bound report.
        with media_snapshot(root / case["file"], MAX_CORPUS_BYTES, case["sha256"]) as snap:
            state, failed, error = inspect(snap, profile)
        outcome(state, failed, error)
        observations.append({"id": cid, "status": state, "failed_rules": failed,
                             "error": error, "sha256": case["sha256"]})
    return {"schema_version": SCHEMA_VERSION, "manifest_sha256": digest,
            "observations": observations}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    args = parser.parse_args()
    try:
        report = observe_limited(args.corpus)
    except InputError:
        parser.exit(2, "Invalid or changed corpus or report contract; no observation report produced.\n")
    except OSError:
        parser.exit(2, "Corpus or snapshot I/O failed; no observation report produced.\n")
    except (ValueError, RecursionError):
        parser.exit(2, "Validator data or report construction failed; no observation report produced.\n")
    print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
