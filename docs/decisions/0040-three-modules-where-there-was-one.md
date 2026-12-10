# 0040 - Three modules where there was one, and `--through` is gone

## `--through` is gone

It gated on the chain of devices between a box and the seed, rather than on the
box in front of it. "Read what lies past something called `gx-12-*`" sounds
useful and is not: to know what a given `--through` will include you have to
replay the crawl in your head, including which switch happened to report a
neighbour first, because that is what fixed the path. Every other scope limit
in netmapper can be checked against one device; this one could not be checked
at all.

It also cost more than the convenience was worth: `DialRules.gatekept`,
`Discovery._path_to`, a parent pointer per device maintained in two places, and
a paragraph in three documents. The parent pointer was its only user, so it
went with it, and `_place` is now one line.

`--dial-only` expresses what people actually wanted from it - "only these boxes
are mine to log in to" - and it is a question about a device.

## `collect.py` was 1230 lines doing four jobs

Four, not one: pacing a run and reporting on it, opening sessions, deciding
whether a device is in scope, and folding what came back into a graph. Two of
those came out.

**`scope.py`** holds every limit and the book-keeping they need. This was the
obvious cut: the state is self-contained (hop counts, which devices LLDP called
gear, what was refused and why), the question is one question, and **all three
scope bugs this tool has had were in here** - the roster filed as a distance
(0037), `--no-expand` skipping the finding (0039), and `--scope site` narrowing
to the `unplaced` bucket (0039). A module whose docstring says "every refusal
goes through `note`" is harder to get wrong than nine methods scattered through
a 700-line class.

**`claims.py`** holds what a neighbour's claim means: the capability tables,
the id for a device nobody has logged in to, and folding a claim onto a link.
All pure functions, which is why they are worth separating - the capability
parser is the one piece of string handling here that has silently changed what
an entire run reads. It understood VOSS's `Br / Rt` and not BOSS's `rB / rB`,
so for months an ERS's neighbours were classed as neither gear nor endpoint and
netmapper never crawled through one (0036). That table and its parametrised
test now sit where they can be read side by side.

**What did not come out, and why.** The absorb path - `_absorb`, `_fabric_node`,
`_seen_node`, `_links` - needs the index, the roster, the reports, the scope and
the options. Extracting it would mean either passing five collaborators to every
function or inventing a context object that is `Discovery` under another name.
It is not a seam; it is the middle of the thing. `Discovery` is 590 lines of
run loop, sessions and absorbing, and that is one job.

## Two one-liners that were in three places

`host_of` - what to dial: management address, else any address, else the bare
name - existed twice, once in `collect` and once in `locate`, and `scope` would
have been the third. `locate` was importing the private `collect._host_of` as
well as defining its own. It is `model.host_of` now, next to `short_name`,
because it is a fact about a device.

Worth recording how it got missed: a duplicate-body scan over the AST only
counts functions with three or more statements, so a one-line duplicate is
invisible to it. The scan is not the check; reading the imports is.
