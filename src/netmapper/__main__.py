"""`python -m netmapper`, for a copy whose `src/` is already on the path.

The console script `netmapper` does the same thing, and so does `./netmapper` in
an unpacked bundle, which puts `src/` on the path first (0033). This is here so
that a jump host where nothing was installed - no entry point on the PATH, just
a copied folder - still has one obvious way to start it.
"""

from __future__ import annotations

import sys

from netmapper.cli import main

if __name__ == "__main__":
    sys.exit(main())
