# 0027 - Every prefix, but only when asked for

**2026-12-07**

**Answers the question [0026](0026-vrf-peers-from-the-summary.md) left open:**
0026 said the VRF rule compares summaries and that storing the prefixes was the
owner's trade to make. It was made: the default stays small, and the detail is
a flag.

## Context

0026 measured what keeping routes costs and recommended keeping none of them.
The owner's answer was that the default should stay at 0.70 MB *and* that the
detail should be available, as a verbose mode, on the condition that what it
does to the size of the file is written down where somebody chooses it.

That is a better answer than either of mine. The reason to keep the snapshot
small is that 0019 promises one mailable file; the reason to want the prefixes
is that "which prefixes is my peer missing" is the actual question. Those only
conflict if one run has to serve both.

## Decision

`netmapper plan --with-routes` keeps every prefix of every VRF of every device,
with the next hops the switch printed for it. Without the flag, nothing changes:
the summary is what it was, and `Vrf.routes` is empty.

**It changes what is stored, never what is run.** The commands, the number of
sessions and the time a run takes are identical. `_routing` already reads every
table on every node, uses it for the summary and the next-hop claims, and
discards it.

**What one route keeps.** The prefix, and every next hop the table gave for it,
deduplicated - 43 bytes of JSON. Not the cost, the age, the protocol, the
interface or the route type. A prefix with two equal-cost paths is one route
with two next hops, because the question is "can this node reach it and does
its peer agree", not "by how many paths".

**A local route keeps the next hop the switch printed**, which for a `LOC`
route is the node's own address. The summary drops local hops, because a local
hop attributes no link. Here it is the opposite: if local routes arrived with
an empty next hop, an empty next hop would mean either "this subnet is mine" or
"I cannot reach this", and the one finding worth making out of per-prefix data
is exactly that difference.

**The verbose snapshot is written compact.** `indent=2` exists so a person can
read a snapshot, and it costs little on the default one: 1.24 MB as written at
estate size, 0.66 MB of it data. On a verbose one the same indenting is roughly
three times the bytes - 45 MB against 15 MB at a thousand prefixes a VRF - and
nobody reads that by eye.

(0026 and the records before it say the plan is 0.70 MB at estate size. That
was the compact measure of the same data, taken before anything needed to care
what the file on disk weighed. The file has always been the indented one. Both
numbers are now in the README, where somebody choosing the flag can see them.)

**The size is printed, documented and measured.** `plan` says on stderr before
the run that the snapshot will be much larger, prints the file's size next to
its path once it is over 2 MB, and the README carries the measured table: 1.2
MB for the summary, ~4 MB at 200 prefixes a VRF, ~16 MB at 1 000, ~76 MB at
5 000, for the 168-device estate of 0012. `test_scale` pins both the summary
budget and the cost of one route, so the table cannot drift away from the
code. 0019's "one file somebody mails" is
not bent quietly: it is a flag with a number on it.

**It is a flag and not a config key.** A standing default in `netmapper.toml`
is how somebody ends up with a 70 MB file they did not choose, months after
whoever set it left.

## Consequences

- Two findings exist only in a verbose run: `vrf-prefixes-missing-on-peers`
  (grouped by who is missing them, naming six and counting the rest) and
  `vrf-prefix-unresolved` (a prefix a node holds and cannot forward while a
  peer can). `vrf-prefix-counts-disagree` stands down when the prefixes are
  there - "one peer is short by 300" is the same fault said worse.
- A prefix counts as one the peers have when at least half of them have it.
  Every member of an L3 VSN should learn every prefix in it, but people filter
  and redistribute on purpose, and half is where "one node knows something"
  becomes "this node is the odd one out".
- `drift` names the prefixes a VRF gained and lost when both runs kept them,
  including the change a summary cannot see: the count held and the set moved.
- `--anonymize` replaces a prefix through the same vault as an address, keeping
  the prefix length, so a prefix and an interface in one subnet stay in one
  subnet. `0.0.0.0/0` is nobody's address and stays. The leak sweep is tested
  against a verbose plan of the real lab, because a route is the one thing in a
  snapshot that is nothing but addresses.
- The HTML, drawio and SVG are unchanged, in content and in size. They show the
  summary. The routes live in `run.json`, so the plan somebody is handed is the
  same plan either way, which is what keeps 0019 true for the artifacts that
  travel.
- An old snapshot still loads: `_build` defaults a field that is not there, and
  a test pins that.
- `rules.NOT_YET` is empty for the first time since the rebuild.
