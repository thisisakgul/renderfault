"""Verify a fixture corpus, observe a validator, and score its conformance.

External validators submit JSON observations; no executable command in a
manifest or observation report is ever interpreted by this module.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from .checker import (
    InputError, ProbeError, MAX_MEDIA_BYTES, ERROR_CODES, SCHEMA_VERSION,
    check_snapshot, parse_profile, probe_snapshot,
)
from .safeio import read_json, regular_stat, media_snapshot, transfer

CASE_ID = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
RULE_ID = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*){1,4}\Z")
SHA = re.compile(r"[a-f0-9]{64}\Z")
STATUS = {"pass", "fail", "error"}
MAX_CASES = 128
MAX_CORPUS_BYTES = 256 * 1024 * 1024


class SchemaVersionError(InputError):
    pass


def require_version(value: Any) -> None:
    if type(value) is not int or value != SCHEMA_VERSION:
        raise SchemaVersionError("Schema version 2 required")


def require(condition: bool, message: str) -> None:
    if not condition:
        raise InputError(message)


def regular(path: Path, limit: int) -> int:
    s = path.lstat()
    regular_stat(s, limit)
    return s.st_size


def valid_string(v: Any, pattern: re.Pattern) -> bool:
    return isinstance(v, str) and bool(pattern.fullmatch(v))


def rules(value: Any) -> tuple[str, ...]:
    require(isinstance(value, list) and len(value) <= 64, "Invalid rule list")
    require(all(valid_string(x, RULE_ID) for x in value), "Invalid rule identifier")
    require(len(value) == len(set(value)), "Duplicate rule identifier")
    return tuple(sorted(value))


def outcome(status: Any, value: Any, error: Any) -> tuple[str, tuple[str, ...], str | None]:
    require(isinstance(status, str) and status in STATUS, "Invalid status")
    ids = rules(value)
    require((bool(ids) and status == "fail") or (not ids and status != "fail"),
            "Only failure status may include failing rule identifiers")
    require((status == "error" and isinstance(error, str) and error in ERROR_CODES)
            or (status != "error" and error is None), "Invalid or missing error code")
    return status, ids, error


def hash_file(path: Path, limit: int) -> str:
    return transfer(path, limit)


def corpus(root: Path) -> tuple[dict, str, dict[str, dict]]:
    require(not root.is_symlink() and root.is_dir(), "Corpus must be a local directory")
    require(not str(root).startswith(("//", "\\\\")), "Network paths unsupported")
    manifest, digest = read_json(root / "manifest.json")
    require(isinstance(manifest, dict) and set(manifest) == {"schema_version", "profile", "cases"},
            "Invalid manifest fields")
    require_version(manifest["schema_version"])
    parse_profile(manifest["profile"])
    rows = manifest["cases"]
    require(isinstance(rows, list) and 0 < len(rows) <= MAX_CASES, "Invalid case count")
    cases = {}
    total = 0
    for row in rows:
        require(isinstance(row, dict) and set(row) ==
                {"id", "file", "expected_status", "expected_rules", "expected_error", "sha256"}, "Invalid case fields")
        cid = row["id"]
        require(valid_string(cid, CASE_ID) and cid not in cases, "Invalid or duplicate case ID")
        require(row["file"] == cid + ".mp4", "Case filenames must match case ID")
        require(valid_string(row["sha256"], SHA), "Invalid fixture hash")
        outcome(row["expected_status"], row["expected_rules"], row["expected_error"])
        path = root / row["file"]
        total += regular(path, MAX_MEDIA_BYTES)
        require(total <= MAX_CORPUS_BYTES, "Corpus exceeds size bound")
        require(hash_file(path, MAX_CORPUS_BYTES) == row["sha256"], "Fixture hash mismatch")
        cases[cid] = row
    return manifest, digest, cases


def observe(root: Path, baseline: bool = False) -> dict:
    manifest, digest, cases = corpus(root)
    observations = []
    for cid, case in cases.items():
        path = root / case["file"]
        with media_snapshot(path, MAX_CORPUS_BYTES, case["sha256"]) as snap:
            if baseline:
                # Deliberately weak baseline: readable metadata alone is passing.
                error = None
                try:
                    probe_snapshot(snap)
                    state = "pass"
                except ProbeError as exc:
                    state, error = "error", exc.code
                except InputError:
                    state, error = "error", "UNSUPPORTED_INPUT"
                except OSError:
                    state, error = "error", "INPUT_UNAVAILABLE"
                failed = []
            else:
                checked = check_snapshot(snap, manifest["profile"])
                state = checked["status"]
                error = checked.get("error")
                failed = sorted(r["rule"] for r in checked["results"]
                                if r["status"] == "fail") if state == "fail" else []
        outcome(state, failed, error)
        observations.append({"id": cid, "status": state, "failed_rules": failed, "error": error,
                             "sha256": case["sha256"]})
    return {"schema_version": SCHEMA_VERSION, "manifest_sha256": digest, "observations": observations}


def classify(expected: tuple[str, tuple[str, ...], str | None],
             actual: tuple[str, tuple[str, ...], str | None]) -> str:
    if expected == actual:
        return "exact"
    if actual[0] == "pass":
        return "false_accept"
    if expected[0] == "pass" and actual[0] == "fail":
        return "false_reject"
    if actual[0] == "error" or expected[0] == "error":
        return "operational_mismatch"
    return "wrong_rules"


def score(root: Path, report: Any) -> dict:
    _, digest, cases = corpus(root)
    require(isinstance(report, dict) and set(report) ==
            {"schema_version", "manifest_sha256", "observations"}, "Invalid report fields")
    require_version(report["schema_version"])
    require(report["manifest_sha256"] == digest, "Report is not bound to this manifest")
    observations = report["observations"]
    require(isinstance(observations, list) and len(observations) == len(cases),
            "Report must observe every case exactly once")
    by_id = {}
    for row in observations:
        require(isinstance(row, dict) and set(row) ==
                {"id", "status", "failed_rules", "error", "sha256"}, "Invalid observation fields")
        cid = row["id"]
        require(valid_string(cid, CASE_ID) and cid in cases and cid not in by_id,
                "Unknown or duplicate observation ID")
        require(row["sha256"] == cases[cid]["sha256"], "Observation hash mismatch")
        by_id[cid] = outcome(row["status"], row["failed_rules"], row["error"])
    counts = dict.fromkeys(("exact", "false_accept", "false_reject",
                            "operational_mismatch", "wrong_rules"), 0)
    results = []
    for cid, case in cases.items():
        expected = outcome(case["expected_status"], case["expected_rules"], case["expected_error"])
        actual = by_id[cid]
        category = classify(expected, actual)
        counts[category] += 1
        results.append({"id": cid, "category": category,
                        "expected_status": expected[0], "expected_rules": list(expected[1]),
                        "actual_status": actual[0], "actual_rules": list(actual[1]),
                        "expected_error": expected[2], "actual_error": actual[2]})
    return {"schema_version": SCHEMA_VERSION, "manifest_sha256": digest, "counts": counts,
            "total": len(cases), "conformant": counts["exact"] == len(cases),
            "cases": results}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    obs = sub.add_parser("observe")
    obs.add_argument("corpus", type=Path)
    obs.add_argument("--baseline-readable", action="store_true")
    sc = sub.add_parser("score")
    sc.add_argument("corpus", type=Path)
    sc.add_argument("report", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "observe":
            result = observe(args.corpus, args.baseline_readable)
            code = 0
        else:
            report, _ = read_json(args.report)
            result = score(args.corpus, report)
            code = 0 if result["conformant"] else 1
    except SchemaVersionError:
        parser.exit(2, "Schema version 2 required; regenerate the corpus and observations.\n")
    except (OSError, ValueError, RecursionError):
        parser.exit(2, "Invalid corpus or observation report\n")
    print(json.dumps(result, sort_keys=True, indent=2, allow_nan=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
