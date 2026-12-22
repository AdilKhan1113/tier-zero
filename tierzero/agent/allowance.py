"""How much of a shared key is left, read from the runs in the database.

Nothing extra is stored, so the worker and the web page always agree, and a restart doesn't forget anything.
"""

from __future__ import annotations

from pydantic import BaseModel

from tierzero.config import SharedKeySettings
from tierzero.db import Conn, one


class Allowance(BaseModel):
    per_day: int
    used: int  # tickets the model has worked on in the last 24 hours, finished or not
    paused: bool  # it couldn't be reached a moment ago, so new tickets don't wait for it

    @property
    def left(self) -> int:
        return max(self.per_day - self.used, 0)

    @property
    def open(self) -> bool:
        return self.left > 0 and not self.paused


def allowance(conn: Conn, settings: SharedKeySettings, model: str) -> Allowance:
    row = one(
        conn,
        "SELECT count(*) AS used, coalesce(bool_or(result ? 'unavailable' "
        "AND finished_at > now() - make_interval(mins => %s)), false) AS paused "
        "FROM agent_runs WHERE model = %s AND started_at > now() - interval '24 hours'",
        (settings.pause_minutes, model),
    )
    return Allowance(per_day=settings.tickets_per_day, **row)
