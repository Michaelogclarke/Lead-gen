"""Command line: `leadgen serve`, `leadgen run ...`."""

from __future__ import annotations

import logging

import typer

app = typer.Typer(help="Lead generation for small businesses in Ireland and Northern Ireland.",
                  no_args_is_help=True)
run_app = typer.Typer(help="Run a source or processing step now.", no_args_is_help=True)
app.add_typer(run_app, name="run")
db_app = typer.Typer(help="Database tools.", no_args_is_help=True)
app.add_typer(db_app, name="db")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def serve_address(host: str | None, port: int | None) -> tuple[str, int]:
    """On your PC: 127.0.0.1:8000. On a host like Render, which sets $PORT: 0.0.0.0:$PORT."""
    import os
    env_port = os.environ.get("PORT")
    host = host or os.environ.get("HOST") or ("0.0.0.0" if env_port else "127.0.0.1")
    return host, port or int(env_port or 8000)


@app.command()
def serve(host: str = typer.Option(None, help="default 127.0.0.1, or 0.0.0.0 when $PORT is set"),
          port: int = typer.Option(None, help="default $PORT, else 8000")):
    """Start the dashboard (and the nightly scheduler, if enabled in config.yaml)."""
    import uvicorn
    host, port = serve_address(host, port)
    uvicorn.run("leadgen.web.app:app", host=host, port=port, proxy_headers=True,
                forwarded_allow_ips="*")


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


@db_app.command()
def status():
    """Show which database is in use and how many rows each table has."""
    from leadgen.db import engine
    from leadgen.migrate import counts
    eng = engine()
    typer.echo(f"{eng.dialect.name}: {eng.url.render_as_string(hide_password=True)}")
    typer.echo(counts(eng))


@db_app.command("copy-to-postgres")
def copy_to_postgres(
    replace: bool = typer.Option(False, help="Wipe the target first if it already has data"),
    source: str = typer.Option("", help="SQLite file to copy; default data/leads.db"),
):
    """Copy the local SQLite database into the DATABASE_URL database (e.g. Neon)."""
    from pathlib import Path

    from leadgen.config import DATA_DIR, env
    from leadgen.migrate import copy
    url = env("DATABASE_URL")
    if not url or url.startswith("sqlite"):
        raise typer.BadParameter("Set DATABASE_URL in .env to your Neon connection string first")
    result = copy(Path(source) if source else DATA_DIR / "leads.db", url, replace)
    typer.echo(f"Copied: {result}")
    typer.echo("The app now uses this database. data/leads.db is untouched; keep it as a backup.")


if __name__ == "__main__":
    app()
