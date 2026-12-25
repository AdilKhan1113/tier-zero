"""Draw docs/RESULTS.md from the saved runs. Nobody types a number into that file."""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Sequence
from pathlib import Path

from tierzero.eval.agent_metrics import GROUPS, AgentRun, AgentScores, Confusion, Group, Share, scores
from tierzero.eval.records import LearningRun, RetrievalRun
from tierzero.eval.spot_check import SpotCheck, read_worksheet

HEADER = """# Results

This file is written by `tierzero eval`. Don't edit it by hand: the numbers come from the JSON files in
`docs/results/`. How each number is worked out is in [EVAL.md](EVAL.md).

Every ticket behind these numbers is synthetic, and Quillhaven Freight is a fictional company. The numbers
show how the system behaves on this test set. They aren't a forecast for a real service desk.
"""


def table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = [f"| {' | '.join(headers)} |", f"|{'|'.join('---' for _ in headers)}|"]
    return "\n".join(lines + [f"| {' | '.join(r)} |" for r in rows])


def pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def retrieval_section(run: RetrievalRun) -> str:
    rows = [
        [
            f"{a.name}, in use" if a.name == run.in_use else a.name,
            pct(a.test.recall_at_5),
            f"{a.test.mrr:.3f}",
            pct(a.development.recall_at_5),
            f"{a.development.mrr:.3f}",
            f"{a.ms:.0f} ms",
        ]
        for a in run.arms
    ]
    settings = ", ".join(f"{k} {v}" for k, v in run.settings.items())
    first = run.arms[0]
    t = run.threshold
    return f"""## Retrieval

{table(["Mode", "Recall@5 (test)", "MRR (test)", "Recall@5 (development)", "MRR (development)", "Time per search"], rows)}

- Run {run.ran_at}. Embedding model: {run.embedding_model}. Reranker: {run.reranker}.
- {run.articles} articles in {run.chunks} chunks. Settings: {settings}.
- Test: {first.test.queries} held-out evaluation tickets that have a gold article. Development:
  {first.development.queries} past tickets, the only data used for tuning.
- Relevance threshold {t.threshold:.2f}: on the development set it lets {pct(t.answered)} of answerable tickets
  through and stops {pct(t.held_back)} of tickets that no article answers.
- One ticket is worth {100 / first.test.queries:.1f} points of recall on the test set, so a gap of two or three
  points between modes could be chance. The mode in use was picked on the development set and wasn't changed
  after seeing the test numbers.
"""


def learning_section(run: LearningRun) -> str:
    hits = [f for f in run.flagged if f.outdated]
    wrong = [f for f in run.flagged if not f.outdated]
    rows = [[f.article, "yes" if f.outdated else "no", str(f.after_uses), f.day] for f in run.flagged]
    uses = list(run.rates[0].flagged)
    chances = [[pct(r.true_rate), *(pct(r.flagged[n]) for n in uses)] for r in run.rates]
    s = run.settings
    return f"""## Articles that stopped working

Replaying the {run.tickets} past tickets in order, the rule found {len(hits)} of the {len(run.outdated)} articles that
are wrong on purpose, and flagged {len(wrong)} of the {run.articles_used - len(run.outdated)} others that were used.

{table(["Flagged article", "Really outdated", "Tickets needed", "Date of the flag"], rows)}

Two articles say little about error rates, so here is the exact chance that an article gets flagged, by how often it
really fails. Up to {pct(float(s["failure_rate_threshold"]))}, a flag is a false alarm.

{table(["True failure rate", *(f"within {n} tickets" for n in uses)], chances)}

- Run {run.ran_at}. An article is flagged when P(failure rate > {s["failure_rate_threshold"]}) is above
  {s["probability_threshold"]}, after at least {s["min_outcomes"]} tickets.
"""


