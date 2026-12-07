# 0026 - The VRF rule compares summaries, not routing tables

**2026-12-07**

**Alongside [0025](0025-services-in-the-snapshot.md):** 0025 added what the
snapshot keeps for services, and this says what it will not keep for routes.

## Context

DESIGN section 7's last unwritten finding was "a VRF whose routes point where
its peers' do not", and `rules.NOT_YET` had named it since the rebuild on the
grounds that the snapshot could not feed it.

Two things turned out to be true when I looked rather than remembered.

The collection is already paid for. `_routing` runs `show ip route` and then
`show ip route vrf <name>` for every instance on every node, parses all of it,
uses it for the VRF summaries and the next-hop claims, and discards the
records. Writing the rule costs no command, no session and no second on a run.

The storage is not. Measured for the 168-device estate of 0012 at two VRFs a
device, against a plan that is 0.70 MB today: the prefix sets alone are 5.9 MB
at a thousand prefixes a VRF and 29.8 MB at five thousand; prefix and next hop
are 10.4 and 52.2 MB; the full records are 69.1 and 345.4 MB. A count and a
SHA-256 of the sorted prefix set would be 36 KiB flat. Comparing is cheap
either way - forty nodes of five thousand prefixes is 103 ms - but holding
every set in memory to compare at the end of a run is 28 MB at a thousand
prefixes and 257 MB at five thousand.

0019 says an artifact is one self-contained file somebody copies to a notebook
and mails to a colleague. 5.9 MB is eight times the plan and 69 MB is a
different tool with a different name.

## Decision

The rule is written, and it compares the per-VRF summary the snapshot already
carries: the prefix count, the default-route flag, the deduplicated next hops.
`vrf_peers_disagree` yields

- **`vrf-has-no-next-hop`** (warning): prefixes in the instance and nothing to
  send them to. True of a node on its own, so it needs no peer. Usually the VSN
  I-SID was never bound, or IS-IS is not redistributing.
- **`vrf-on-one-node`** (info): an L3 VSN with one member routes between its
  own interfaces and nothing else.
- **`vrf-default-route-disagreement`** (warning): unlisted traffic leaves one
  way from some nodes and is dropped at the others.
- **`vrf-empty-on-some-peers`** (warning) and **`vrf-prefix-counts-disagree`**
  (warning, at an order of magnitude): the instance exists and has learned
  nothing, or nowhere near what its peers learned.

**The GRT is excluded from the comparisons.** Every node has one, and a core
carrying a full table while an edge carries a default route is the normal shape
of a network rather than a finding. An L3 VSN is the opposite: it exists to be
the same at every node that joins it. `vrf-has-no-next-hop` still applies to
it, because that one is about a single node and not about peers.

**Only nodes that were read are compared.** Nothing in a snapshot says which
nodes *ought* to carry a VRF, and inventing that would turn every deliberate
two-node VSN into a finding against the other hundred and sixty. A node that
refused the login carries whatever it carries (0005), so it is left out and
`vrf-on-one-node` says "no other node *read* carries it" rather than claiming
the VRF is alone.

**The prefix sets are not stored, and the digest is not either, yet.** Which
prefix a peer is missing is question 2 in QUESTIONS.md, because it trades
0019's one-file promise for a degree of detail and that is the owner's trade to
make, not a rule's. `rules.NOT_YET` is down to exactly that.

## Consequences

- Section 7's list is fully written. What is left is detail, which is a
  different kind of gap and `NOT_YET` says which kind.
- The lab proves it on real input: `blue` exists on fe-03 and fe-04, and
  fe-04's copy has one prefix and no next hop. `test_the_lab_yields_the
  _findings_the_lab_has` asserts exactly that finding and no other VRF one.
- An order of magnitude is the threshold because peers of one VSN differ by a
  few local prefixes as a matter of course. `WILDLY_APART` is one constant with
  the reasoning next to it rather than a number inline.
- Nothing is added to the snapshot, so `--anonymize`, `drift` and the renderers
  are untouched. A VRF name was already swept (it is as often a customer's
  name) and a count was already compared between runs.
- If the answer to question 2 is the digest, this rule gains one check -
  "identical counts, different routes" - and the artifact grows 36 KiB. If it
  is the prefix sets, the rule's advice stops saying "the plan keeps counts,
  not routes" and 0019 gets a number written next to it.
