from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from tierzero.tickets.sla import TARGETS, Clock, add_working_time, clocks, working_time

LONDON = ZoneInfo("Europe/London")


def at(day: int, hour: int, minute: int = 0) -> datetime:
    """December 2026: the 7th, 14th and 21st are Mondays."""
    return datetime(2026, 12, day, hour, minute, tzinfo=LONDON)


MONDAY_9AM = at(7, 9)


@pytest.mark.parametrize(
    ("start", "end", "hours"),
    [
        (at(7, 9), at(7, 12), 3),
        (at(7, 6), at(7, 9), 1),  # before opening
        (at(7, 17), at(8, 9), 2),  # over night
        (at(11, 17), at(14, 9), 2),  # over a weekend
        (at(12, 9), at(13, 17), 0),  # only a weekend
        (at(7, 8), at(14, 8), 50),  # a full week
        (at(7, 12), at(7, 9), 0),  # the wrong way round
    ],
)
def test_working_time(start: datetime, end: datetime, hours: float) -> None:
    assert working_time(start, end, LONDON) == timedelta(hours=hours)


def test_working_time_over_a_clock_change() -> None:
    # The clocks go back on Sunday 25 October 2026.
    friday = datetime(2026, 10, 23, 17, tzinfo=LONDON)
    monday = datetime(2026, 10, 26, 9, tzinfo=LONDON)
    assert working_time(friday, monday, LONDON) == timedelta(hours=2)
    assert add_working_time(friday, timedelta(hours=2), LONDON) == monday


@pytest.mark.parametrize("start", [at(7, 6), at(7, 9, 30), at(11, 17, 45), at(12, 3), at(11, 18)])
@pytest.mark.parametrize("hours", [0.25, 4, 10, 30, 50])
def test_adding_is_the_reverse_of_measuring(start: datetime, hours: float) -> None:
    amount = timedelta(hours=hours)
    assert working_time(start, add_working_time(start, amount, LONDON), LONDON) == amount


def see(priority: str, now: datetime, created: datetime = MONDAY_9AM, **more: object) -> dict[str, Clock]:
    values: dict[str, object] = {"first_response_at": None, "resolved_at": None, "pauses": []} | more
    return {c.target: c for c in clocks(priority, created, now=now, zone=LONDON, **values)}  # type: ignore[arg-type]


def test_a_p3_ticket_through_its_life() -> None:
    assert see("P3", at(7, 10))["respond"] == Clock("respond", "running", 0.25, at(7, 13))
    assert see("P3", at(7, 12))["respond"].state == "warning"  # exactly 75%
    assert see("P3", at(7, 13))["respond"].state == "warning"  # the last moment that still counts
    late = see("P3", at(7, 13, 1))["respond"]
    assert late.state == "breached"
    assert late.due_at == at(7, 13, 1)
    answered = see("P3", at(8, 9), first_response_at=at(7, 11))
    assert (answered["respond"].state, answered["respond"].used) == ("met", 0.5)
    assert see("P3", at(8, 9), first_response_at=at(7, 14))["respond"].state == "breached"


def test_the_clock_stands_still_while_we_wait_for_the_employee() -> None:
    waiting = see("P3", at(9, 9), first_response_at=at(7, 9), pauses=[(at(7, 10), None)])["resolve"]
    assert (waiting.state, waiting.due_at) == ("paused", None)
    assert waiting.used == round(1 / 30, 4)
    back = see("P3", at(9, 9), first_response_at=at(7, 9), pauses=[(at(7, 10), at(8, 17))])["resolve"]
    assert back.used == round(3 / 30, 4)
    assert back.due_at == add_working_time(at(9, 9), timedelta(hours=27), LONDON)


def test_p1_never_stops() -> None:
    night = see("P1", at(12, 3, 12), created=at(12, 3), pauses=[(at(12, 3, 1), None)])["respond"]
    assert (night.state, night.used) == ("warning", 0.8)


def test_targets_match_the_published_policy() -> None:
    assert TARGETS["P1"].respond == timedelta(minutes=15)
    assert TARGETS["P2"].resolve == timedelta(hours=8)
    assert TARGETS["P3"].resolve == timedelta(hours=30)  # 3 working days of 10 hours
    assert TARGETS["P4"].resolve == timedelta(hours=50)
