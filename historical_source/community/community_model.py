"""Authenticated private loopback chat; credentials never enter journal records."""
import json
import time
from urllib.parse import urlsplit
import urllib.error
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class LocalModel:
    def __init__(self, base_url, api_key):
        parsed = urlsplit(base_url)
        if (parsed.scheme != 'http' or parsed.hostname != '127.0.0.1' or parsed.path.rstrip('/') != '/v1'
                or not parsed.port or parsed.query or parsed.fragment or parsed.username or parsed.password):
            raise ValueError('PRIVATE_LOOPBACK_MODEL_REQUIRED')
        if not isinstance(api_key, str) or not api_key.strip() or '\n' in api_key or '\r' in api_key:
            raise ValueError('MODEL_API_KEY_REQUIRED')
        self.url = base_url.rstrip('/') + '/chat/completions'
        self.api_key = api_key
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def __call__(self, *, system_prompt, user_prompt, model, seed, temperature, max_tokens, timeout):
        body = {'model': model, 'messages': [{'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': user_prompt}], 'seed': seed, 'temperature': temperature,
                'max_tokens': max_tokens, 'response_format': {'type': 'json_object'}}
        request = urllib.request.Request(self.url, data=json.dumps(body).encode(), method='POST',
                    headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + self.api_key})
        started = time.monotonic()
        try:
            with self.opener.open(request, timeout=timeout) as response:
                raw = response.read(8 * 1024 * 1024 + 1)
            if len(raw) > 8 * 1024 * 1024:
                raise ValueError('MODEL_RESPONSE_TOO_LARGE')
            try:
                def nonfinite(_): raise ValueError('NONFINITE_MODEL_JSON_VALUE')
                decoded = json.loads(raw, parse_constant=nonfinite)
            except (ValueError, UnicodeError):
                return {'model': model, 'finish_reason': 'invalid_json', 'content': None, 'usage': None}
            choices = decoded.get('choices') if isinstance(decoded, dict) else None
            choice = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
            message = choice.get('message') or {}
            return {'model': decoded.get('model') if isinstance(decoded, dict) else None,
                    'finish_reason': choice.get('finish_reason'),
                    'content': message.get('content') if isinstance(message, dict) else None,
                    'usage': decoded.get('usage') if isinstance(decoded, dict) else None,
                    'elapsed_seconds': time.monotonic() - started}
        except urllib.error.HTTPError as exc:
            code = exc.code; exc.close()
            if code in {401, 403}:
                raise PermissionError('MODEL_AUTHENTICATION_FAILED') from None
            if code not in {408, 429, 500, 502, 503, 504}:
                raise RuntimeError('MODEL_HTTP_REQUEST_REJECTED_%d' % code) from None
            return {'model': model, 'finish_reason': 'service_unavailable', 'content': None, 'usage': None,
                    'http_status': code, 'elapsed_seconds': time.monotonic() - started}
        except (TimeoutError, urllib.error.URLError):
            return {'model': model, 'finish_reason': 'service_unavailable', 'content': None, 'usage': None,
                    'elapsed_seconds': time.monotonic() - started}
