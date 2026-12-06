# 0019 - Every output is one file that stands alone

**2026-12-06.** Supersedes 0016 (self-contained HTML and draw.io XML).

## Context

0016 had the HTML file "save its layout next to itself". The user then named the
real constraint: the plan is produced on the jump host and has to reach a
Windows notebook "through a share, download or whatever".

That breaks the sidecar. Copy one file off a share and the layout is gone; copy
a folder and it is no longer a thing you can paste into a chat or attach to a
mail. Anything that is two files that need each other is the wrong shape here.

A second risk comes with the same move. A `.html` that arrives from a UNC share
or a download is zone-marked on Windows, and a strict policy is exactly where
local JavaScript stops running. It usually works. "Usually" is not what to build
the only output on.

## Decision

Three outputs. Each one is a single file that is complete on its own, and none
of them needs another.

| File | What it is for |
|---|---|
| `plan-<site>-<stamp>.html` | Reading it. Self-contained, the four layers of 0015, search, click a node for its detail. No CDN, no fetches. |
| `plan-<site>-<stamp>.drawio` | **Changing it.** Plain uncompressed XML, free offline editor on Windows, stable element ids so two plans diff instead of replacing each other. |
| `plan-<site>-<layer>-<stamp>.svg` (`--svg`) | Printing it, pasting it into a document, and the case where the notebook will not run local JavaScript. Zero script. One per layer, because without script there is nothing to toggle. |

The editable artifact is the `.drawio` file, not the HTML. Dragging a node in the
HTML is a transient convenience and is not saved anywhere - which is what lets
the HTML stay one file. Rearranging a plan for keeps is done in draw.io, on the
file you carried over.

That only works if the generated layout is good and **stable**: same input, same
picture, every run. Tiered placement, grouped per site and SPB area, ordered by
name and nickname. Deterministic layout is therefore a requirement, not a
nicety - it is what makes "no layout persistence" an acceptable answer.

Names carry site and timestamp so several plans can sit in one share folder
without colliding. No path, user name or host name from the jump host appears
inside any file.

## Consequences

Nothing to install on the notebook beyond a browser, and draw.io only if you
want to edit. One file is attachable, pasteable and e-mailable.

The HTML has an upper size worth watching: 150 nodes with four layers of detail
lands in the high hundreds of kilobytes. If it grows past a couple of megabytes,
detail moves behind the click rather than being inlined for every node.

A plan carries host names, addresses, serials and the whole topology. Moving it
to a notebook and mailing it on is a data-handling question in this company, so
`--anonymize` is offered, reusing the approach switch-migrator already took in
`anonymize.py`.
