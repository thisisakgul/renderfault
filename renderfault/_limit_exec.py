"""Trusted internal Linux-only exec launcher; not a sandbox."""
from __future__ import annotations

import os
import sys

LIMIT_SETUP_EXIT = 125


def tighten(which: int, soft_cap: int, hard_cap: int) -> None:
    import resource

    soft, hard = resource.getrlimit(which)
    # Never relax either existing limit, including when hard is finite.
    new_hard = hard_cap if hard == resource.RLIM_INFINITY else min(hard, hard_cap)
    new_soft = min(soft_cap, new_hard)
    if soft != resource.RLIM_INFINITY:
        new_soft = min(soft, new_soft)
    resource.setrlimit(which, (new_soft, new_hard))


def main() -> None:
    try:
        import resource

        if not sys.platform.startswith("linux") or len(sys.argv) < 2:
            raise ValueError("Linux launcher requires an executable")
        executable = sys.argv[1]
        if not os.path.isabs(executable):
            raise ValueError("Absolute trusted executable required")
        tighten(resource.RLIMIT_AS, 2 * 1024**3, 2 * 1024**3)
        tighten(resource.RLIMIT_CPU, 15, 17)
        tighten(resource.RLIMIT_NOFILE, 64, 64)
        tighten(resource.RLIMIT_CORE, 0, 0)
        os.execv(executable, sys.argv[1:])
    except (OSError, ValueError, ImportError, AttributeError):
        # Fixed message; never expose executable paths or caller environment.
        sys.stderr.write("RenderFault resource limit setup or exec failed\n")
        raise SystemExit(LIMIT_SETUP_EXIT) from None


if __name__ == "__main__":
    main()
