# Security policy

## Supported scope

The 0.1.0 alpha is intended for local, trusted development workflows with
synthetic fixtures or authorized local media. Use a patched OS, trusted
FFmpeg/FFprobe binaries on absolute PATH entries, and a modern Python.

The checker uses strict bounded inputs, snapshots, constrained native
protocol/demuxer selection, reduced child environment, output/time bounds
and Linux per-process limits. These measures do not constitute a sandbox.
Native decoding may have vulnerabilities. Windows child-process limits are
not verified; macOS is not verified. A hostile same-user process or writable
parent directory is outside the file-snapshot trust model. For hostile media,
use OS-level isolation, least privilege, no secrets and no network access.

Fixture generation uses trusted built-in synthetic inputs and a trusted
local FFmpeg installation. It is not a general untrusted-input renderer.
Never run unreviewed external adapter code against sensitive data.

## Report a security concern

If a repository has private vulnerability reporting enabled, use its
Security tab to report privately. If private reporting is unavailable,
do not publish exploit details or sensitive data; ask the maintainer for
a secure reporting channel using a non-sensitive summary. No dedicated
security response SLA is promised for this alpha.

Please provide the version, environment, affected component, expected
and observed behavior, and a minimal synthetic reproduction with secrets
and private paths removed. Never attach private media or real credentials.
Keep details confidential until a fix or appropriate disclosure is agreed.

## Limitations

Release inventory and narrow credential-pattern screening are not a formal
security audit, CVE scan, penetration test, or guarantee of safety.
Do not advertise universal media validity or assume that a passing report
proves safe decoding, artistic quality, or synchronization.