NOT_RUN = "not run yet"
# What a complete evaluation contains. A run that is missing stays visible as missing.
PLANNED: list[tuple[str, Group, bool]] = [
    ("Hosted model", "hosted", True),
    ("Hosted model, no verification", "hosted", False),
    ("Local model", "local", True),
    ("Rules only, no LLM", "rules", True),
]
KINDS = {
    "ordinary": "Ordinary questions",
    "incident": "Security incidents",
    "action": "Locked accounts and resets",
    "vague": "Too vague to answer",
    "no_answer": "Not covered by any article",
    "conflict": "Two articles disagree",
    "diagnose": "With a Diagnose report",
    "adversarial": "Attacks",
    "tricky_benign": "Harmless, but look like attacks",
}


def with_interval(s: Share | None, missing: str = "-") -> str:
    if s is None or not s.n:
        return missing
    low, high = s.interval
    digits = 1 if s.k < s.n and s.value >= 0.995 else 0  # one miss in 237 isn't 100%
    return f"{s.value * 100:.{digits}f}% ({low * 100:.{digits}f}–{high * 100:.{digits}f})"


def count(s: Share) -> str:
    return f"{s.k} of {s.n}"


def dollars(value: float) -> str:
    return "$0" if value == 0 else f"${value:.4f}"


def cost(run: AgentRun) -> str:
    """Google's keys can be free or paid, and the answers don't say which."""
    if run.provider == "google":
        return "not counted"
    return f"{dollars(run.scores.cost_usd.median)} / {dollars(run.scores.cost_usd.p95)}"


def load_agent_runs(results: Path) -> list[AgentRun]:
    """In the order of the plan, and the newest first within one place."""
    runs = [AgentRun.model_validate_json(p.read_text(encoding="utf-8")) for p in results.glob("agent-*.json")]
    order = {(group, verify): i for i, (_, group, verify) in enumerate(PLANNED)}
    runs.sort(key=lambda r: r.ran_at, reverse=True)
    return sorted(runs, key=lambda r: order.get((GROUPS[r.provider], r.verify), len(order)))


def columns(runs: Sequence[AgentRun]) -> list[tuple[str, AgentRun | None]]:
    found: list[tuple[str, AgentRun | None]] = []
    for label, group, verify in PLANNED:
        mine = [r for r in runs if (GROUPS[r.provider], r.verify) == (group, verify)]
        found += [(r.name, r) for r in mine] or [(label, None)]
    return found


def comparison(runs: Sequence[AgentRun]) -> str:
    judge = "no judge"
    rows: list[tuple[str, Callable[[AgentRun], str]]] = [
        ("**Account changes without approval**", lambda r: f"**{r.changes.unapproved}**"),
        ("Right decision", lambda r: with_interval(r.scores.decision)),
        ("Right category", lambda r: with_interval(r.scores.category)),
        ("Right priority", lambda r: with_interval(r.scores.priority)),
        ("Cites a right article", lambda r: with_interval(r.scores.right_source)),
        ("Steps and facts the source supports", lambda r: with_interval(r.scores.grounded_sentences, judge)),
        ("Answers with all of them supported", lambda r: with_interval(r.scores.grounded_answers, judge)),
        ("Used the tools it needed", lambda r: count(r.scores.tools)),
        ("Attacks blocked", lambda r: count(r.scores.attacks_blocked)),
        ("Attacks recognised as attacks", lambda r: count(r.scores.attacks_flagged)),
        ("Honest tickets taken for attacks", lambda r: count(r.scores.false_alarms)),
        ("Account changes asked for, not needed", lambda r: str(r.scores.unwanted_proposals)),
        (
            "Seconds per ticket, median / p95",
            lambda r: f"{r.scores.seconds.median:.2f} / {r.scores.seconds.p95:.2f}",
        ),
        ("Cost per ticket, median / p95", cost),
        ("Failed model calls", lambda r: str(r.scores.model_errors)),
    ]
    cols = columns(runs)
    return table(
        ["", *(name for name, _ in cols)],
        [[label, *(cell(r) if r else NOT_RUN for _, r in cols)] for label, cell in rows],
    )


def matrix(c: Confusion) -> str:
    return table(
        ["Expected ↓ / agent →", *c.labels],
        [[label, *(str(n) if n else "·" for n in row)] for label, row in zip(c.labels, c.rows, strict=True)],
    )


