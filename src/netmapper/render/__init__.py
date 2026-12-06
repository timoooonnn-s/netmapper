"""The three ways a plan is written out, and what each one is for (0019).

| module | file | for |
|---|---|---|
| `html` | `plan-<site>-<stamp>.html` | reading it: four layers, search, click for detail |
| `drawio` | `plan-<site>-<stamp>.drawio` | changing it: plain XML, stable ids, free editor |
| `svg` | `plan-<site>-<layer>-<stamp>.svg` | printing it, and the notebook with no JavaScript |
| `term` | - | the run summary, `find` and `drift`, at a prompt |

Every file is complete on its own: no sidecar, no CDN, no fetch. `svg` holds the
drawing code the HTML uses as well, so the picture is the same picture whichever
file you open.
"""

from __future__ import annotations

from . import drawio, html, svg, term

__all__ = ["drawio", "html", "svg", "term"]
