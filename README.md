# MERIT

Scientific discovery with AI co-scientists.

MERIT is a research framework for investigating
literature-grounded scientific hypothesis generation,
communication among AI co-scientists, and scientific
evaluation.

The framework integrates four generation methods:

- Direct inference with Muse-Glimmer-30B
- CoSci
- Robin
- Sakana

MERIT additionally studies community communication
protocols, scientific grounding, human and model-based
evaluation, and computational resource usage.

## Repository organization

| Directory | Purpose |
| --- | --- |
| `src/merit/` | Core framework, adapters and orchestration |
| `scripts/runners/` | Native co-scientist entry points |
| `scripts/perlmutter/` | HPC execution and experiment launchers |
| `experiments/` | Experimental protocols and historical studies |
| `services/` | Gateway and review service implementations |
| `config/` | Model and provenance configuration |
| `deploy/` | Deployment configuration |
| `tests/` | Framework and service tests |

## Documentation status

The repository is being reconciled with the completed
experimental implementations and deployment releases.

See:

- [Co-scientist integration](docs/co_scientists/README.md)
- [Reproducibility](REPRODUCIBILITY.md)
- [Development history](docs/development/commit_history.md)

## Demonstration

https://merit-api.lbl.gov/

The completed public example is a saved scientific
demonstration, not a new inference run.

## Research comparison

MERIT evaluates adapted co-scientist implementations
under a common inference backend. These integrations
should not be interpreted as exact reproductions of
all original systems under their original models,
tools or computational budgets.
