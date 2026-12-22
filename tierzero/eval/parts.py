"""Long runs go in parts: first 30 tickets, which are enough for a first look, then 15 at a time.

A free key has a daily limit, and a laptop gets closed. So every finished part is saved, and the same command goes
on where the last one stopped. Until all parts are there, the finished ones count as a sample.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import NamedTuple

from pydantic import BaseModel

from tierzero.agent import prompts
from tierzero.agent.state import Evidence
from tierzero.eval.agent_metrics import AgentRun, join, split
from tierzero.eval.dataset import EvalCase
from tierzero.eval.run_agent import Arm, EvaluationError, Finished

FIRST, NEXT = 30, 15


class Part(BaseModel):
    fingerprint: str
    run: AgentRun
    evidence: dict[str, list[Evidence]]


class Progress(NamedTuple):
    done: Finished | None  # everything finished so far, joined
    complete: bool
    problem: str = ""


def fingerprint(arm: Arm, cases: Sequence[EvalCase]) -> str:
    """Changes with anything that could change the result, so that old parts are never mixed with new ones."""
    s = arm.settings
    texts = [p.read_text(encoding="utf-8") for p in sorted(Path(prompts.__file__).parent.rglob("*.md"))]
    texts += [p.read_text(encoding="utf-8") for p in sorted((s.data_dir / "kb").rglob("*.md"))]
    parts = [
        s.model.model_dump(),
        s.retrieval.model_dump(),
        s.chunking.model_dump(),
        s.limits.model_dump(),
        arm.verify,
        arm.judge.name if arm.judge else None,
        [c.model_dump(mode="json") for c in cases],
        texts,
    ]
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def run_in_parts(
    arm: Arm,
    cases: Sequence[EvalCase],
    folder: Path,
    run: Callable[[Sequence[EvalCase]], Finished],
    *,
    first_only: bool = False,
) -> Progress:
    """`run` sends some tickets through the agent. A part that is already saved isn't run again."""
    first, *others = split(cases, FIRST)
    wanted = [first, *split([c for part in others for c in part], NEXT)]
    finished: list[Part] = []
    problem = ""
    for number, part in enumerate(wanted[:1] if first_only else wanted, start=1):
        path, mark = _path(folder, arm, number), fingerprint(arm, part)
        saved = Part.model_validate_json(path.read_text(encoding="utf-8")) if path.exists() else None
        if saved is None or saved.fingerprint != mark:
            try:
                new = run(part)
            except EvaluationError as e:
                problem = str(e)
                break
            saved = Part(fingerprint=mark, run=new.run, evidence=new.evidence)
            folder.mkdir(parents=True, exist_ok=True)
            path.write_text(saved.model_dump_json(), encoding="utf-8")
        finished.append(saved)
    if not finished:
        return Progress(None, False, problem)
    evidence = {case: items for p in finished for case, items in p.evidence.items()}
    return Progress(
        Finished(join([p.run for p in finished]), evidence), len(finished) == len(wanted), problem
    )


def forget(arm: Arm, folder: Path) -> None:
    """After a complete run, so that the next one starts from the beginning."""
    for path in folder.glob(f"{arm.key}.*.json"):
        path.unlink()


def _path(folder: Path, arm: Arm, number: int) -> Path:
    return folder / f"{arm.key}.{number}.json"
