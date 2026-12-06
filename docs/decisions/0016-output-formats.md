# 0016 - Self-contained HTML and draw.io XML

**Superseded by [0019](0019-transportable-output.md).**

**2026-12-06.** Supersedes 0009 (terminal first, one HTML file, Mermaid).

## Context

0009 made the terminal the primary output, because that is what the incident
framing needed. 0013 changed the framing, so 0009 is wrong.

Offered Excel plus a diagram - on the grounds that switch-migrator's cabling
sheet shows the team already works from printed sheets - the user chose the
diagram instead: "HTML and drawio xml would be my call. or anything different to
display a network plan. whatever makes sense. Its about seeing how NETWORK
devices are connected."

So the picture is the deliverable, not the paperwork.

## Decision

Two outputs, both of them files that open with nothing installed beyond what is
already there:

- **one self-contained HTML file** - plain SVG and vanilla JavaScript, no CDN
  and no fetches, so it opens from `file://` under a locked-down browser. It
  carries the four layers of 0015, and it **saves its layout** next to itself:
  a box you drag stays where you put it on the next run, which is the difference
  between a plan that gets kept and one that gets redrawn by hand.
- **draw.io XML** - plain, uncompressed `.drawio`, so the plan is genuinely
  editable in an editor that is free and runs offline. Element ids are stable
  across runs so a regenerated diagram can be diffed rather than replaced.

JSON stays: it is the snapshot format, and what `find` and drift read.

Mermaid is dropped - it is unreadable past about thirty nodes, and the network
is five times that (0012). GraphML and DOT stay dropped (0009). Excel is not
built; if the tables turn out to be wanted, switch-migrator already writes
workbooks properly and should be the one to do it.

## Consequences

Nothing netmapper produces needs software the work server does not have.

Stable element ids and a persisted layout are now load-bearing requirements, not
niceties, and both are tested.
