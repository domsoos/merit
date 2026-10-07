from __future__ import annotations

import json

import typer
from rich.console import Console
from rich.table import Table

from merit.adapters.registry import (
    ORDER,
    describe_backend,
)
from merit.orchestrator import (
    build_request,
    execute,
)
from merit.tools.mesh_bridge import (
    MeshBridge,
)


app = typer.Typer(
    help=(
        "MERIT — Multi-agent Evidence-grounded "
        "Research and Integrated Testing"
    )
)

console = Console()


@app.command()
def systems():

    table = Table(
        title="MERIT co-scientists"
    )

    table.add_column(
        "System"
    )

    table.add_column(
        "Backend"
    )

    table.add_column(
        "Repo present"
    )

    table.add_column(
        "Runner configured"
    )

    for name in ORDER:

        info = describe_backend(
            name
        )

        table.add_row(
            name,
            info["label"],
            str(
                info[
                    "repository_present"
                ]
            ),
            str(
                info[
                    "configured"
                ]
            ),
        )

    console.print(
        table
    )


@app.command()
def run(
    goal: str = typer.Option(
        ...,
        "--goal",
        "-g",
    ),

    systems: str = typer.Option(
        "community",
        "--systems",
        "-s",
        help=(
            "direct,cosci,robin,sakana "
            "or community"
        ),
    ),

    mode: str = typer.Option(
        "baseline",
        "--mode",
    ),

    cutoff_year: int | None = typer.Option(
        None,
        "--cutoff-year",
    ),

    use_mesh: bool = typer.Option(
        False,
        "--use-mesh",
    ),

    dry_run: bool = typer.Option(
        False,
        "--dry-run",
    ),
    model_profile: str = typer.Option(
        "glimmer",
        "--model-profile",
        help="Logical model profile used for this run.",
    ),
):

    request = build_request(
        goal=goal,
        systems=systems,
        mode=mode,
        constraints=[],
        cutoff_year=cutoff_year,
        use_mesh=use_mesh,
    )

    request.metadata["model_profile"] = (
        model_profile
    )

    result = execute(
        request,
        dry_run=dry_run,
    )

    console.print_json(
        json.dumps(
            result
        )
    )

    if (
        not dry_run
        and result.get("status") != "completed"
    ):
        raise typer.Exit(code=1)


@app.command(
    "mesh-route"
)
def mesh_route(
    goal: str = typer.Option(
        ...,
        "--goal",
        "-g",
    ),

    year: int | None = typer.Option(
        None,
        "--year",
    ),
):

    bridge = MeshBridge()

    result = bridge.route_goal(
        goal,
        year=year,
    )

    console.print_json(
        json.dumps(
            result
        )
    )


@app.command()
def web(
    host: str = "127.0.0.1",
    port: int = 7860,
):

    from merit.ui.web import (
        launch,
    )

    launch(
        host=host,
        port=port,
    )


if __name__ == "__main__":
    app()
