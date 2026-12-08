# 0029 - `find` resolves a host name through DNS

**2026-12-07**

**Answers a question left open in `QUESTIONS.md`** and bounds
[0007](0007-infrastructure-only.md)'s "no lookups" to what it was actually
about.

## Context

`find` takes a MAC, an address, or a name. The name was the open question: the
tool makes no network call of its own by design - no vendor lookup, nothing
that leaves the host (0007, and the whole reason `oui.tsv` is a file in the
package) - and asking DNS is a network call.

The owner's answer: *"find should be able to resolve a dns name through dns"*.

They are right, and the earlier worry conflated two different things. What 0007
rules out is netmapper phoning a stranger - a vendor API, an OUI service,
telemetry. The system resolver is not a stranger: it is the same resolver that
turns a switch name into a session, configured by the people who run the
network, and already trusted by every `ssh` in the estate.

It is also what people actually have. A ticket says "pc-4711 cannot print", not
`00:1b:4f:12:34:56`.

## Decision

A reference that is neither a MAC nor an address goes to `socket.getaddrinfo`
for an IPv4 address, and the answer says so: `pc-4711 resolved to 10.9.9.9
(DNS)`. On by default. `--no-dns` turns it off and the answer says *that*,
rather than the misleading "no name resolved to one".

A name DNS does not know gets `DNS has no IPv4 address for <name>` - the one
sentence that tells somebody whether to fix their reference or their resolver.

## Consequences

- This remains the only lookup netmapper makes outside the devices themselves.
  0007 is unchanged in substance: nothing is fetched from a vendor, no telemetry
  leaves the host, and the OUI table is still a file.
- IPv4 only, deliberately: the answer is looked up in ARP and FDB tables, and a
  name that resolves only to v6 would send `find` hunting for a MAC that an ARP
  table was never going to hold.
- The resolver's answer is a note on the answer, not a fact on the plan. A
  stored run is evidence of what the switches said; DNS is a question asked at
  the moment somebody ran `find`.