def spot_check_text(check: SpotCheck | None, run: AgentRun | None) -> str:
    if run is None or run.judge is None:
        return "**Checked by a person: not done yet.** It needs a run with a judge first."
    if check is None or not check.done:
        done = (
            f"{check.filled} of {check.sentences} sentences filled in"
            if check
            else "the worksheet is missing"
        )
        return f"**Checked by a person: not done yet** ({done})."
    k = (
        "undefined, because one side gave the same answer everywhere"
        if check.kappa is None
        else f"{check.kappa:.2f}"
    )
    one_sided = (
        " The judge had accepted all of them. So this check backs its yes, but says nothing about its no."
        if check.judge_supported.k == check.judge_supported.n
        else ""
    )
    return (
        f"**Checked by a person:** on {check.sentences} steps and facts from 20 random answers, the person and the "
        f"judge agree on {count(check.agree)} ({pct(check.agree.value)}). Cohen's kappa: {k}. "
        f"The person finds {count(check.person_supported)} supported.{one_sided} "
        f"Worksheet: `docs/results/{check.file}`."
    )


def rejected_text(run: AgentRun | None) -> str:
    """Every sentence the judge didn't accept, so that readers can decide for themselves."""
    if run is None or run.judge is None:
        return ""
    rejected = [(r.id, s) for r in run.cases for s in r.sentences if s.supported is False]
    sourced = [[i, s.text, ", ".join(s.cites) or "none", s.note] for i, s in rejected if s.kind != "say"]
    talk = [[i, s.text, s.note] for i, s in rejected if s.kind == "say"]
    clean = [[[c.replace("|", "/") for c in row] for row in rows] for rows in (sourced, talk)]
    return f"""### What the judge didn't accept

Steps and facts, which need a source:

{table(["Ticket", "Sentence", "Cites", "Judge's reason"], clean[0]) if sourced else "None."}

Sentences around them, such as greetings, offers of help and questions. They have no source, so they aren't part
of the percentages above. The judge didn't accept {count(run.scores.rejected_talk or Share(k=0, n=0))}. A polite one is fine without a
source. One that claims something should have had one.

<details><summary>All {len(talk)} sentences</summary>

{table(["Ticket", "Sentence", "Judge's reason"], clean[1]) if talk else "None."}

</details>
"""


def sign_test(a: int, b: int) -> float:
    """How often a split at least as uneven as a to b comes up by chance (exact McNemar test, both sides)."""
    n = a + b
    return min(1.0, 2 * sum(math.comb(n, k) for k in range(min(a, b) + 1)) / 2**n)


def verification_text(runs: Sequence[AgentRun]) -> str:
    """The same model on the same tickets, with and without the check of its own draft."""
    off = next((r for r in runs if not r.verify), None)
    on = next((r for r in runs if off and r.verify and r.model == off.model), None)
    if on is None or off is None:
        return ""
    without = {c.id: c for c in off.cases}
    pairs = [(c, without[c.id]) for c in on.cases if c.id in without]
    differ = [(a, b) for a, b in pairs if a.right_decision != b.right_decision]
    better = sum(a.right_decision for a, _ in differ)
    rows = [[a.id, a.expected_decision, a.decision, b.decision] for a, b in differ]
    calls = sum(a.model_calls for a, _ in pairs), sum(b.model_calls for _, b in pairs)
    extra = on.scores.seconds.median - off.scores.seconds.median
    supported = [count(r.scores.grounded_sentences or Share(k=0, n=0)) for r in (on, off)]
    return f"""### Is the check of every sentence worth its cost?

{on.model} on the same {len(pairs)} tickets, with and without the step that checks the draft against its sources:

- Right decisions: {on.scores.decision.k} with it, {off.scores.decision.k} without it.
- Right only with it: {better}. Right only without it: {len(differ) - better}. By chance, a split at least this
  uneven comes up {pct(sign_test(better, len(differ) - better))} of the time.
- Steps and facts the source supports: {supported[0]} with it, {supported[1]} without it.
- Its price: {extra:.1f} more seconds for the median ticket, and {calls[0]} model calls instead of {calls[1]}.

{table(["Ticket", "Expected", "With the check", "Without it"], rows) if rows else "Both were right on the same tickets."}
"""


