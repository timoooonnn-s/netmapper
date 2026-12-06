"""`python -m netmapper`, which is how it is run from a checkout and from the bundle.

The console script `netmapper` does the same thing; this is here so that a jump
host where nothing was installed - no entry point on the PATH, just a copied
folder or the zipapp - still has one obvious way to start it.
"""

from __future__ import annotations

import sys

from netmapper.cli import main

if __name__ == "__main__":
    sys.exit(main())
