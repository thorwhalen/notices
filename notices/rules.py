"""Routing: which channels a notice goes to, decided by an ordered list of rules.

The shape is Prometheus Alertmanager's routing tree, flattened to one level: each rule has
matchers and a list of channels; the first rule that matches wins, unless it says
``continue = true``, in which case later rules are tried too and their channels added
(fan-out). When nothing matched, the default route applies.

A rule is a mapping (it comes from TOML or JSON)::

    {"match": {"kind": "errand"}, "channels": ["reminders"], "continue": true}
    {"match": {"urgency": ["high", "urgent"]}, "channels": ["phone"]}
    {"match": {"project": "client-*"}, "channels": ["slack"], "during": "work"}

Matchers test the notice's ``kind``, ``project``, ``urgency`` and ``tags`` (a tag matcher
matches when any tag matches). A value matches by equality, a list by any of
its items, and a string with ``*`` as a glob. ``during`` names an interval: the rule
applies only while the clock is inside it. Intervals are ``{"times": ["22:00-07:30"],
"weekdays": ["sat", "sun"], "tz": "Europe/Paris"}``; a time range may cross midnight, and
``tz`` (an IANA zone; default: this machine's zone) says whose clock the times are on, which
matters on a server running in UTC. The facade judges a route at the time the notice is
meant to arrive, not when it was sent.

>>> from notices.model import Notice
>>> rules = [{"match": {"kind": "errand"}, "channels": ["reminders"], "continue": True},
...          {"match": {"urgency": ["high", "urgent"]}, "channels": ["phone"]}]
>>> route(Notice("a", "buy milk", kind="errand", urgency="high"), rules, default=["mac"])
['reminders', 'phone']
>>> route(Notice("b", "ping"), rules, default=["mac"])
['mac']
"""

from __future__ import annotations

from datetime import datetime, time
from fnmatch import fnmatchcase
from typing import Any, Iterable, Mapping, Sequence

from notices.model import Notice

#: The notice fields a matcher may test.
MATCHABLE = ("kind", "project", "urgency", "tags")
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


def matches(notice: Notice, match: Mapping[str, Any]) -> bool:
    """Whether every matcher in ``match`` holds for ``notice``."""
    for key, expected in match.items():
        if key not in MATCHABLE:
            raise RuleError(f"cannot match on {key!r}; matchable: {MATCHABLE}")
        if key == "tags":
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


def route(
    notice: Notice,
    rules: Sequence[Mapping[str, Any]] = (),
    *,
    default: Iterable[str] = (),
    intervals: Mapping[str, Mapping[str, Any]] | None = None,
    now: datetime | None = None,
) -> list[str]:
    """The channel names for ``notice``, in order, without duplicates."""
    intervals = intervals or {}
    now = now or datetime.now().astimezone()
    chosen: list[str] = []
    for i, rule in enumerate(rules):
        if "channels" not in rule:
            raise RuleError(f"rule {i} has no 'channels': {dict(rule)}")
        during = rule.get("during")
        if during is not None:
            if during not in intervals:
                raise RuleError(f"rule {i} names an unknown interval {during!r}")
            if not in_interval(intervals[during], now):
                continue
        if not matches(notice, rule.get("match", {})):
            continue
        chosen += [c for c in rule["channels"] if c not in chosen]
        if not rule.get("continue", False):
            return chosen
    if not chosen:
        chosen = list(dict.fromkeys(default))
    return chosen
