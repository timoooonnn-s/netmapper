# 0015 - One topology, four layers you switch between

**2026-12-06**

## Context

Asked what goes on the plan, the user chose all four views - physical, fabric,
routing, inventory - with a constraint attached: "a bit of everything, whatever
the switch provides. Keep only important informations that the plan doesn't look
too scattered."

Those two pull against each other. Everything the switch provides, drawn at
once, on 150+ nodes, is unreadable. Choosing a subset up front means the view
someone needs is the one that was left out.

## Decision

One topology, drawn once, with four layers over it. One layer is on at a time;
the geometry never moves when you switch, so the picture you learned stays the
picture you are reading.

| Layer | On the node | On the link |
|---|---|---|
| **Physical** (default) | name, model | port at each end, speed, MLT/SMLT membership |
| **Fabric** | nickname, IS-IS area, BEB/BCB role | I-SIDs carried, vIST pairing, adjacency state |
| **Routing** | VRFs present | the VRF a link carries, next hops across it |
| **Inventory** | model, release, serial, uptime | - |

The default layer is deliberately the sparsest. Everything else is one click,
and nothing is on the picture that no layer asked for.

End devices are on no layer (0007, confirmed by 0013). They are what `find`
answers.

## Consequences

Each layer is a small, testable projection of one model rather than a separate
drawing, so a device that only answers some commands degrades per layer instead
of breaking the plan.
