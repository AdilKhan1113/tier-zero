"""The `tierzero` command."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

import typer
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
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
def ask(
    ticket: str = typer.Argument(help="The ticket text. The first line is the subject if there are several."),
    as_employee: str = typer.Option("QF0013", "--as", help="Employee id of the person asking."),
    attach: Path | None = typer.Option(None, exists=True, dir_okay=False, help="A file to attach."),
) -> None:
    """Send one ticket through the agent and print the answer with its trace."""
    from tierzero.agent.service import AgentService
    from tierzero.mockdir.directory import Directory
    from tierzero.tickets.store import NewAttachment

    rt = Runtime.open(get_settings())
    rt.index()
    person = Directory(rt.pool).get(as_employee)
    if person is None:
        raise typer.BadParameter(f"nobody has the id {as_employee}")
    service = AgentService(rt)
    subject, _, body = ticket.partition("\n")
    files = [NewAttachment(name=attach.name, content=attach.read_text(encoding="utf-8"))] if attach else []
    with rt.pool.connection() as conn:
        ticket_id = service.store.create(
            conn,
            requester=person,
            contact_email=person.email,
            channel="cli",
            subject=subject,
            body=body or subject,
            attachments=files,
        )
    result = service.run(ticket_id)
    trace = Table("step", "ms", "tokens", "what happened", title=f"TZ-{ticket_id} · {service.model.name}")
    for t in result.trace:
        tokens = t["usage"].get("input_tokens", 0) + t["usage"].get("output_tokens", 0)
        trace.add_row(t["node"], str(t["ms"]), str(tokens or ""), t["summary"])
    console.print(trace)
    if result.waiting_for:
        console.print(
            f"[bold]Waiting for {result.waiting_for}[/bold]. Nothing has been changed. The reply so far:"
        )
    else:
        console.print(f"[bold]{result.decision.capitalize()}[/bold] → {result.queue}: {result.reason}")
    console.print(Panel(escape(result.reply)))
    for source in result.sources:
        console.print(f"  {source['ref']}: {source['title']}", markup=False)
    rt.close()


@app.command()
def worker(jobs: int = typer.Option(2, min=1, help="How many tickets to work on at the same time.")) -> None:
    """Run the background work: mailbox, agent, SLA timers, follow-ups and the daily summary."""
    import logging
    import signal
    import threading

    from tierzero.automation.worker import Worker

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    stop = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: stop.set())
    rt = Runtime.open(get_settings())
    rt.index()
    Worker(rt).run_forever(stop, jobs)
    rt.close()


def add_demo_tickets() -> None:
    from tierzero.demo import seed_demo

    rt = Runtime.open(get_settings())
    rt.index()
    n = seed_demo(rt)
    rt.close()
    console.print(f"{n} demo tickets added" if n else "There are tickets already, nothing added")


@app.command()
def seed() -> None:
    """Index everything and add demo tickets, unless there are tickets already. Free: no LLM is used."""
    add_demo_tickets()


@app.command("demo-email")
def demo_email(
    name: Annotated[Literal["vpn", "ceo"], typer.Argument(help="Which email of the demo story")],
) -> None:
    """Send an email of the demo story to the help desk, through the local test mail server."""
    from tierzero.demo import send_demo_email

    rt = Runtime.open(get_settings())
    sender = send_demo_email(rt, name)
    rt.close()
    console.print(f"Sent as {sender}. The ticket appears in the console within a few seconds.")


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", help="Only this machine by default: the demo has no passwords."),
    port: int = typer.Option(8000),
    demo: bool = typer.Option(False, "--demo", help="Add the demo tickets first, if there are no tickets."),
) -> None:
    """Run the web application."""
    import uvicorn

    if demo:
        add_demo_tickets()
    uvicorn.run("tierzero.api.app:create_app", factory=True, host=host, port=port, access_log=False)


@app.command()
def online(
    host: str = typer.Option("127.0.0.1"),
    port: int = typer.Option(8000),
    prepare: bool = typer.Option(False, "--prepare", help="Only build the search index, for a faster start."),
) -> None:
    """One demo for many visitors: web pages and worker together, rules only, with a way to start over."""
    import logging

    import uvicorn

    from tierzero.api.app import create_app
    from tierzero.online import Online

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    demo = Online(get_settings())
    if prepare:
        demo.prepare()
    else:
        uvicorn.run(create_app(online=demo), host=host, port=port, access_log=False)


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
    full: bool = typer.Option(False, "--full", help="Also run every language model that is available."),
    smoke: bool = typer.Option(False, "--smoke", help="15 tickets with the configured model. Saves nothing."),
    only: Annotated[
        Literal["rules", "hosted", "local"] | None,
        typer.Option(help="Run one kind of agent on the 120 tickets. The other results stay as they are."),
    ] = None,
    sample: bool = typer.Option(
        False, "--sample", help="With --only: stop after the first 30 tickets, which have the same mix."
    ),
    report: bool = typer.Option(
        False, "--report", help="Only redraw RESULTS.md, for example after the spot-check."
    ),
) -> None:
    """Measure retrieval, the learning rule and the agent, and rewrite docs/RESULTS.md.

    Without options it runs what is free. --full with a paid API key costs money.
    A run that was interrupted, for example by the daily limit of a free key, goes on with the same command.
    """
    from tierzero.eval import suite

    settings = get_settings()
    if sample and not only:
        raise typer.BadParameter("--sample needs --only, because search and learning always use all the data")
    if smoke:
        problems = suite.smoke(settings, console)
        for problem in problems:
            console.print(f"[red]{problem}[/red]")
        raise typer.Exit(1 if problems else 0)
    if not report:
        suite.run_all(settings, console, full=full, only=only, sample=sample)
    console.print(f"Wrote {suite.write_report(settings.docs_dir)}")


if __name__ == "__main__":
    app()
