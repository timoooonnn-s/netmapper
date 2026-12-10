# 0041 - A plan you cannot zoom into is a picture

Two bugs found by rendering a 230-device plan and looking at it, which is the
only way either of them was ever going to be found.

## The zoom did nothing above `fit`

`#plan-svg{max-width:100%}`, added in 0038 when the canvas was centred, pinned
the drawing to the pane's width whatever the zoom said. Every control still
worked. The readout still said `400%`. The inline width really was `15800px`.
The picture never moved.

On a 230-device plan `fit` is about 15%, so the entire useful range of the zoom
was dead, and the bigger the estate the worse it got - exactly backwards. This
is the kind of bug that no amount of reading the JavaScript finds, because the
JavaScript is correct.

`justify-content:center` on the same container was the second half of it. An
overflowing flex child centred that way has its left edge outside the scroll
range: there is no scrollbar position that reaches it, so on a wide plan you
lose the left of the drawing permanently. `margin:auto` on the child centres it
while it fits and gives way to the scrollbars when it does not.

The steps now run `0.05` to `8` rather than `0.2` to `4`. The ceiling is for
reading a port label on a plan of four hundred; the floor is below any plan's
`fit`, so stepping down always moves.

There is a test, and it asserts about the CSS rather than about behaviour,
because the bug was in the CSS and a headless test cannot see a picture.

## An unknown area is not an area

Groups are keyed on site **and** SPB area. An unread device has no area -
nobody logged in to ask it - so every site was drawn as two frames: its
switches in one, and the LLDP-seen gear nobody dialled in another, placed
wherever the grid put it. On the 230-device plan that was 14 frames for 6
sites, and every unread device sat across the page from the switch that
reported it with its link stretched across the whole drawing.

A device whose area nobody knows is now drawn with its site, in whichever area
most of that site's devices are in. Only a **known** area that disagrees still
splits a site, which is the case the grouping was for: one campus, two SPB
areas, drawn apart.

14 frames became 8, and the canvas went from 4852x4056 to 3950x3572 with the
same devices on it.

This is the same mistake as scoping a run to the `unplaced` bucket (0039), and
it is worth naming the shape: **a placeholder for "we do not know" must not be
treated as a value.** Twice now it has been, in two unrelated parts of the
tool, and both times the result was confident nonsense rather than a visible
gap.

## What the exercise was

`scratchpad/demo/make.py` builds a plan the size of the one that broke - two
BCBs, a BEB pair per site, 30 access switches dual-homed per site, routers,
LLDP-seen gear, endpoint counts on ports - and renders it. The geometry is then
measured rather than eyeballed: overlapping boxes, boxes outside the canvas,
and for every link end, whether it sits on the border of the box it names. 862
ends, 0 off-border, in the live DOM as well as in the layout.

Keep doing this. Both bugs in this record were invisible to 510 passing tests.