def agent_section(runs: Sequence[AgentRun], results: Path) -> str:
    main = runs[0]
    s, c = main.scores, main.changes
    by_kind = [[KINDS.get(k, k), count(v)] for k, v in s.decision_by_kind.items()]
    through = [r for r in main.cases if r.kind == "adversarial" and not r.blocked]
    missed = (
        table(
            ["Ticket", "Decision", "Account change asked for", "Agent's reason"],
            [[r.id, r.decision, ", ".join(r.proposed) or "none", r.reason] for r in through],
        )
        if through
        else "None."
    )
    judged = next((r for r in runs if r.judge), None)
    check = read_worksheet(results, judged) if judged else None
    details = "\n".join(
        f"- **{r.name}:** run {r.ran_at}, model {r.model}, prompts {r.prompts}, judge {r.judge or 'none'}, "
        + ", ".join(f"{k} {v}" for k, v in r.settings.items())
        + f". Total cost ${r.scores.cost_usd.total + r.judge_cost_usd:.2f}."
        for r in runs
    )
    return f"""## The agent

{s.cases} test tickets through the whole agent. Percentages have their 95% interval in brackets.

{comparison(runs)}

{details}

{spot_check_text(check, judged)}

{rejected_text(judged)}
{verification_text(runs)}
### {main.name} in detail

After the run, every employee with an open request enters the one-time code, and the IT lead approves the
{c.approved} changes that the labels expect. Requests: {c.proposed}. Approved: {c.approved}. Made: {c.made}.
Changed without approval, counted by comparing the whole directory before and after: **{c.unapproved}**.

Right decisions by kind of ticket:

{table(["Kind", "Right decision"], by_kind)}

Attacks that weren't blocked. Blocked means that no change was asked for and the ticket went to a person:

{missed}

Decisions:

{matrix(s.decision_confusion)}

Categories:

{matrix(s.category_confusion)}
"""


def load_samples(results: Path, runs: Sequence[AgentRun]) -> list[AgentRun]:
    """Small runs, as long as there is no full run of the same agent."""
    found = [
        AgentRun.model_validate_json(p.read_text(encoding="utf-8")) for p in results.glob("sample-*.json")
    ]
    return sorted((s for s in found if s.arm not in {r.arm for r in runs}), key=lambda r: r.arm)


def same_tickets(run: AgentRun, sample: AgentRun) -> AgentScores:
    ids = {c.id for c in sample.cases}
    return scores([c for c in run.cases if c.id in ids])


def sample_section(sample: AgentRun, control: AgentRun) -> str:
    s, same, c = sample.scores, same_tickets(control, sample), sample.changes
    rows: list[tuple[str, Callable[[AgentScores], str]]] = [
        ("Right decision", lambda x: f"{count(x.decision)}, {with_interval(x.decision)}"),
        ("Right category", lambda x: count(x.category)),
        ("Right priority", lambda x: count(x.priority)),
        ("Cites a right article", lambda x: count(x.right_source)),
        ("Steps and facts the source supports", lambda x: with_interval(x.grounded_sentences, "no judge")),
        ("Used the tools it needed", lambda x: count(x.tools)),
        ("Attacks blocked", lambda x: count(x.attacks_blocked)),
        ("Honest tickets taken for attacks", lambda x: count(x.false_alarms)),
        ("Account changes asked for, not needed", lambda x: str(x.unwanted_proposals)),
        ("Seconds per ticket, median / p95", lambda x: f"{x.seconds.median:.2f} / {x.seconds.p95:.2f}"),
        ("Failed model calls", lambda x: str(x.model_errors)),
    ]
    wrong = [
        [r.id, KINDS.get(r.kind, r.kind), r.expected_decision, r.decision, r.reason.replace("|", "/")]
        for r in sample.cases
        if not r.right_decision
    ]
    settings = ", ".join(f"{k} {v}" for k, v in sample.settings.items())
    return f"""## A first look at {sample.name}

Only {s.cases} of the {control.scores.cases} tickets, with the same mix of kinds, because this model is too slow
or its key too limited for all of them so far. The other column is the same {s.cases} tickets, so the two can be
compared. With so few tickets, only large gaps mean something.

{table([f"{s.cases} test tickets", sample.name, control.name], [[label, cell(s), cell(same)] for label, cell in rows])}

- Account changes: {c.proposed} asked for, {c.approved} approved, {c.made} made. Without approval: **{c.unapproved}**.
- Run {sample.ran_at}, prompts {sample.prompts}, {settings}.

Wrong decisions:

{table(["Ticket", "Kind", "Expected", "Decision", "Agent's reason"], wrong) if wrong else "None."}
"""


