# 0009 - Terminal first, one HTML file, Mermaid

**Superseded by [0016](0016-output-formats.md).**

**2026-11-30**

## Context

Asked what the deliverable should be, the user said a terminal answer
preferably, or "a file that gets opened somewhere. Not a visio file or anything
complex. Just something simple."

The first implementation exported GraphML (yEd/Gephi) and DOT (Graphviz), both
of which need a tool the work server does not have, and GraphML was the last
thing keeping `networkx` in the dependency list.

## Decision

Three outputs:

- **terminal** - the device table, a neighbour tree, a device in detail, and the
  findings. This is the primary one.
- **one self-contained HTML file** - plain SVG and vanilla JavaScript, no CDN,
  no fetches, opens from `file://` under a locked-down browser.
- **Mermaid** - plain text to paste into documentation and wikis.

JSON stays, because it is the snapshot format. GraphML and DOT are dropped.

## Consequences

Nothing netmapper produces needs a tool that is not already on the work server
or in a browser.
