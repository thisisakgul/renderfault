# Version 2 outcome contract

A manifest contains schema_version: 2, profile and cases. Each case has id,
file (id.mp4), expected_status, expected_rules, expected_error, sha256.
An observation report has schema_version: 2, manifest_sha256 (hash of exact
manifest bytes), and observations. Each observation has id, status,
failed_rules, error, sha256. Every known case must appear exactly once.

- pass: empty rule list, null error.
- fail: nonempty unique failing rule IDs, null error.
- error: empty failing-rule list, non-null recognized error code. Partial
  checker rule results are not a final validated ruling.

| expected / observed | pass | fail | error |
| --- | --- | --- | --- |
| pass | exact | false_reject | operational_mismatch |
| fail | false_accept | exact if rules match, otherwise wrong_rules | operational_mismatch |
| error | false_accept | operational_mismatch | exact if error matches, otherwise operational_mismatch |

Recognized codes: UNSUPPORTED_INPUT, INPUT_UNAVAILABLE, PROBE_UNAVAILABLE,
PROBE_TIMEOUT, PROBE_OUTPUT_LIMIT, PROBE_PIPE_ERROR, PROBE_LIMIT_SETUP,
PROBE_TERMINATED, PROBE_FAILED, PROBE_INVALID_JSON, PROBE_INVALID_STREAMS,
METADATA_UNAVAILABLE, VALIDATOR_ERROR. PROBE_FAILED denotes nonzero native
exit, not necessarily corruption. Linux launcher exit 125 is reserved for
setup/exec failure but the same native exit code is ambiguous. Signal
termination does not prove a resource limit was responsible. Use
VALIDATOR_ERROR for unmapped external failures, not a guessed classification.

Schema version 1 lacked typed error identity and is rejected for scoring.
Regenerate version 2 fixtures and observations rather than inventing codes.
A plain nine-field profile remains usable. Hashes bind declared bytes, not
proof a third-party validator actually inspected those bytes.

## Worked independent adapter

From the repository root or the extracted source distribution root, with
RenderFault installed or importable, run (the example is not in the wheel):

```sh
python -m examples.limited_validator ./my-corpus > limited.json
renderfault-harness score ./my-corpus limited.json
```

This demonstration deliberately checks only non-cover video count, coded
dimensions and container duration, using a separate fixed FFprobe query and
decision function. It uses the same defensively bounded process/snapshot
utilities rather than trusting file names or running commands from the
manifest. The expected outcomes are never supplied to its decision function.
It omits SAR, frame rate, audio and matrix checks by design. The non-cover
video selector excludes attached cover images. Container duration is checked
even when video count fails. This example is tested on Linux only.

For the 18-case corpus: 8 exact, 8 false accepts, 2 wrong rule sets.
The score exits 1. Contrast the 4/18 readability baseline and the full
18/18 included checker. This is how contributors can expose blind spots in
an existing validator without replacing that validator or treating a broad
failure as an exact result. **Do not use this limited example as a delivery
gate.** An unavailable tool must report an error; a changed fixture aborts
the report. An I/O error is distinguished from malformed/changed input.
Native errors carry a typed code separate from display text. This adapter uses the package's internal safety helpers, which
are not a stable public API in this alpha version.
