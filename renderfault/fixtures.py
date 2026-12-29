"""Build a tiny, known-fault corpus using only generated picture and test tones."""
from __future__ import annotations
import argparse
import hashlib
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .executables import find_tool

@dataclass(frozen=True)
class Case:
    name: str
    width: int = 180
    height: int = 320
    fps: int = 24
    seconds: int = 2
    sar: str = "1/1"
    audio: bool = True
    sample_rate: int = 48000
    channels: int = 2
    expected: tuple[str, ...] = ()
    corrupt: bool = False
    video_tracks: int = 1
    audio_tracks: int = 1
    picture: str = "testsrc2"
    preset: str = "fast"
    frequency: int = 997

CASES = (
    Case("reference"),
    Case("non_square_pixels", sar="4/3", expected=("video.sar",)),
    Case("wrong_width", width=192, expected=("video.dimensions",)),
    Case("wrong_fps", fps=30, expected=("video.fps",)),
    Case("short_duration", seconds=1, expected=("container.duration",)),
    Case("missing_audio", audio=False, expected=("audio.count",)),
    Case("wrong_sample_rate", sample_rate=44100, expected=("audio.sample_rate",)),
    Case("mono_audio", channels=1, expected=("audio.channels",)),
    Case("unreadable", corrupt=True),
)
EXTENDED_CASES = (
    Case("healthy_solid", picture="color=c=blue", frequency=440),
    Case("healthy_encoding", preset="ultrafast", frequency=1234),
    Case("multiple_defects", width=192, fps=30, sar="4/3", sample_rate=44100, channels=1,
         expected=("video.dimensions", "video.sar", "video.fps", "audio.sample_rate", "audio.channels")),
    Case("short_silent", seconds=1, audio=False, expected=("container.duration", "audio.count")),
    Case("audio_only", video_tracks=0, expected=("video.count",)),
    Case("two_audio", audio_tracks=2, expected=("audio.count",)),
    Case("two_video", video_tracks=2, expected=("video.count",)),
)

def _run(argv: list[str], timeout: int = 30) -> None:
    proc = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.PIPE, timeout=timeout, check=False)
    if proc.returncode:
        raise RuntimeError(f"{Path(argv[0]).name} exited with {proc.returncode}")

def encode(ffmpeg: str, case: Case, dst: Path) -> None:
    if case.corrupt:
        with dst.open("xb") as fh:
            fh.write(b"RenderFault synthetic non-media bytes\n")
        return
    command = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-n"]
    if case.video_tracks:
        separator = ":" if "=" in case.picture else "="
        command += ["-f", "lavfi", "-i",
                    f"{case.picture}{separator}size={case.width}x{case.height}:rate={case.fps}:duration={case.seconds}"]
    if case.audio:
        command += ["-f", "lavfi", "-i",
                    f"sine=frequency={case.frequency}:sample_rate={case.sample_rate}:duration={case.seconds}"]
    if case.video_tracks:
        command += ["-map", "0:v:0"] * case.video_tracks
        command += ["-vf", f"setsar={case.sar}", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-threads", "1", "-preset", case.preset]
    if case.audio:
        audio_index = 1 if case.video_tracks else 0
        command += ["-map", f"{audio_index}:a:0"] * case.audio_tracks
        command += ["-c:a", "aac", "-ar", str(case.sample_rate),
                    "-ac", str(case.channels), "-b:a", "96k"]
    else:
        command += ["-an"]
    command += ["-t", str(case.seconds), "-map_metadata", "-1", "-movflags", "+faststart", str(dst)]
    _run(command)

def build_corpus(directory: Path, *, extended: bool = False, orientation: bool = False) -> dict:
    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is required on PATH")
    directory = directory.resolve()
    directory.mkdir(parents=False, exist_ok=False)
    results = []
    for case in CASES + (EXTENDED_CASES if extended else ()):
        dst = directory / f"{case.name}.mp4"
        encode(ffmpeg, case, dst)
        status = "error" if case.corrupt else "fail" if case.expected else "pass"
        results.append({"id": case.name, "file": dst.name, "expected_status": status,
                        "expected_rules": list(case.expected),
                        "expected_error": "PROBE_FAILED" if case.corrupt else None,
                        "sha256": hashlib.sha256(dst.read_bytes()).hexdigest()})
    if orientation:
        for name, options in (("rotated_tag", ["-display_rotation", "90"]),
                              ("mirrored_tag", ["-display_hflip"])):
            dst = directory / f"{name}.mp4"
            _run([ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-n",
                  *options, "-i", str(directory / "reference.mp4"), "-map", "0",
                  "-c", "copy", str(dst)])
            results.append({"id": name, "file": dst.name, "expected_status": "fail",
                            "expected_rules": ["video.display_transform"], "expected_error": None,
                            "sha256": hashlib.sha256(dst.read_bytes()).hexdigest()})
    manifest = {"schema_version": 2, "profile": {"width": 180, "height": 320,
                "fps": "24/1", "sar": "1/1", "duration": "2", "duration_tolerance": "0.05",
                "audio_count": 1, "sample_rate": 48000, "channels": 2}, "cases": results}
    with (directory / "manifest.json").open("x", encoding="utf-8", newline="\n") as fh:
        json.dump(manifest, fh, sort_keys=True, indent=2)
        fh.write("\n")
    return manifest

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="new directory for the fixture corpus")
    parser.add_argument("--extended", action="store_true", help="include seven diverse/multi-defect cases")
    parser.add_argument("--orientation", action="store_true", help="add two display-matrix cases")
    options = parser.parse_args()
    try:
        manifest = build_corpus(options.directory, extended=options.extended, orientation=options.orientation)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        parser.exit(3, f"Fixture generation failed ({type(exc).__name__}); existing files were not overwritten.\n")
    print(f"Generated {len(manifest['cases'])} cases and manifest.json.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
