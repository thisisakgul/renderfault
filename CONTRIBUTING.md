# Contributing to RenderFault

The project is an alpha conformance kit for local video delivery automation.
Useful contributions are small, reproducible checks that improve the accuracy
or clarity of the existing contract, not activity for its own sake.

## Report a false acceptance, false rejection, or wrong rule

First check the [supported contract](README.md#check-a-delivery),
[fixture definitions](docs/fixtures.md), and [limits](SECURITY.md).
Use a new, synthetic reproduction. Do not submit customer files, real
recordings, identifiable metadata, credentials, or private filesystem paths.
If a problem could expose private data or compromise a system, follow the
security reporting procedure instead of opening a public bug.

Copy this checklist into a report:

- RenderFault version:
- OS and version, Python version, FFmpeg and FFprobe versions:
- Exact command and sanitized profile:
- Minimal synthetic creation steps (no links to private files):
- Expected status, rule codes and reason for each:
- Actual status, rule codes, and sanitized output:
- Does the bundled reference fixture pass? Can another run reproduce it?
- What workflow was blocked?

A good error report distinguishes an operational error from a rule failure.
Do not infer from FFprobe failure alone that a video is necessarily corrupt.

## Add or correct a fixture

1. Start from a generated test pattern and diagnostic tone; no third-party
   footage, personal recordings, licensed songs, or proprietary samples.
2. State expected outcomes independently of what a validator reports.
3. Include a healthy control and a defect; use multiple-defect cases if the
   rule interaction matters. Preserve integrity hashes, deterministic reports,
   and the documented status/error codes.
4. Run `python -m unittest discover -s tests -v` with the required native
   tools. Include test results and platform details. Do not suppress failures
   or skips to manufacture a passing result.
5. Update the docs if the observable contract changes.

No API credentials or cloud account should be needed. Do not bundle native
FFmpeg executables; install trusted packages under applicable licenses.

## Early user feedback

If you independently decide to try the tool in a real workflow, please say
what you were trying to verify, which step was useful, whether it was clear
enough to reproduce, and where it failed. Reproduction must use synthetic
inputs, not the original file. Sharing feedback is voluntary; permission to
quote it is separate. There is no reward for stars, reviews, or activity.

The maintainer should prioritize independently reproducible issues and track
which reports led to fixes, documentation improvements, or clarified limits.
Avoid treating repository popularity, synthetic fixture scores, or an
unverified report as evidence of production reliability.

By submitting a contribution intended for inclusion, confirm that you have
the right to contribute it under the project's MIT license.
