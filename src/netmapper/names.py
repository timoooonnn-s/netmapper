"""What a host name is allowed to tell netmapper, and what it is not.

A naming convention is somebody's habit. It is usually right, it is nobody's
source of truth, and 0032 is explicit that netmapper never picks a driver from
one: a wrong guess there costs a second login and a confused plan. So the two
things a name may do are both things the operator asked for in writing, in
`netmapper.toml`:

*It may say what a box probably is* - a switch, a router, a firewall, a load
balancer - for the hundred devices around the fabric that nobody will ever log
in to. That is the difference between a plan with a grey blob on the edge of it
and a plan that shows where in the network you are standing. The guess fills a
role that is still `UNKNOWN` and never overrides one a device gave about itself,
and it is recorded as `Source.NAME`, which is the weakest source there is, so
`netmapper show` says a name is where it came from.

*It may stop a login.* `[dial] only` and `never` are name patterns, and they are
the one scope gate that also binds the fabric: a hop limit is a guess about how
far is too far, but "never log in to anything called `fw-*`" is a statement
about this estate that netmapper is in no position to second-guess.

The pattern dialect is the one network teams already write their naming
standards in, not fnmatch:

    ?   any one character          x   any letter
    0   any digit                  *   anything, usually the domain
    \\x  a literal x

so `??-??-s00-??*` is the house switch pattern and matches `gx-11-s72-p1` and
`gx-11-s72-p1.example.net` both. Three rules go with it:

*A pattern is matched against the whole name, and against the short form of
it.* `*` is anywhere, not only at the end, so a domain is `*.fra.example.net`
and a middle is `*-s72-*`.

*A pattern with no `-`, `.` or `_` in it is matched against each segment too.*
`s00` means "something with an s-and-two-digits segment", which is how a
restriction is written for one position of a name without spelling out the rest
of it. A pattern that does have separators is positional, always.

*`x` and `0` are never literals.* That is the one sharp edge: `gx-11-*` also
matches `ga-11-anything`, and `g\\x-11-*` is how you say you meant the letter.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from .model import Device, Evidence, Role, Source, short_name

# What counts as a segment boundary in a host name, for a pattern that describes
# one segment rather than a whole name.
SEGMENT = re.compile(r"[-._]")

# The dialect, one character at a time. Anything not in here is a literal.
CLASSES = {
    "?": ".",
    "*": ".*",
    "x": "[a-z]",
    "0": "[0-9]",
}

# What a `[roles]` table may be keyed by, and the role each word means. The
# words are the ones an operator uses; `access` is what the model calls a switch
# outside the fabric, and a name is never evidence that a box is inside one.
ROLE_WORDS: dict[str, Role] = {
    "switch": Role.ACCESS,
    "router": Role.ROUTER,
    "firewall": Role.FIREWALL,
    "loadbalancer": Role.LOADBALANCER,
}


class PatternError(ValueError):
    """A pattern that cannot be compiled. Carries the pattern and the reason."""


@dataclass(frozen=True)
class Pattern:
    """One host name pattern, as written and as compiled."""

    text: str
    regex: re.Pattern[str] = field(compare=False, repr=False)

    @classmethod
    def parse(cls, text: str) -> Pattern:
        written = text.strip()
        if not written:
            raise PatternError("an empty pattern matches nothing useful")
        return cls(text=written, regex=re.compile(_translate(written.lower())))

    @property
    def per_segment(self) -> bool:
        """Does this pattern describe one segment of a name rather than all of it?

        A pattern with no separator in it cannot match a name like
        `gx-11-s72-p1` as a whole, and somebody who writes `s00` means the
        segment: "anything with an s-and-two-digits piece in its name". A
        pattern that does have separators is positional and is only ever matched
        against the whole thing, so `??-??-s00-??*` stays as strict as it looks.
        """
        return not any(separator in self.text for separator in "-._")

    def matches(self, name: str) -> bool:
        """Does this name match? The whole name, its short form, or a segment.

        Three tries, because the same device is known by three spellings and a
        pattern should not stop matching when a neighbour happens to report the
        domain: a pattern ending in `*` is written for the fully qualified name,
        one without is written for the short one, and a separator-free pattern
        is written for a single segment of either.
        """
        lowered = (name or "").strip().strip('"').lower()
        if not lowered:
            return False
        if self.regex.fullmatch(lowered) or self.regex.fullmatch(short_name(lowered)):
            return True
        return self.per_segment and any(
            self.regex.fullmatch(segment) for segment in SEGMENT.split(lowered) if segment
        )


def _translate(pattern: str) -> str:
    """The dialect to a regex. Raises `PatternError`; never a regex error."""
    out: list[str] = []
    index = 0
    while index < len(pattern):
        character = pattern[index]
        if character == "\\":
            if index + 1 >= len(pattern):
                raise PatternError(f"{pattern!r} ends in a backslash with nothing to escape")
            out.append(re.escape(pattern[index + 1]))
            index += 2
            continue
        out.append(CLASSES.get(character) or re.escape(character))
        index += 1
    return "".join(out)


def parse_patterns(texts: Iterable[str]) -> tuple[Pattern, ...]:
    """Every pattern in a list, or `PatternError` for the first bad one.

    An empty list is no patterns, which is a thing to mean. An empty string in
    a list is not: a line that matches nothing, silently, is a restriction
    somebody believes is in force.
    """
    return tuple(Pattern.parse(text) for text in texts)


@dataclass(frozen=True)
class RoleClass:
    """One `[roles]` entry: the word that was written, and what it matches."""

    word: str
    role: Role
    patterns: tuple[Pattern, ...] = ()

    def match(self, name: str) -> Pattern | None:
        return next((pattern for pattern in self.patterns if pattern.matches(name)), None)


@dataclass(frozen=True)
class RoleRules:
    """What the host names on this estate mean, in the order they were written."""

    classes: tuple[RoleClass, ...] = ()

    def guess(self, name: str) -> tuple[Role, Pattern] | None:
        """The role this name suggests, and the pattern that suggested it."""
        for entry in self.classes:
            matched = entry.match(name)
            if matched is not None:
                return (entry.role, matched)
        return None

    def classify(self, devices: Iterable[Device]) -> int:
        """Fill in the role of every device that has none. Returns how many.

        Only a device whose role is still `UNKNOWN` is touched: what a box said
        about itself always wins over what somebody called it (0032). The guess
        goes on the device's own evidence, so the plan can be asked where it
        came from.
        """
        filled = 0
        for device in devices:
            if device.role is not Role.UNKNOWN:
                continue
            guessed = self.guess(device.name or device.mgmt_address)
            if guessed is None:
                continue
            role, pattern = guessed
            device.role = role
            device.evidence.append(
                Evidence(
                    source=Source.NAME,
                    detail=f"named like a {_word_for(self.classes, role)} ({pattern.text})",
                )
            )
            filled += 1
        return filled


def _word_for(classes: Iterable[RoleClass], role: Role) -> str:
    """The word the operator wrote for this role, so the plan uses their word."""
    return next((entry.word for entry in classes if entry.role is role), str(role))


@dataclass(frozen=True)
class DialRules:
    """Which names this run may log in to. Empty means "no opinion", not "none".

    Three gates, and they are not the same kind of thing.

    `only` and `never` are about identity - which boxes on this estate are and
    are not ours to touch - which is why they belong in `netmapper.toml` and why
    `never` wins over `only`: one is where somebody thinks the crawl should go,
    the other is a box they know it must stay off.

    `through` is about direction, and is a flag and nothing else. "Expand toward
    the other data centre and nowhere else" is true of one run, never of an
    estate, and a stale direction in a config file would quietly truncate every
    run after the day it was written (0034).
    """

    only: tuple[Pattern, ...] = ()
    never: tuple[Pattern, ...] = ()
    through: tuple[Pattern, ...] = ()

    @property
    def restricts(self) -> bool:
        return bool(self.only or self.never or self.through)

    def refusal(self, name: str) -> str:
        """Why this name may not be dialled, or "" when it may.

        The reason names the pattern that did it, so the plan's `out-of-scope`
        finding groups devices by the line of config that kept netmapper out.
        """
        for pattern in self.never:
            if pattern.matches(name):
                return f'netmapper.toml says never dial "{pattern.text}"'
        if not self.only:
            return ""
        if any(pattern.matches(name) for pattern in self.only):
            return ""
        wanted = ", ".join(f'"{pattern.text}"' for pattern in self.only)
        return f"netmapper.toml dials only {wanted}, and this is not one of them"

    def gatekept(self, path: Sequence[str]) -> str:
        """Why no device on the way here opened the door, or "" when one did.

        `path` is the chain of names from the device back towards the seed, the
        device's own name first and the seed left out of it: the seed is on
        every path, so letting it match would make `--through` restrict nothing.
        """
        if not self.through:
            return ""
        if any(pattern.matches(name) for name in path for pattern in self.through):
            return ""
        wanted = ", ".join(f'"{pattern.text}"' for pattern in self.through)
        return f"nothing on the way to it matched --through {wanted}"

    def describe(self) -> str:
        """One clause for the bounds line a run prints before it starts."""
        parts = []
        if self.only:
            parts.append("only " + ", ".join(pattern.text for pattern in self.only))
        if self.never:
            parts.append("never " + ", ".join(pattern.text for pattern in self.never))
        if self.through:
            parts.append("only via " + ", ".join(pattern.text for pattern in self.through))
        return ("dials " + "; ".join(parts)) if parts else ""


__all__ = [
    "ROLE_WORDS",
    "DialRules",
    "Pattern",
    "PatternError",
    "RoleClass",
    "RoleRules",
    "parse_patterns",
]
