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


@dataclass(frozen=True)
class Clock:
    """One target of one ticket, seen at one moment."""

    target: str  # respond or resolve
    state: str  # running, warning, breached, met or paused
    used: float  # share of the time used, 1.0 = all of it
    due_at: datetime | None  # None while paused: it moves until the employee answers


def clocks(
    priority: str,
    created_at: datetime,
    first_response_at: datetime | None,
    resolved_at: datetime | None,
    pauses: list[tuple[datetime, datetime | None]],
    now: datetime,
    zone: ZoneInfo,
) -> list[Clock]:
    """Where a ticket stands against both targets. Time spent waiting for the employee doesn't count,
    except for P1, whose clock never stops."""
    t = TARGETS[priority]
    counted = [] if t.around_the_clock else pauses
    out = []
    for name, allowed, finished in (
        ("respond", t.respond, first_response_at),
        ("resolve", t.resolve, resolved_at),
    ):
        end = finished or now
        waited = sum(
            (elapsed(priority, s, min(e or end, end), zone) for s, e in counted if s < end), timedelta()
        )
        spent = elapsed(priority, created_at, end, zone) - waited
        used = spent / allowed
        paused = finished is None and any(e is None for _, e in counted)
        due_at = None
        if finished is None and not paused:
            left = allowed - spent
            due_at = due(priority, now, left, zone) if left > timedelta() else now
        if finished:
            state = "met" if used <= 1 else "breached"
        elif used > 1:
            state = "breached"
        else:
            state = "paused" if paused else "warning" if used >= WARN_AT else "running"
        out.append(Clock(name, state, round(used, 4), due_at))
    return out
