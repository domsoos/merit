"""Connect canonical research modules to the pinned science runtime."""

import importlib
from pathlib import Path


def bind_research_package(repo):
    repo = Path(repo).resolve()
    canonical = repo / "src/merit"

    def extend(package, directory):
        directory = str(directory.resolve())

        if directory not in package.__path__:
            package.__path__ = [
                *package.__path__,
                directory,
            ]

    # Preserve the historical package and its existing
    # module search precedence.
    merit = importlib.import_module("merit")

    extend(merit, canonical)

    importlib.invalidate_caches()

    community = importlib.import_module("merit.community")

    extend(community, canonical / "community")

    importlib.invalidate_caches()

    expected_modules = {
        "merit.research": canonical / "research",
        "merit.research.session": canonical / "research",
        "merit.research.execution": canonical / "research",
        "merit.research.revisions": canonical / "research",
        "merit.community.protocols":
            canonical / "community/protocols",
    }

    for name, directory in expected_modules.items():
        module = importlib.import_module(name)

        source = Path(module.__file__).resolve()

        if not source.is_relative_to(directory.resolve()):
            raise ImportError(
                f"Incorrect canonical module binding: {name}"
            )

    return importlib.import_module("merit.research.session")


def native_session_environment(environment, api_key):
    """Bind an isolated native environment to its model session."""
    if not isinstance(api_key, str) or not api_key.strip():
        raise ValueError("MODEL_SESSION_CREDENTIAL_REQUIRED")

    result = dict(environment)

    override = result.get("MERIT_SAKANA_API_KEY")

    if override and override != api_key:
        raise ValueError("CONFLICTING_MODEL_CREDENTIALS")

    result["MERIT_OPENAI_API_KEY"] = api_key
    result["MERIT_LIVE_API_KEY"] = api_key

    return result
