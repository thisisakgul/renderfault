# Changelog

## 0.1.0 — alpha release candidate

- Strict MP4/MOV metadata delivery contract with typed failures and exit codes.
- Synthetic corpus of nine basic cases, seven extended cases, and two optional
  display-transformation cases; expected outcomes specified independently.
- JSON conformance score and readability-only baseline; external adapter example.
- Optional packet presentation cadence check, separate from metadata checks.
- Bounded local probe execution and Linux resource limits.
- Offline wheel, source distribution, source tests and a draft pinned Linux CI
  workflow. No runtime Python package dependencies.
- Documented trust boundaries and reproducible reporting.

Validated locally on Linux; Windows, macOS, hosted CI, broad real-media
coverage, full decoding, and production reliability remain unverified.
