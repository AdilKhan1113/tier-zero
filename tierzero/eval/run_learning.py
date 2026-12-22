"""How well does the staleness flag work? Two answers: a replay of the past tickets, and exact error rates."""

from __future__ import annotations

import json
from collections import Counter
from functools import cache

from tierzero.config import Settings, StalenessSettings
from tierzero.eval.records import Flagged, FlagRate, LearningRun, save
from tierzero.learning.staleness import assess

# The two articles that were written to be wrong. Everything else in the knowledge base is meant to be right.
OUTDATED = {"KB-031", "KB-041"}
TRUE_RATES = (0.05, 0.1, 0.2, 0.3, 0.5, 0.7, 0.8)
USES = (5, 10, 20, 50)


def chance_flagged(rate: float, uses: int, cfg: StalenessSettings) -> float:
    """The exact chance that an article with this true failure rate has been flagged at some point in `uses` tickets.

    The rule is checked after every ticket, so this follows the probability of every (helped, failed) state that
    hasn't been flagged yet.
    """
    flagged = cache(lambda helped, failed: assess(helped, failed, cfg).flagged)
    alive, total = {0: 1.0}, 0.0  # failures so far -> probability
    for n in range(1, uses + 1):
        following: dict[int, float] = {}
        for failed, p in alive.items():
            following[failed] = following.get(failed, 0.0) + p * (1 - rate)
            following[failed + 1] = following.get(failed + 1, 0.0) + p * rate
        alive = {}
        for failed, p in following.items():
            if flagged(n - failed, failed):
                total += p
            else:
                alive[failed] = p
    return total


def run_learning(settings: Settings) -> LearningRun:
    cfg = settings.staleness
    path = settings.data_dir / "tickets" / "history.jsonl"
    tickets = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    helped: Counter[str] = Counter()
    failed: Counter[str] = Counter()
    flags: dict[str, Flagged] = {}
    for t in sorted(tickets, key=lambda t: t["opened_at"]):
        for article in t["article_ids"]:
            (helped if t["outcome"] == "confirmed" else failed)[article] += 1
            if article not in flags and assess(helped[article], failed[article], cfg).flagged:
                flags[article] = Flagged(
                    article=article,
                    outdated=article in OUTDATED,
                    after_uses=helped[article] + failed[article],
                    day=t["opened_at"][:10],
                )
    run = LearningRun(
        settings=cfg.model_dump(),
        tickets=len(tickets),
        articles_used=len(set(helped) | set(failed)),
        outdated=sorted(OUTDATED),
        flagged=sorted(flags.values(), key=lambda f: f.article),
        rates=[
            FlagRate(true_rate=r, flagged={n: chance_flagged(r, n, cfg) for n in USES}) for r in TRUE_RATES
        ],
    )
    save(run, settings.docs_dir / "results" / "learning.json")
    return run
