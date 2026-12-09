"""Authentication for the allocation-local Glimmer endpoint used by grounding."""
import os
import re
from urllib.parse import urlsplit


def model_headers(base_url):
    key = os.environ.get("MERIT_OPENAI_API_KEY", "")
    if not key:
        return {}
    parsed = urlsplit(base_url)
    if (parsed.scheme != "http" or parsed.hostname != "127.0.0.1"
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or parsed.path.rstrip("/") != "/v1" or parsed.port is None
            or not 1024 <= parsed.port <= 65535):
        raise ValueError("WARM_MODEL_KEY_REQUIRES_PRIVATE_LOOPBACK_URL")
    if not re.fullmatch(r"[0-9a-f]{64}", key):
        raise ValueError("INVALID_WARM_MODEL_KEY")
    return {"Authorization": "Bearer " + key}


def _request_key(url):
    """Return a key only for this run's configured loopback model origin."""
    key = os.environ.get("MERIT_OPENAI_API_KEY", "")
    if not key:
        return None
    expected = os.environ.get("MERIT_OPENAI_BASE_URL", "")
    if not expected:
        raise ValueError("WARM_MODEL_BASE_URL_REQUIRED")
    model_headers(expected)
    target, base = urlsplit(str(url)), urlsplit(expected)
    if (target.scheme != base.scheme or target.hostname != base.hostname
            or target.port != base.port or target.username or target.password
            or target.fragment or not (target.path.rstrip("/") == base.path.rstrip("/")
                                      or target.path.startswith(base.path.rstrip("/") + "/"))):
        return None
    return key


def model_request(factory, *args, **kwargs):
    request = factory(*args, **kwargs)
    key = _request_key(request.full_url)
    if key is not None:
        request.remove_header("Authorization")
        request.add_unredirected_header("Authorization", "Bearer " + key)
    return request


def model_openai(factory, *args, **kwargs):
    base = kwargs.get("base_url") or kwargs.get("openai_api_base")
    module = getattr(factory, "__module__", "")
    if base is None and module.startswith("openai"):
        base = os.environ.get("OPENAI_BASE_URL")
    if base is None and module.startswith("langchain"):
        base = os.environ.get("OPENAI_API_BASE") or os.environ.get("OPENAI_BASE_URL")
    key = _request_key(base) if base is not None else None
    if key is not None:
        fields = [name for name in ("api_key", "openai_api_key") if name in kwargs]
        for field in fields or ["api_key"]:
            kwargs[field] = key
    return factory(*args, **kwargs)


def model_http(factory, *args, **kwargs):
    url = kwargs.get("url")
    if url is None and args:
        index = 1 if getattr(factory, "__name__", "") == "request" else 0
        if len(args) > index:
            url = args[index]
    if url is not None:
        parsed = urlsplit(str(url))
        client = getattr(factory, "__self__", None)
        base = getattr(client, "base_url", None) or getattr(client, "_base_url", None)
        if not parsed.scheme and not parsed.netloc and base is not None:
            url = str(base).rstrip("/") + "/" + str(url).lstrip("/")
    key = _request_key(url) if url is not None else None
    if key is not None:
        original = kwargs.get("headers") or {}
        headers = {name: value for name, value in original.items() if name.lower() != "authorization"}
        headers["Authorization"] = "Bearer " + key
        kwargs["headers"] = headers
    return factory(*args, **kwargs)


def model_config(config):
    """Authenticate a LiteLLM configuration for the allocation-local model."""
    base = config.get("api_base") or config.get("base_url")
    if base is None:
        return config
    parsed = urlsplit(str(base))
    candidate = str(base).rstrip("/") + "/v1" if parsed.path in {"", "/"} else base
    key = _request_key(candidate)
    if key is None:
        return config
    result = dict(config)
    result["api_key"] = key
    return result
