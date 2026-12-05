"""The command line: ``notices <verb>``, generated from :mod:`notices.tools` by ``cw``.

Results print as JSON, since the main callers are agents. An expected failure (an unknown
channel, a bad time, a missing secret) is one line on stderr and exit status 1.
"""

from __future__ import annotations

import functools
import json
import sys

from notices.tools import _dispatch_funcs


def _cli_func(func):
    """Print the result as JSON; an expected failure is one line on stderr, exit 1."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            result = func(*args, **kwargs)
        except (LookupError, ValueError) as e:
            print(f"notices: {e}", file=sys.stderr)
            raise SystemExit(1) from None
        print(json.dumps(result, indent=2, default=str))

    return wrapper


def main(argv=None):
    import cw

    # cw returns the exit status rather than exiting, so raise it (else errors exit 0).
    raise SystemExit(
        cw.dispatch(
            [_cli_func(f) for f in _dispatch_funcs],
            argv,
            egress=lambda result, **kwargs: None,
        )
    )


if __name__ == "__main__":
    main()
