"""Exercise the gateway's model selection and preflight without Google credentials."""

import os
import sys

import pytest

from services.commercial import __main__ as launch


V25 = "gemini-2.5-flash-lite"
V31 = "gemini-3.1-flash-lite"
V35 = "gemini-3.5-flash-lite"


@pytest.fixture
def startup(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-only")
    monkeypatch.delenv("MERIT_GEMINI_MODEL", raising=False)
    monkeypatch.setattr(sys, "argv", ["merit", "--gateway", "--probe-only"])
    monkeypatch.setattr(launch, "discover", lambda: {V25: {}, V31: {}, V35: {}})
    previous = os.umask(0o077)
    yield
    os.umask(previous)


def test_gateway_override(startup, monkeypatch):
    calls = []
    monkeypatch.setattr(launch, "probe", lambda model, info: calls.append(model))
    for model in [V31, V25, V35]:
        monkeypatch.setenv("MERIT_GEMINI_MODEL", model)
        launch.main()
    assert calls == [V31, V25, V35]


def test_gateway_default(startup, monkeypatch):
    calls = []
    monkeypatch.setattr(launch, "probe", lambda model, info: calls.append(model))
    launch.main()
    assert calls == [V31]


def test_gateway_pinned_404_stops_before_serving(startup, monkeypatch):
    calls = []

    def missing(model, info):
        calls.append(model)
        raise launch.Failure("GEMINI_HTTP_404")

    monkeypatch.setenv("MERIT_GEMINI_MODEL", V25)
    monkeypatch.setattr(launch, "probe", missing)
    with pytest.raises(launch.Failure, match="GEMINI_HTTP_404"):
        launch.main()
    assert calls == [V25]
