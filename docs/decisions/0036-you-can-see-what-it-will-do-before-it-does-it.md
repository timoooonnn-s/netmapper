# 0036 - You can see what it will do before it does it

A first run in a real estate seeded one access switch with `--depth 3` and put
fourteen hundred devices on the plan. Nothing malfunctioned. Every number was
the documented default. The operator still could not have predicted any of it,
and that is the fault.

Three things were wrong, and only the third is about scope at all.

**`--depth 3` did nothing.** The LLDP crawl stops at the tighter of `--depth`
and `--expand-hops`, and `--expand-hops` defaults to 2. So `--depth 3` asked for
something looser than the limit already in force, and the run was the default
run. Two knobs that silently take a minimum of each other are one knob and one
lie.

**The sweep was silent.** One line per wave, and a wave is a hundred and fifty
sessions at four at a time. The difference between working and hung is invisible
for six minutes at a stretch.

**Nothing was asked.** Two hundred logins happened because two hundred logins
were within the defaults. The operator's actual question - "what is it going to
touch?" - had no answer short of running it and watching.

## What we do

**`--dry-run`**: read the seed, then print every device a real run would dial
next, grouped by why, and stop. One session, no files. The list comes from the
code that does the dialling, because a preview assembled by a second
implementation is a preview that lies. Narrowing and trying again costs one
login, so the scope can be settled before anything sweeps.

**`--scope seed|fabric|site|estate`**: one word for a coherent set of limits,
with the dozen fine flags still underneath and still winning. `seed` is one
login: the whole fabric named from its roster, every neighbour drawn, nothing
else touched. That is "where am I" answered for the price of one session, which
is what most first runs actually want.

**`--confirm`**: before each wave, how many sessions and roughly how long, then
`y`, `a` for all the rest, `n` to stop, `l` to list them. `a` exists because the
question is worth asking once and then being done with. The hook in `collect` is
a callback, not a prompt: discovery does no I/O, and a run nobody is watching -
a pipe, a test - is never left waiting on an answer.

**`--for 5m`**: stop opening sessions after a wall-clock budget. "It will not be
in your network longer than five minutes" is a sentence that can go to a change
board.

**Per-device progress**: one line per device as it finishes, with its status and
how long it took. The timings are also what the next wave's estimate is made of,
which is the honest amount of rough: real sessions, this link, these
credentials.

**A run that stops early still writes its plan.** The time budget, a declined
wave and ctrl-c all end the same way: what was read is saved, and `run.stopped`
says why, as a finding on the plan. A long sweep that threw away its work when
interrupted is a sweep nobody dares start, which makes every run longer than it
needed to be.

**The bounds line names the binding limit.** If `--depth` is not the thing
actually stopping the crawl, the line says so and says what is.

## Also fixed here

`_is_network_gear` matched capability *words* (`Br`, `Rt`), so BOSS switches -
which print IEEE flag letters, `rB / rB` for a router-capable bridge - were read
as neither bridge nor router. netmapper had never crawled through an ERS's
neighbours. Capabilities are now parsed in both notations, and a device that
calls itself a telephone or a station is not dialled even when it also claims to
bridge, because a phone with a switch port in it is a phone.
