"""Service level targets and the working-hours clock, as described in KB-073.

P1 runs day and night. Every other priority counts only working time: Monday to Friday, 08:00 to 18:00 local time.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

OPENS, CLOSES = time(8), time(18)
WORKING_DAY = timedelta(hours=10)
WARN_AT = 0.75


@dataclass(frozen=True)
class Target:
    respond: timedelta
    resolve: timedelta
    around_the_clock: bool
    promise: str  # how the first-response target is put to an employee


TARGETS = {
    "P1": Target(timedelta(minutes=15), timedelta(hours=4), True, "within 15 minutes"),
    "P2": Target(timedelta(hours=1), timedelta(hours=8), False, "within 1 working hour"),
    "P3": Target(timedelta(hours=4), 3 * WORKING_DAY, False, "within 4 working hours"),
    "P4": Target(WORKING_DAY, 5 * WORKING_DAY, False, "within 1 working day"),
}


def working_time(start: datetime, end: datetime, zone: ZoneInfo) -> timedelta:
    """Working time between two moments. Zero if `end` isn't after `start`."""
    start, end = start.astimezone(zone), end.astimezone(zone)
    total = timedelta()
    day = start.date()
    while day <= end.date():
        if day.weekday() < 5:
            opens = max(datetime.combine(day, OPENS, zone), start)
            closes = min(datetime.combine(day, CLOSES, zone), end)
            total += max(closes - opens, timedelta())
        day += timedelta(days=1)
    return total


def add_working_time(start: datetime, amount: timedelta, zone: ZoneInfo) -> datetime:
    """The moment at which `amount` of working time has passed since `start`."""
    moment = start.astimezone(zone)
    while True:
        opens = datetime.combine(moment.date(), OPENS, zone)
        closes = datetime.combine(moment.date(), CLOSES, zone)
        if moment.weekday() < 5 and moment < closes:
            moment = max(moment, opens)
            if moment + amount <= closes:
                return moment + amount
            amount -= closes - moment
        moment = datetime.combine(moment.date() + timedelta(days=1), OPENS, zone)


def elapsed(priority: str, start: datetime, end: datetime, zone: ZoneInfo) -> timedelta:
    if TARGETS[priority].around_the_clock:
        return max(end - start, timedelta())
    return working_time(start, end, zone)


def due(priority: str, start: datetime, amount: timedelta, zone: ZoneInfo) -> datetime:
    return start + amount if TARGETS[priority].around_the_clock else add_working_time(start, amount, zone)
