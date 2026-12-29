# CI and contribution checks

The proposed workflow runs on GitHub-hosted Ubuntu 24.04 with Python 3.12
and 3.13, installs the distribution's signed FFmpeg package, checks display
options, and requires a complete passing, skip-free conformance suite.

The workflow uses read-only repository-content permissions, full commit SHA
pins for the two official GitHub actions, no persisted checkout credentials,
no secrets, no cache, no deployments, and no artifact/publication steps.
The pull request event is not the privileged target event. All tests use
generated local fixtures and run on hosted, disposable workers.

Pins checked 2026-12-29 against official release and commit pages:
- [checkout v7.0.1](https://github.com/actions/checkout/releases/tag/v7.0.1)
  [full commit](https://github.com/actions/checkout/commit/3d3c42e5aac5ba805825da76410c181273ba90b1).
- [setup-python v7.1.0](https://github.com/actions/setup-python/releases/tag/v7.1.0)
  [full commit](https://github.com/actions/setup-python/commit/6d4fd22b20465ccc0f7354476588e8df7c9ca0e0).
- [GitHub security guidance](https://docs.github.com/en/actions/reference/security/secure-use)
  and [FFmpeg 6.1 option source](https://ffmpeg.org/doxygen/6.1/ffmpeg__opt_8c_source.html).

The Ubuntu runner and distribution package revisions are not immutable; this
is a compatibility matrix, not a reproducible build environment. Locally
the full 41-test suite passed with zero skips on Linux/Python 3.12.16 and
3.13.5 with FFmpeg 7.1.6. The 3.12.16 suite also passed against the installed
wheel in a fresh environment, including the four installed command entry
points (tested separately). The YAML has been inspected structurally. An independent review on Linux/Python 3.13.18
with Ubuntu FFmpeg 6.1.1-3ubuntu5 exercised the exact adapter query, valid,
corrupt, audio-only and two-video inputs and both display-option greps;
it did not run RenderFault or GitHub Actions. Hosted GitHub Actions have not yet been executed; the local 3.13.5 run is not
a hosted Ubuntu matrix result. Tests generate media
locally and compare contract properties, not a cross-version fixed file hash. Do not add a passing CI badge before a real run.

Maintain the full commit pins and review release notes before updates. Report
failures with exact OS, Python and FFmpeg versions and synthetic media only.

Publish only a clean, explicitly reviewed source tree: never stage a working
directory containing generated corpora, reports, environments, private inputs,
credentials, or experimental logs. A .gitignore is not a security boundary.
