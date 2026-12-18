# MERIT commercial regression record

Source commit `f2aadf67bc67d0f8f3065b5f554d690248574a99` on `feat/commercial-models`. The [tests](https://github.com/domsoos/merit/tree/f2aadf67bc67d0f8f3065b5f554d690248574a99/tests) are versioned with the code.

* [Original run](original.txt) passed 55 tests and 7 subtests in 20.05 seconds during development.
* [Repeat run](rerun.txt) on the committed source passed 55 tests and 7 subtests in 13.68 seconds on Linux with Python 3.12.14 and pytest 9.2.0. [JUnit XML](results.xml) lists 55 named cases and includes the 7 subtests in its aggregate count of 62. Both runs reported one upstream Robin Pydantic deprecation warning. Machine paths and hostname were removed.
* [Separate browser rehearsal](fixture-receipt.json) used simulated authentication and model responses with the four native runners, C1 synthesis and two answered turns. Its model name identifies the fixture configuration. Token counts are synthetic. This does not establish live Gemini availability, production login or scientific quality.

To repeat the suite at this commit with Git and uv available, use a clean checkout and run

```bash
bash scripts/commercial.sh --test
PYTHONPATH="$PWD/src:$PWD" LITELLM_LOCAL_MODEL_COST_MAP=True \
  .venv/commercial/env/bin/python -m pytest -q tests --junitxml=runs/results.xml
```

The first command sets up the runner environment and checks the commercial subset. The second runs the full suite. No API key is needed. Dependencies resolved at a later date may differ.
