"""Check live Gemini generation with synthetic prompts before serving investigations."""

import argparse
import asyncio
import getpass
import json
import os
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn

from .app import create, native
from .provider import Failure, Gemini, discover


def probe(model, info):
    with tempfile.TemporaryDirectory() as tmp:
        g = Gemini(Path(tmp), model, info)
        messages = [{"role": "user", "content": 'Return JSON {"label":"opal"}.'}]
        for expected in ("opal", "opal2"):
            result = g.complete(
                "probe",
                {
                    "model": model,
                    "messages": messages,
                    "response_format": {"type": "json_object"},
                },
            )
            reply = result["choices"][0]["message"]["content"]
            if json.loads(reply) != {"label": expected}:
                raise Failure("STRUCTURED_DIALOGUE_PROBE_FAILED")
            messages.extend(
                [
                    {"role": "assistant", "content": reply},
                    {
                        "role": "user",
                        "content": "Using the previous label, append the digit 2 and return the same JSON shape.",
                    },
                ]
            )
        tool = {
            "type": "function",
            "function": {
                "name": "record_test",
                "description": "Record a test label",
                "parameters": {
                    "type": "object",
                    "properties": {"label": {"type": "string"}},
                    "required": ["label"],
                },
            },
        }
        result = g.complete(
            "probe",
            {
                "model": model,
                "messages": [
                    {"role": "system", "content": "Return a tool call."},
                    {"role": "user", "content": "Record the label opal."},
                ],
                "tools": [tool],
            },
        )
        args = result["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"]
        if json.loads(args).get("label") != "opal":
            raise Failure("TOOL_PROBE_FAILED")
        print(
            json.dumps(
                {"probe": "passed", "model": model, "info": info, "usage": g.usage()}
            )
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=os.getenv("MERIT_GEMINI_MODEL"))
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Launch a visible C1 investigation and two follow-ups. Uses Gemini quota.",
    )
    parser.add_argument(
        "--gateway",
        action="store_true",
        help="Serve only the MERIT route with mandatory Globus session verification.",
    )
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--probe-only", action="store_true")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.gateway and args.demo:
        parser.error("The local rehearsal cannot operate the shared gateway")
    os.umask(0o077)
    os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
    if not (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")):
        if args.gateway:
            raise Failure("GEMINI_KEY_MISSING")
        os.environ["GEMINI_API_KEY"] = getpass.getpass(
            "Google API key (hidden): "
        ).strip()
    models = discover()
    if args.list:
        print(json.dumps(models, indent=2))
        return
    model = args.model or next(
        (
            m
            for m in (
                "gemini-3.1-flash-lite",
                "gemini-3.5-flash-lite",
                # The catalog may include 2.5 for projects without prior usage.
                "gemini-2.5-flash-lite",
            )
            if m in models
        ),
        None,
    )
    if args.gateway and model and not model.endswith("-flash-lite"):
        raise Failure("GATEWAY_REQUIRES_FLASH_LITE")
    if model not in models:
        raise Failure(
            "Choose --model from these accessible models: " + ", ".join(models)
        )
    print(f"Checking {model} with two short JSON messages and one function call.")
    try:
        probe(model, models[model])
    except Failure as exc:
        if str(exc) == "GEMINI_HTTP_404":
            print(
                f"Gemini listed {model}, but POST /v1beta/openai/chat/completions "
                "returned 404. Check project model access or set MERIT_GEMINI_MODEL "
                "to another available Flash-Lite model.",
                file=sys.stderr,
            )
        raise
    if args.probe_only:
        return
    if not args.gateway:
        print(
            f"Open http://127.0.0.1:{args.port}/ in your browser. Use only public questions and follow-ups."
        )
    site = create(
        Path("/data/merit-gemini")
        if args.gateway
        else native.ROOT / "runs" / "commercial",
        model,
        models[model],
        gateway=args.gateway,
    )
    if args.demo:
        lifespan = site.router.lifespan_context

        @asynccontextmanager
        async def rehearse(app):
            async with lifespan(app):
                # Only start once the process owns its private state directory.
                env = {
                    k: v
                    for k, v in os.environ.items()
                    if k not in {"GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENALEX_API_KEY"}
                }
                process = await asyncio.create_subprocess_exec(
                    sys.executable,
                    "-m",
                    "services.commercial.rehearse",
                    str(args.port),
                    env=env,
                )
                try:
                    yield
                finally:
                    if process.returncode is None:
                        process.terminate()
                        await asyncio.wait_for(process.wait(), timeout=10)

        site.router.lifespan_context = rehearse
    uvicorn.run(
        site,
        host="0.0.0.0" if args.gateway else "127.0.0.1",
        port=args.port,
        proxy_headers=False,
        access_log=False,
    )


if __name__ == "__main__":
    try:
        main()
    except Failure as exc:
        raise SystemExit(str(exc)) from None
