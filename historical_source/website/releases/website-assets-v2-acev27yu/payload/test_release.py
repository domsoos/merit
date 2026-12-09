"""Exercise installed workspace assets without the old catch-all static mount."""
import importlib.util
from pathlib import Path
import re
import sys
from fastapi import FastAPI
from fastapi.testclient import TestClient

root = Path(sys.argv[1] if len(sys.argv) > 1 else '/app')
module_path = root / 'services/gateway/cleanup_root_v1.py'
spec = importlib.util.spec_from_file_location('installed_cleanup_routes', module_path)
routes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(routes)
app = FastAPI()
@app.get('/review')
def review():
    return {'sentinel': 'review route unchanged'}
@app.get('/api/workspace/v1/auth/session')
def session():
    return {'sentinel': 'auth route unchanged'}
routes.install(app)
client = TestClient(app)
home = client.get('/', follow_redirects=False)
assert home.status_code == 200 and 'location' not in home.headers
assert client.head('/').status_code == 200
assert client.get('/workspace/').status_code == 200
paths = re.findall(r'(?:src|href)="(/workspace/assets/[^\"]+)"', home.text)
assert len(paths) >= 4, paths
for path in paths:
    result = client.get(path, follow_redirects=False)
    assert result.status_code == 200, (path, result.status_code)
    assert len(result.content) > 100, path
    kind = result.headers['content-type']
    assert ('text/css' in kind if '.css' in path else
            'javascript' in kind if '.js' in path else 'image/svg+xml' in kind), (path, kind)
    assert client.head(path).status_code == 200
assert 'New research' in home.text and 'No sign-in required' in home.text
assert 'mit-logo.svg' in home.text and 'mit-wordmark' not in home.text
assert 'M360,360h44.445' in client.get('/workspace/assets/mit-logo.svg').text
assert client.get('/review').json() == {'sentinel': 'review route unchanged'}
assert client.get('/api/workspace/v1/auth/session').json() == {'sentinel': 'auth route unchanged'}
for path in ('/classic', '/classic/', '/index.html'):
    assert client.get(path, follow_redirects=False).status_code == 404, path
print('ROOT_ASSETS_LOGO=PASS; CSS_AND_JS_HTTP_200; REVIEW_AND_AUTH_FALL_THROUGH=PASS')
