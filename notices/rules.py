"""Routing: which channels a notice goes to, decided by an ordered list of rules.

The shape is Prometheus Alertmanager's routing tree, flattened to one level: each rule has
matchers and a list of channels; the first rule that matches wins, unless it says
``continue = true``, in which case later rules are tried too and their channels added
(fan-out). When nothing matched, the default route applies.

A rule is a mapping (it comes from TOML or JSON)::

    {"match": {"kind": "errand"}, "channels": ["reminders"], "continue": true}
    {"match": {"urgency": ["high", "urgent"]}, "channels": ["phone"]}
    {"match": {"project": "client-*"}, "channels": ["slack"], "during": "work"}

Matchers test the notice's ``kind``, ``project``, ``urgency``, ``tags`` (a tag matcher
matches when any tag matches) and its ``tier``. A value matches by equality, a list by any of
its items, and a string with ``*`` as a glob. ``during`` names an interval: the rule
applies only while the clock is inside it. Intervals are ``{"times": ["22:00-07:30"],
"weekdays": ["sat", "sun"], "tz": "Europe/Paris"}``; a time range may cross midnight, and
``tz`` (an IANA zone; default: this machine's zone) says whose clock the times are on, which
matters on a server running in UTC. The facade judges a route at the time the notice is
meant to arrive, not when it was sent.

A **tier** says how much a notice may interrupt (:func:`tier_of`): 1 interrupt, 2 inbox,
3 digest, 0 drop. It only matters where a route matches on it. Without tier rules it follows
urgency (``high``/``urgent`` 1, ``normal`` 2, ``low``/``min`` 3). Tier rules, shaped like
routes, set it by what the notice is::

    {"match": {"kind": "idle-prompt"}, "tier": 0}
    {"match": {"kind": "deploy-alarm"}, "tier": 1}
    {"match": {"project": "client-*"}, "tier": 3, "during": "night"}

Tier 1 is only for something the person can act on: a notice with no action and no ``url``
gets 2 instead, whatever asked for 1. The tier delivers nothing by itself: give each its
route (``match = { tier = 1 }``), and ``channels = []`` for the tier to be dropped.

>>> from notices.model import Notice
>>> rules = [{"match": {"kind": "errand"}, "channels": ["reminders"], "continue": True},
...          {"match": {"urgency": ["high", "urgent"]}, "channels": ["phone"]}]
>>> route(Notice("a", "buy milk", kind="errand", urgency="high"), rules, default=["mac"])
['reminders', 'phone']
>>> route(Notice("b", "ping"), rules, default=["mac"])
['mac']
>>> by_tier = [{"match": {"tier": 1}, "channels": ["phone"]},
...            {"match": {"tier": 0}, "channels": []}]
>>> quiet = [{"match": {"kind": "idle-prompt"}, "tier": 0}]
>>> route(Notice("c", "Deploy failed", urgency="high", url="https://x.test/run"),
...       by_tier, default=["mac"])
['phone']
>>> route(Notice("d", "waiting", kind="idle-prompt"), by_tier, tiers=quiet, default=["mac"])
[]
"""

from __future__ import annotations

from datetime import datetime, time
from fnmatch import fnmatchcase
from typing import Any, Iterable, Mapping, Sequence

from notices.model import Notice

#: The notice fields a matcher may test.
MATCHABLE = ("kind", "project", "urgency", "tags", "tier")
#: How much a notice may interrupt: 1 interrupt, 2 inbox, 3 digest, 0 drop.
TIERS = (0, 1, 2, 3)
#: The tier of a notice no tier rule matched, by its urgency.
DFLT_TIER_OF_URGENCY = {"urgent": 1, "high": 1, "normal": 2, "low": 3, "min": 3}
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class RuleError(ValueError):
    """A rule or interval that cannot be read; raised before anything is sent."""


def _value_matches(expected: Any, actual: Any) -> bool:
    if actual is None:
        return False
    if isinstance(expected, (list, tuple)):
        return any(_value_matches(e, actual) for e in expected)
    expected, actual = str(expected), str(actual)
    return fnmatchcase(actual, expected) if "*" in expected else actual == expected


def matches(
    notice: Notice, match: Mapping[str, Any], *, tier: int | None = None
) -> bool:
    """Whether every matcher in ``match`` holds for ``notice`` (``tier``: its tier)."""
    for key, expected in match.items():
        if key not in MATCHABLE:
            raise RuleError(f"cannot match on {key!r}; matchable: {MATCHABLE}")
        if key == "tier":
            if not _value_matches(expected, tier):
                return False
        elif key == "tags":
            if not any(_value_matches(expected, t) for t in notice.tags):
                return False
        elif not _value_matches(expected, getattr(notice, key)):
            return False
    return True


def _parse_range(text: str) -> tuple[time, time]:
    try:
        start, end = (time.fromisoformat(part.strip()) for part in text.split("-"))
    except ValueError as e:
        raise RuleError(f"bad time range {text!r}; write it as 'HH:MM-HH:MM'") from e
    return start, end


