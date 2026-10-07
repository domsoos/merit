from __future__ import annotations

import gradio as gr

from merit.orchestrator import (
    build_request,
    execute,
)


SYSTEMS = [
    ("Direct", "direct"),
    (
        "LLNL Co-Scientist",
        "cosci",
    ),
    (
        "Robin",
        "robin",
    ),
    (
        "Sakana BFTS",
        "sakana",
    ),
]


def submit(
    goal,
    systems,
    mode,
    use_mesh,
    cutoff_year,
    dry_run,
):

    if not goal.strip():
        return {
            "error":
                "Research goal is empty"
        }

    if not systems:
        return {
            "error":
                "Select at least one system"
        }

    try:
        cutoff = (
            int(
                cutoff_year
            )
            if str(
                cutoff_year
            ).strip()
            else None
        )

        request = build_request(
            goal=goal,
            systems=",".join(
                systems
            ),
            mode=mode,
            constraints=[],
            cutoff_year=cutoff,
            use_mesh=use_mesh,
        )

        return execute(
            request,
            dry_run=dry_run,
        )

    except Exception as exc:
        return {
            "error":
                repr(exc)
        }


def build():

    with gr.Blocks(
        title="MERIT"
    ) as demo:

        gr.Markdown(
            """
# MERIT

### Multi-agent Evidence-grounded Research and Integrated Testing

Enter one scientific goal and choose which co-scientists should investigate it.
"""
        )

        goal = gr.Textbox(
            label="Research goal",
            lines=6,
            placeholder=(
                "Example: Identify a chemically plausible "
                "solid electrolyte / electrode interface "
                "design that could suppress lithium dendrites..."
            ),
        )

        systems = gr.CheckboxGroup(
            choices=SYSTEMS,
            value=[
                "cosci",
                "robin",
                "sakana",
            ],
            label="Co-scientists",
        )

        mode = gr.Radio(
            choices=[
                "baseline",
                "merit_grounded",
            ],
            value="baseline",
            label="Scientific mode",
        )

        use_mesh = gr.Checkbox(
            value=False,
            label=(
                "Use external MESH literature routing "
                "(MERIT-grounded only)"
            ),
        )

        cutoff_year = gr.Textbox(
            label="Evidence cutoff year",
            placeholder="Optional, e.g. 2024",
        )

        dry_run = gr.Checkbox(
            value=True,
            label=(
                "Dry run — plan without launching models"
            ),
        )

        launch_button = gr.Button(
            "Launch selected co-scientists",
            variant="primary",
        )

        output = gr.JSON(
            label="MERIT run"
        )

        launch_button.click(
            fn=submit,
            inputs=[
                goal,
                systems,
                mode,
                use_mesh,
                cutoff_year,
                dry_run,
            ],
            outputs=output,
        )

    return demo


def launch(
    host="127.0.0.1",
    port=7860,
):

    demo = build()

    demo.launch(
        server_name=host,
        server_port=port,
        share=False,
    )
