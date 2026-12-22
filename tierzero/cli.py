"""The `tierzero` command."""

from __future__ import annotations

import typer
from rich.console import Console
from rich.table import Table

from tierzero.config import get_settings
from tierzero.runtime import Runtime

app = typer.Typer(no_args_is_help=True, add_completion=False, help="Tier Zero: first-line IT support agent.")
console = Console()


@app.command()
def index() -> None:
    """Index the knowledge base and the past tickets. Run it again any time: only changes are embedded."""
    rt = Runtime.open(get_settings())
    r = rt.index()
    rt.close()
    console.print(
        f"{r.articles} articles ({r.articles_changed} changed, {r.articles_removed} removed), "
        f"{r.chunks} chunks ({r.chunks_embedded} embedded), "
        f"{r.tickets} past tickets ({r.tickets_embedded} embedded)"
    )


@app.command()
def tune() -> None:
    """Sweep the relevance threshold on past tickets. The evaluation tickets are never used here."""
    from tierzero.eval.retrieval_eval import dev_queries, tune_threshold

    settings = get_settings()
    rt = Runtime.open(settings)
    rt.index()
    good, bad = dev_queries(settings.data_dir / "tickets" / "history.jsonl")
    out = Table("threshold", "answerable let through", "unanswerable stopped", "balanced accuracy")
    for p in tune_threshold(rt.retriever, good, bad)[:8]:
        out.add_row(f"{p.threshold:.2f}", f"{p.answered:.1%}", f"{p.held_back:.1%}", f"{p.balanced:.1%}")
    rt.close()
    console.print(out)


@app.command("eval")
def evaluate(
    retrieval: bool = typer.Option(False, "--retrieval", help="Only the retrieval comparison."),
) -> None:
    """Run the evaluation and rewrite docs/RESULTS.md."""
    from tierzero.eval.report import write_report
    from tierzero.eval.run_retrieval import run_retrieval

    settings = get_settings()
    rt = Runtime.open(settings)
    rt.index()
    run = run_retrieval(rt)
    rt.close()
    for arm in run.arms:
        console.print(f"{arm.name}: recall@5 {arm.test.recall_at_5:.1%}, MRR {arm.test.mrr:.3f}")
    console.print(f"Wrote {write_report(settings.docs_dir)}")


if __name__ == "__main__":
    app()