def in_interval(interval: Mapping[str, Any], when: datetime) -> bool:
    """Whether ``when`` falls inside a named interval, read on the interval's ``tz`` clock."""
    zone = interval.get("tz")
    if zone:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            tz = ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError) as e:
            raise RuleError(f"unknown time zone {zone!r} in an interval") from e
        local = (when if when.tzinfo else when.astimezone()).astimezone(tz)
    else:
        local = when.astimezone() if when.tzinfo else when
    days = interval.get("weekdays")
    if days:
        unknown = set(days) - set(WEEKDAYS)
        if unknown:
            raise RuleError(f"unknown weekdays {sorted(unknown)}; use {WEEKDAYS}")
        if WEEKDAYS[local.weekday()] not in days:
            return False
    ranges = interval.get("times")
    if not ranges:
        return True
    now = local.time()
    for start, end in map(_parse_range, ranges):
        inside = start <= now < end if start <= end else (now >= start or now < end)
        if inside:
            return True
    return False


def _applies(
    rule: Mapping[str, Any],
    label: str,
    intervals: Mapping[str, Mapping[str, Any]],
    now: datetime,
) -> bool:
    """Whether the rule's ``during`` (if any) holds at ``now``."""
    during = rule.get("during")
    if during is None:
        return True
    if during not in intervals:
        raise RuleError(f"{label} names an unknown interval {during!r}")
    return in_interval(intervals[during], now)


def _is_tier(value: Any) -> bool:
    return type(value) is int and value in TIERS  # not True, not 1.0


def check_tier_rules(
    tiers: Sequence[Mapping[str, Any]] = (),
    routes: Sequence[Mapping[str, Any]] = (),
    *,
    intervals: Mapping[str, Mapping[str, Any]] | None = None,
) -> None:
    """Raise :class:`RuleError` for any tier rule, or route tier matcher, that cannot work.

    Every rule is checked, not only the ones a notice happens to reach.
    """
    for i, rule in enumerate(tiers):
        label = f"tier rule {i}"
        if not _is_tier(rule.get("tier")):
            raise RuleError(f"{label} needs 'tier', one of {TIERS}: {dict(rule)}")
        match = rule.get("match", {})
        if "tier" in match:
            raise RuleError(f"{label} cannot match on 'tier': it is what sets it")
        unknown = set(match) - set(MATCHABLE)
        if unknown:
            raise RuleError(f"{label} cannot match on {sorted(unknown)}")
        if rule.get("during") is not None and rule["during"] not in (intervals or {}):
            raise RuleError(f"{label} names an unknown interval {rule['during']!r}")
    for i, rule in enumerate(routes):
        if "tier" not in rule.get("match", {}):
            continue
        wanted = rule["match"]["tier"]
        values = wanted if isinstance(wanted, (list, tuple)) else [wanted]
        if not all(map(_is_tier, values)):
            raise RuleError(f"rule {i} matches a tier that is not one of {TIERS}")


def asked_tier(
    notice: Notice,
    tiers: Sequence[Mapping[str, Any]] = (),
    *,
    intervals: Mapping[str, Mapping[str, Any]] | None = None,
    now: datetime | None = None,
) -> int:
    """The tier the rules (or the urgency) ask for, before asking whether one could act on it."""
    now = now or datetime.now().astimezone()
    check_tier_rules(tiers, intervals=intervals)
    for i, rule in enumerate(tiers):
        applies = _applies(rule, f"tier rule {i}", intervals or {}, now)
        if applies and matches(notice, rule.get("match", {})):
            return rule["tier"]
    return DFLT_TIER_OF_URGENCY[notice.urgency]


def tier_of(
    notice: Notice,
    tiers: Sequence[Mapping[str, Any]] = (),
    *,
    intervals: Mapping[str, Mapping[str, Any]] | None = None,
    now: datetime | None = None,
) -> int:
    """The notice's tier: the first tier rule that matches, else by urgency.

    >>> tier_of(Notice("a", "PR landed"))
    2
    >>> tier_of(Notice("b", "Look!", urgency="urgent"))  # nothing to act on
    2
    >>> tier_of(Notice.reminder("c", "Approve it", urgency="urgent"))
    1
    """
    tier = asked_tier(notice, tiers, intervals=intervals, now=now)
    return 2 if tier == 1 and not (notice.actions or notice.url) else tier


def route(
    notice: Notice,
    rules: Sequence[Mapping[str, Any]] = (),
    *,
    default: Iterable[str] = (),
    intervals: Mapping[str, Mapping[str, Any]] | None = None,
    now: datetime | None = None,
    tiers: Sequence[Mapping[str, Any]] = (),
    tier: int | None = None,
) -> list[str]:
    """The channel names for ``notice``, in order, without duplicates.

    ``tier``: the tier to match on, when the caller ranked the notice itself.
    """
    intervals = intervals or {}
    now = now or datetime.now().astimezone()
    check_tier_rules(routes=rules)
    if tier is None:
        tier = tier_of(notice, tiers, intervals=intervals, now=now)
    chosen: list[str] = []
    for i, rule in enumerate(rules):
        if "channels" not in rule:
            raise RuleError(f"rule {i} has no 'channels': {dict(rule)}")
        if not _applies(rule, f"rule {i}", intervals, now):
            continue
        if not matches(notice, rule.get("match", {}), tier=tier):
            continue
        chosen += [c for c in rule["channels"] if c not in chosen]
        if not rule.get("continue", False):
            return chosen
    if not chosen:
        chosen = list(dict.fromkeys(default))
    return chosen
