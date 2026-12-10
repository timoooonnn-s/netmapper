# 0038 - A plan of four hundred has to be readable

A four-hundred-device run rendered as a star: lines sprayed across eight
thousand pixels of canvas, most of them apparently starting nowhere, boxes in
two hundred separate groups. The data was right. The page was useless.

## What was wrong

**Every oddly-named device became its own site.** A site is read off the front of
a host name, two segments of it: `fr-01-s00-a001` is a device at `fr-01`, which
is right. But `unknown-003` has only two segments, so the whole name was taken
as a site - and every distinct site is a drawn group. Two hundred phones, access
points and servers meant two hundred groups of one box each, spread over a
canvas big enough to hold them all. A name has to have **more** segments than we
take, or what we took was not a site, it was the name.

**A tier wrapped at six boxes a row, always.** Right for the handful of cores in
a site; for two hundred access switches it is a column thirty rows deep, which
is why the canvas was eight thousand pixels tall. Big tiers now wrap towards a
rectangle.

**Links were drawn centre to centre.** Boxes are painted over the links, so a
line crossing behind three other boxes looks like three lines that start
nowhere. Lines now stop at the border of the box, so every line visibly leaves
one box and arrives at another.

**`fit` fitted the width only**, so the bottom of an estate plan was below the
fold at the one zoom level that promises to show everything, and the picture sat
hard against the top left corner. It now fits both ways, centred, with room
around it.

## What was added

**A typed zoom.** The buttons step through a fixed ladder, which is fine until
the plan you have wants 43%.

**Focus.** Double-click a device to keep it and what it is cabled to and hide
the rest; shift and double-click to add another; escape to bring it all back.
Hidden rather than dimmed, because at this scale dimmed spaghetti is still
spaghetti. Nothing is written and nothing is deleted - the question it answers
is "which of these four hundred boxes are mine, and what do they touch", and a
plan this size cannot answer it with every box on screen.

**`netmapper anonymize`**: a pseudonymous copy of a run that has already been
taken. `plan --anonymize` has to be decided before the sweep, which is the wrong
moment - the plan worth sharing is usually one taken days ago for another
reason. The copy is a run of its own, the original stays, and the mapping back
is written nowhere, because a file that turns the pseudonyms into the real names
kept next to the pseudonyms *is* the real names (0019).

**One-sided LLDP is not a finding at a border.** Both ends have to have been
read for it to mean anything. Every bounded run has a boundary, and every device
on it reports neighbours netmapper never logged in to: of course they did not
report back, nobody asked them. That rule was firing on most of the edge of
every scoped run, which is most of the findings and none of the problems.

**Endpoints are a count, not a node.** A device that calls itself a telephone, a
station or an access point is counted on the port it was seen on and gets no box
of its own. 0007 already said end devices are on no layer and 0022 already said
`find` answers where they are plugged in, live, off the switch - the renderer
was simply not doing what those decisions said. `--with-endpoints` puts them
back for a run. Silence is not an endpoint: a device that sends no capabilities
at all keeps its node, because dropping the boxes nobody can describe is how a
map loses a switch.
