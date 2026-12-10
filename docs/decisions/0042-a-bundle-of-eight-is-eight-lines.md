# 0042 - A bundle of eight is eight lines, and all sixteen ends touch a box

Found by rendering a plan the size of the real one - 490 devices, 3917 links -
and measuring every line end against the box it claims to touch.

**3888 of 7834 ends, half of them, were floating in open space up to 50px from
their device.**

That is the complaint in plain numbers: "many lines aren't connected to their
start / source device". It was never a rendering problem in the browser and
never anything to do with the machine it was drawn on.

## What was wrong

Parallel links are fanned so a bundle reads as a bundle rather than as eight
lines converging on one point. The fan slid the whole segment sideways by a
perpendicular offset and then asked `_edge` where it crossed the box border.

`_edge` computes the border from a box's **centre**: `half_width / dx`. An
offset start is not the centre, so the border it returned was wrong by the
whole offset. With `LINK_SPACING` at 15 and bundles of eight, the outermost
line is offset 52px - and a device box is 54px tall. Half a box.

Nothing caught it because every test and every demo had bundles of two, where
the offset is 7px and the error is invisible. The density that exposes it is
not unusual: it is what an access layer cabled with 4- and 8-port MLTs looks
like, which is to say an ordinary estate.

## What it does now

The border is found first, from the true centre, and the fan then spreads each
end **along** that border, clamped to the box. `_fan_step` narrows the spacing
when a bundle is wider than the box is deep, so a fan of eight on a 54px box
packs tighter instead of hanging off it.

490 devices, 3917 links, 7834 ends, **0 outside a box**. 4710 land on the
border and 3124 land inside it, which is correct - boxes are painted over
links, so an end under a box is an end you cannot see hanging loose.

## What this says about the tests

512 tests pass and all of them passed before this fix too. The geometry here
is not the kind of thing a unit test finds on its own, because the failure is
not an exception or a wrong number - it is a number that is plausible and
wrong, in a picture nobody looked at.

So: `scratchpad/demo/make_dense.py` builds the dense estate and the geometry is
measured, not eyeballed - overlaps, boxes off the canvas, and every link end
against its box. There is also now a unit test for the specific worst case, a
bundle of eight between two boxes side by side.

The lesson is cheap to state and was expensive to learn twice in two days
(0041 was the same shape): **render it at real size and measure the picture.**

## Also in this change

Double-clicking the background leaves a focused view. Double-click is what gets
you in, so it is what people try to get out, and a plan of this size is one you
spend most of your time focused in. The button and Escape still work. It cannot
collide with focusing a device: that listener is on the device, and this one
checks the double-click was not on one.
