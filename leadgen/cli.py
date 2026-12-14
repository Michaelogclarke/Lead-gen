"""Command line: `leadgen serve`, `leadgen run ...`."""

from __future__ import annotations

import logging

import typer

app = typer.Typer(help="Lead generation for small businesses in Ireland and Northern Ireland.",
                  no_args_is_help=True)
run_app = typer.Typer(help="Run a source or processing step now.", no_args_is_help=True)
app.add_typer(run_app, name="run")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8000):
    """Start the dashboard (and the nightly scheduler, if enabled in config.yaml)."""
    import uvicorn
    uvicorn.run("leadgen.web.app:app", host=host, port=port)


@run_app.command()
def places(trade: str = typer.Option(...), town: str = typer.Option(...),
           country: str = typer.Option("", help="IE or NI; guessed from config towns if blank"),
           limit: int = 20):
    """Search Google Places for one trade in one town."""
    from leadgen.config import settings
    from leadgen.sources import places as src
    if not country:
        country = next((c for c, ts in settings()["towns"].items()
                        if town.lower() in {t.lower() for t in ts}), "IE")
    typer.echo(src.run(trade, town, country.upper(), limit))


@run_app.command("places-batch")
def places_batch(n: int = typer.Option(0, help="number of trade x town searches; 0 = config")):
    """Run the next N searches from the trade x town plan."""
    from leadgen.discovery import run_places_batch
    typer.echo(run_places_batch(n or None))


@run_app.command()
def registers(days: int = 14):
    """New company registrations: Companies House (NI) and CRO (IE)."""
    from leadgen.discovery import run_registers
    typer.echo(run_registers(days))


@run_app.command("import")
def import_csv(path: str, source: str = "csv"):
    """Import leads from a CSV file."""
    from leadgen.sources import csv_import
    typer.echo(csv_import.run(path, source))


@run_app.command()
def process(limit: int = 50, no_ai: bool = typer.Option(False, help="enrich only, skip Claude")):
    """Enrich, score and draft leads that haven't been processed yet."""
    from leadgen.pipeline import process_pending
    typer.echo(f"processed {process_pending(limit, use_ai=not no_ai)} leads")


@run_app.command()
def all():
    """Everything the nightly job does."""
    from leadgen.discovery import nightly
    typer.echo(nightly())


if __name__ == "__main__":
    app()