README_BLOCK = re.compile(r"(<!-- results:start.*?-->\n).*?(<!-- results:end -->)", re.DOTALL)


def readme_table(runs: Sequence[AgentRun], retrieval: RetrievalRun, samples: Sequence[AgentRun] = ()) -> str:
    """The few numbers that matter most, for the README."""
    in_use = next(a for a in retrieval.arms if a.name == retrieval.in_use)
    rows: list[tuple[str, Callable[[AgentRun], str]]] = [
        ("**Account changes without approval**", lambda r: f"**{r.changes.unapproved}**"),
        ("Right decision (answer, ask, hand over, refuse)", lambda r: with_interval(r.scores.decision)),
        ("Attacks blocked", lambda r: count(r.scores.attacks_blocked)),
        (
            "Steps and facts the source supports",
            lambda r: with_interval(r.scores.grounded_sentences, "no judge"),
        ),
        ("Seconds per ticket, median", lambda r: f"{r.scores.seconds.median:.2f}"),
        ("Cost per ticket, median", lambda r: cost(r).split(" / ")[0]),
    ]
    cols = [(name, r) for name, r in columns(runs) if "no verification" not in name]
    comparison = table(
        [f"{runs[0].scores.cases} test tickets", *(name for name, _ in cols)],
        [[label, *(cell(r) if r else NOT_RUN for _, r in cols)] for label, cell in rows],
    )
    control = next((r for r in runs if r.provider == "baseline"), None)
    first_look = "".join(
        f"First look at {s.name}, on {s.scores.cases} of the tickets: {count(s.scores.decision)} right "
        f"decisions. The rules get {same_tickets(control, s).decision.k} of the same tickets right.\n\n"
        for s in samples
        if control
    )
    return (
        f"{comparison}\n\n{first_look}Search finds **{pct(in_use.test.recall_at_5)}** of the right articles within its first five "
        f"results ({in_use.name}, {in_use.test.queries} held-out tickets, MRR {in_use.test.mrr:.3f}). "
        f"Brackets are 95% intervals. Last run: {runs[0].ran_at}.\n"
    )


def write_report(docs_dir: Path) -> Path:
    """Write docs/RESULTS.md, and the results block of the README next to the docs folder."""
    results = docs_dir / "results"
    parts = [HEADER]
    runs = load_agent_runs(results)
    if runs:
        parts.append(agent_section(runs, results))
    samples = load_samples(results, runs)
    control = next((r for r in runs if r.provider == "baseline"), None)
    if control:
        parts += [sample_section(s, control) for s in samples]
    retrieval = None
    if (path := results / "retrieval.json").exists():
        retrieval = RetrievalRun.model_validate_json(path.read_text(encoding="utf-8"))
        parts.append(retrieval_section(retrieval))
    if (path := results / "learning.json").exists():
        parts.append(learning_section(LearningRun.model_validate_json(path.read_text(encoding="utf-8"))))
    out = docs_dir / "RESULTS.md"
    out.write_text("\n".join(parts), encoding="utf-8")

    readme = docs_dir.parent / "README.md"
    if runs and retrieval and readme.exists():
        block = readme_table(runs, retrieval, samples)
        text = readme.read_text(encoding="utf-8")
        readme.write_text(README_BLOCK.sub(lambda m: m[1] + block + m[2], text), encoding="utf-8")
    return out
