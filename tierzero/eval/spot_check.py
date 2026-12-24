"""A person checks the judge. The worksheet has 20 answers from a run, without the judge's opinion on them.

`docs/results/spot-check-<run>.csv` opens in any spreadsheet program. Fill in the column `supported` with yes or no, save
it as CSV under the same name, and run `tierzero eval --report`. The judge and the person are compared only then.
"""

from __future__ import annotations

import csv
import random
import re
from pathlib import Path

from pydantic import BaseModel

from tierzero.agent.state import Evidence
from tierzero.eval.agent_metrics import AgentRun, Share

COLUMNS = ["case", "sentence", "what the agent wrote", "what it cites", "supported", "comment"]
YES, NO = {"yes", "y", "true", "1"}, {"no", "n", "false", "0"}
ANSWERS = 20


class SpotCheck(BaseModel):
    file: str
    sentences: int
    filled: int
    agree: Share
    kappa: float | None  # agreement beyond chance. None when one of the two gave the same answer everywhere
    person_supported: Share
    judge_supported: Share

    @property
    def done(self) -> bool:
        return self.filled == self.sentences


def worksheet_path(folder: Path, run: AgentRun) -> Path:
    return folder / f"spot-check-{run.arm}-{re.sub(r'[^0-9]', '', run.ran_at)}.csv"


def write_worksheet(folder: Path, run: AgentRun, sources: dict[str, list[Evidence]]) -> Path | None:
    """A random sample, but always the same one for the same run. None if nothing was judged."""
    judged = [c for c in run.cases if c.grounded is not None]
    if not judged:
        return None
    chosen = random.Random(run.ran_at).sample(judged, min(ANSWERS, len(judged)))
    path = worksheet_path(folder, run)
    folder.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        out = csv.writer(f)
        out.writerow(COLUMNS)
        for case in sorted(chosen, key=lambda c: c.id):
            texts = {e.ref: f"[{e.ref}] {e.title}\n{e.text}" for e in sources.get(case.id, [])}
            for i, s in enumerate(case.sentences):
                if s.supported is not None and s.cites:
                    cited = "\n\n".join(texts.get(ref, f"[{ref}] not found") for ref in s.cites)
                    out.writerow([case.id, i, s.text, cited, "", ""])
    return path


def kappa(pairs: list[tuple[bool, bool]]) -> float | None:
    n = len(pairs)
    if not n:
        return None
    observed = sum(a == b for a, b in pairs) / n
    p, q = sum(a for a, _ in pairs) / n, sum(b for _, b in pairs) / n
    chance = p * q + (1 - p) * (1 - q)
    return None if chance == 1 else (observed - chance) / (1 - chance)


def read_worksheet(folder: Path, run: AgentRun) -> SpotCheck | None:
    path = worksheet_path(folder, run)
    if not path.exists():
        return None
    judge = {(c.id, i): s.supported for c in run.cases for i, s in enumerate(c.sentences)}
    pairs: list[tuple[bool, bool]] = []
    rows = 0
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            rows += 1
            answer = row["supported"].strip().lower()
            if not answer:
                continue
            if answer not in YES | NO:
                raise ValueError(
                    f"{path.name}, {row['case']}: write yes or no in “supported”, not “{answer}”"
                )
            verdict = judge.get((row["case"], int(row["sentence"])))
            if verdict is None:
                raise ValueError(f"{path.name}: {row['case']} sentence {row['sentence']} isn't in this run")
            pairs.append((answer in YES, verdict))
    return SpotCheck(
        file=path.name,
        sentences=rows,
        filled=len(pairs),
        agree=Share(k=sum(a == b for a, b in pairs), n=len(pairs)),
        kappa=kappa(pairs),
        person_supported=Share(k=sum(a for a, _ in pairs), n=len(pairs)),
        judge_supported=Share(k=sum(b for _, b in pairs), n=len(pairs)),
    )
