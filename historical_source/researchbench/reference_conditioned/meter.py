"""Bounded local routing, durable attempts, SSE timing and prompt-bound replay."""
import collections
import fcntl
import http.server
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from common import digest, encoded, load, save, sha

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def json_request(url, value=None, key='merit-local', timeout=30):
    req = urllib.request.Request(url, data=encoded(value) if value is not None else None,
                                 headers={'Authorization': 'Bearer ' + key,
                                          'Content-Type': 'application/json'})
    with OPENER.open(req, timeout=timeout) as response:
        return json.load(response)


class Router:
    def __init__(self, root, endpoints, configuration, limit, end, model, context):
        self.root, self.endpoints, self.configuration = Path(root), endpoints, configuration
        self.gate, self.end = threading.BoundedSemaphore(limit), end
        self.model, self.context = model, context
        self.inflight = [0] * len(endpoints)
        self.lock = threading.Lock()
        self.new_calls = self.replays = 0
        self.done = collections.Counter()
        self.expected_first_inputs = {}
        self.checked_inputs = set()
        self.native_processes = set()
        self.failed = False
        router = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.0'

            def log_message(self, *args):
                pass

            def send(self, code, raw, stream=False):
                self.send_response(code)
                self.send_header('Content-Type', 'text/event-stream' if stream else 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def do_GET(self):
                self.send(200, encoded({'data': [{'id': router.model,
                                                'max_model_len': router.context}]}))

            def do_POST(self):
                match = re.fullmatch(r'/([a-z0-9-]+)/v1/chat/completions', self.path)
                if not match:
                    return self.send(404, b'{}')
                try:
                    body = self.rfile.read(int(self.headers['Content-Length']))
                    payload = json.loads(body)
                    tag = match[1]
                    with router.lock:
                        required = router.expected_first_inputs.get(tag)
                        if required and tag not in router.checked_inputs:
                            prompt_text = '\n'.join(m.get('content') or ''
                                for m in payload.get('messages', []) if isinstance(m.get('content'), str))
                            if not all(part in prompt_text for part in required):
                                save(router.root / 'input-rejections' / (tag + '.json'),
                                     {'tag': tag, 'reason': 'FIRST_OUTBOUND_PROMPT_DROPS_INSPIRATIONS'})
                                return self.send(422, b'{"error":"inspiration input binding failed"}')
                            router.checked_inputs.add(tag)
                    return router.forward(self, tag, payload)
                except Exception as error:
                    return self.send(502, encoded({'error': type(error).__name__}))

        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        self.base = 'http://127.0.0.1:' + str(self.server.server_address[1])
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def forward(self, handler, tag, payload):
        key = digest({'configuration': self.configuration, 'payload': payload})
        folder = self.root / 'http' / tag / key
        folder.mkdir(parents=True, exist_ok=True)
        stream = bool(payload.get('stream'))
        with (folder / 'lock').open('a+') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            cache = folder / 'accepted.json'
            if cache.exists():
                meta = load(cache)
                rawfile = folder / meta['response']
                if meta['configuration'] != self.configuration or sha(rawfile) != meta['sha256']:
                    raise ValueError('REPLAY_BINDING_CHANGED')
                save(folder / ('replay-' + secrets.token_hex(6) + '.json'),
                     {'utc': time.time(), 'job_id': os.environ.get('SLURM_JOB_ID'),
                      'source': meta['response'], 'new_provider_tokens': 0})
                with self.lock:
                    self.replays += 1
                return handler.send(200, rawfile.read_bytes(), stream)
            attempt = folder / ('attempt-' + secrets.token_hex(8))
            attempt.mkdir()
            save(attempt / 'request.json', payload)
            event = {'tag': tag, 'configuration': self.configuration,
                     'job_id': os.environ.get('SLURM_JOB_ID'), 'node': os.uname().nodename,
                     'created_utc': time.time(), 'prompt_tokens': None,
                     'completion_tokens': None, 'total_tokens': None,
                     'usage_complete': False, 'ttft_seconds': None,
                     'first_content_seconds': None, 'provider_started': False}
            save(attempt / 'usage.json', event)
            waiting = time.monotonic()
            admitted = False
            while time.time() < self.end:
                if self.gate.acquire(timeout=1):
                    admitted = True
                    break
            if not admitted:
                event.update(error='WAVE_END_BEFORE_ADMISSION', queue_seconds=time.monotonic() - waiting)
                save(attempt / 'usage.json', event)
                return handler.send(503, b'{"error":"wave end"}')
            with self.lock:
                replica = min(range(len(self.inflight)), key=self.inflight.__getitem__)
                self.inflight[replica] += 1
            endpoint = self.endpoints[replica]
            started = time.monotonic()
            event.update(replica=replica, queue_seconds=started - waiting,
                         start_utc=time.time(), provider_started=True)
            save(attempt / 'usage.json', event)
            actual = dict(payload)
            if stream:
                actual['stream_options'] = dict(actual.get('stream_options') or {}, include_usage=True)
            save(attempt / 'upstream-request.json', actual)
            usage, finish, sent, content, tool_content = {}, None, False, '', False
            try:
                request = urllib.request.Request(endpoint['base'] + '/chat/completions',
                    data=encoded(actual), headers={'Content-Type': 'application/json',
                                                  'Authorization': 'Bearer ' + endpoint['key']})
                with OPENER.open(request, timeout=max(1,min(1800,self.end-time.time()-20))) as response, (attempt / 'response.raw').open('xb') as raw:
                    if stream:
                        handler.send_response(200)
                        handler.send_header('Content-Type', 'text/event-stream')
                        handler.end_headers()
                        sent = True
                        for line in response:
                            raw.write(line)
                            raw.flush()
                            if line.startswith(b'data:') and line[5:].strip() != b'[DONE]':
                                obj = json.loads(line[5:])
                                usage = obj.get('usage') or usage
                                for choice in obj.get('choices') or []:
                                    finish = choice.get('finish_reason') or finish
                                    delta = choice.get('delta') or {}
                                    text = delta.get('content') or ''
                                    any_token = text or delta.get('reasoning_content') or delta.get('reasoning') or delta.get('tool_calls')
                                    if any_token and event['ttft_seconds'] is None:
                                        event['ttft_seconds'] = time.monotonic() - started
                                    if text and event['first_content_seconds'] is None:
                                        event['first_content_seconds'] = time.monotonic() - started
                                    content += text
                                    tool_content = tool_content or bool(delta.get('tool_calls'))
                            try:
                                handler.wfile.write(line)
                                handler.wfile.flush()
                            except (BrokenPipeError, ConnectionResetError):
                                pass
                    else:
                        data = response.read()
                        raw.write(data)
                        raw.flush()
                        obj = json.loads(data)
                        usage = obj.get('usage') or {}
                        choice = (obj.get('choices') or [{}])[0]
                        finish = choice.get('finish_reason')
                        message = choice.get('message') or {}
                        content = message.get('content') or ''
                        tool_content = bool(message.get('tool_calls'))
                    os.fsync(raw.fileno())
                event.update(finish_reason=finish, seconds=time.monotonic() - started, end_utc=time.time(),
                             response_sha256=sha(attempt / 'response.raw'))
                for name in ('prompt_tokens', 'completion_tokens', 'total_tokens'):
                    if type(usage.get(name)) is int and usage[name] >= 0:
                        event[name] = usage[name]
                event['usage_details'] = usage
                event['usage_complete'] = (all(event[k] is not None for k in ('prompt_tokens','completion_tokens','total_tokens'))
                    and event['total_tokens'] == event['prompt_tokens'] + event['completion_tokens'])
                # A transport cache never establishes scientific acceptance.
                cacheable = event['usage_complete'] and finish in ('stop', 'tool_calls') and bool(content or tool_content)
                if cacheable and (payload.get('response_format') or {}).get('type') == 'json_object':
                    try:
                        json.loads(content)
                    except (ValueError, TypeError):
                        cacheable = False
                save(attempt / 'usage.json', event)
                if cacheable and not tag.startswith('pilot-'):
                    save(cache, {'configuration': self.configuration,
                                 'response': str((attempt / 'response.raw').relative_to(folder)),
                                 'sha256': event['response_sha256']})
                with self.lock:
                    self.new_calls += 1
                if not sent:
                    handler.send(200, (attempt / 'response.raw').read_bytes())
            except Exception as error:
                event.update(error=type(error).__name__, seconds=time.monotonic() - started, end_utc=time.time())
                if isinstance(error, urllib.error.HTTPError):
                    (attempt / 'error.raw').write_bytes(error.read())
                    event['http_status'] = error.code
                save(attempt / 'usage.json', event)
                if not sent:
                    handler.send(502, encoded({'error': type(error).__name__}))
            finally:
                with self.lock:
                    self.inflight[replica] -= 1
                self.gate.release()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
