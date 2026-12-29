# RenderFault

**Test your video delivery gate before trusting it.**

A playable MP4/MOV can still violate a delivery specification. RenderFault gives
video pipeline developers three tools in one local package: a metadata contract
checker, known-good and known-fault synthetic fixtures, and an evaluator that
scores your validator against independent expected outcomes. A separate packet
cadence check catches certain timing defects. No API key, account, Python
package runtime dependency, or remote service is required.

## Requirements

Python 3.12+; tested on Linux with Python 3.12.16 and 3.13.5,
and FFmpeg/FFprobe 7.1.6.
The checker needs FFprobe; fixture generation also needs FFmpeg with libx264
and AAC. The optional rotation/mirror fixtures need FFmpeg display options.
Windows fallback is implemented but not verified; macOS is not verified.

Use trusted native binaries on absolute PATH entries. Empty/relative entries
are ignored. On Windows, native .exe candidates are required. The PATH entries,
including their symlinks and permissions, are a trust boundary.

## Install locally (offline)

Prefer the supplied local wheel. Create and activate an environment, then run:

```sh
python -m venv .venv
# Linux/macOS:
. .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install --no-index --no-deps /path/to/renderfault-0.1.0-py3-none-any.whl
```

For a source-only installation, separately ensure trusted setuptools >=77 and
wheel are installed **inside that environment**, then run
`python -m pip install --no-index --no-build-isolation --no-deps .`.
A new virtual environment may not include either build package.
The commands also run from the source directory without installation:
`python -m renderfault.checker`, `python -m renderfault.fixtures`,
`python -m renderfault.harness`, `python -m renderfault.timing`.

Alpha release candidate; not a published PyPI package.

## Quick start

```sh
renderfault-fixtures ./my-corpus --extended --orientation
renderfault-harness observe ./my-corpus > observed.json
renderfault-harness score ./my-corpus observed.json
renderfault-harness observe ./my-corpus --baseline-readable > baseline.json
renderfault-harness score ./my-corpus baseline.json
```

The generator refuses to overwrite an existing corpus. Without flags it
generates nine files; both flags yield 18. On the tested build the included
metadata checker achieves 18/18 exact; the readability-only baseline achieves
4/18 exact and wrongly accepts 14. The baseline score therefore exits 1.
The worked limited-validator example scores 8/18 exact outcomes (eight false
accepts and two wrong-rule outcomes); see [the adapter walkthrough](docs/outcomes.md).
These are synthetic conformance tests, not real-world detection rates.

## Check a delivery

```sh
renderfault-check ./delivery.mp4 --profile examples/portrait-125s.json
renderfault-timing ./delivery.mp4 --profile examples/portrait-125s.json
```

The strict JSON profile has nine fields:

| Field | Requirement |
| --- | --- |
| width, height | Coded dimensions, positive integers |
| fps | Exact average frame-rate ratio, string |
| sar | Exact sample aspect ratio, string |
| duration, duration_tolerance | Container seconds, decimal or fraction strings |
| audio_count | Required audio stream count, integer (0 allowed) |
| sample_rate, channels | Rate and channel count per audio stream when count matches |

One non-cover video and an absent/identity MOV display matrix are required.
Unmeasurable metadata is an error, not a pass. The optional timing command
checks integer presentation gaps/durations. It is **not** a general CFR or
decode test. Long/dense content may exceed the 1 MiB output cap; the command
returns an error, not a partial pass. A 125-second, 24 fps synthetic file was
verified at 3,000 packets; other lengths/rates are not guaranteed.
See the [measured portrait example](docs/benchmark.md) for a practical
comparison of these two checks on a full-length synthetic delivery.

Check exits: 0 compliant, 1 rule failure, 2 invalid profile/arguments,
3 unmeasurable/operational error. Harness observe returns 0 for a completed
report; score exits 0 for exact conformance, 1 for mismatch, 2 invalid inputs.

External validator observations can use the [typed outcome contract and worked adapter](docs/outcomes.md).
It never executes commands declared in a manifest. See [fixture details](docs/fixtures.md)
and [timing limits](docs/timing.md). See [CI and contribution checks](docs/ci.md).

```sh
python -m unittest discover -s tests -v
```

## Safety and scope

The checker snapshots ordinary local files, validates strict bounded JSON,
restricts MOV demuxer/protocol use, bounds process time and output, and reduces
the child environment. Linux probes have per-process address-space, CPU,
file-descriptor and core-dump limits. These are defensive limits, not a sandbox.
Use external isolation for hostile files. Windows descendant containment is not
guaranteed. The reduced environment does not pass loader/library-path variables
such as LD_LIBRARY_PATH; a non-self-contained native install may fail. The
Linux address-space cap may also be incompatible with some native builds.
A successful process exit does not actively terminate an unrelated surviving
descendant. Tool paths, host OS and native decoders must be trusted.

RenderFault does not guarantee full decoding, playback, audio loudness, AV sync,
visual frame uniqueness, artistic quality, every player transformation,
or verified external-validator honesty. No private media is required or included.

## Contributions

See [CONTRIBUTING.md](CONTRIBUTING.md) for reproducible bug reports, fixture
contributions, and voluntary early-user feedback. See [SECURITY.md](SECURITY.md)
for the supported scope and safe reporting procedure. Review [CHANGELOG.md](CHANGELOG.md)
for release limits. MIT License; provided without warranty.
