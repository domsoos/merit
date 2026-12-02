"""Isolated HTTP and preservation contracts; never load production data."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.staticfiles import StaticFiles


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RootRouteContracts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        site = self.root / 'site'
        (site / 'workspace/assets').mkdir(parents=True)
        (site / 'workspace/index.html').write_text('<html><head></head><body>NEW WORKSPACE</body></html>')
        (site / 'workspace/assets/workspace.js').write_text('/* unchanged asset */')
        (site / 'index.html').write_text('<html><head></head><body>ORIGINAL CONSOLE</body></html>')
        module = self.root / 'root_routes.py'
        module.write_bytes(Path(__file__).with_name('root_routes.py').read_bytes())
        app = FastAPI()

        @app.get('/review')
        def review():
            return {'route': 'review untouched'}

        @app.post('/api/review/sentinel')
        def review_post(payload: dict):
            return payload

        @app.get('/api/workspace/v1/auth/session')
        def auth():
            return {'detail': 'fixture only'}

        @app.get('/health')
        def health():
            return {'ok': True}

        app.mount('/', StaticFiles(directory=site, html=True))
        load_module(module, 'isolated_root_routes').install(app)
        self.client = TestClient(app)

    def tearDown(self):
        self.temp.cleanup()

    def test_root_renders_without_redirect(self):
        response = self.client.get('/', follow_redirects=False)
        self.assertEqual(response.status_code, 200)
        self.assertIn('NEW WORKSPACE', response.text)
        self.assertNotIn('location', response.headers)
        self.assertIn('text/html', response.headers['content-type'])
        self.assertEqual(self.client.head('/').status_code, 200)

    def test_existing_assets_and_bookmarks_work(self):
        self.assertIn('NEW WORKSPACE', self.client.get('/workspace/').text)
        self.assertIn('unchanged asset', self.client.get('/workspace/assets/workspace.js').text)

    def test_review_auth_health_fall_through(self):
        self.assertEqual(self.client.get('/review').json(), {'route': 'review untouched'})
        payload = {'sentinel': 'review payload unchanged'}
        self.assertEqual(self.client.post('/api/review/sentinel', json=payload).json(), payload)
        self.assertEqual(self.client.get('/api/workspace/v1/auth/session').json(), {'detail': 'fixture only'})
        self.assertEqual(self.client.get('/health').json(), {'ok': True})

    def test_previous_landing_is_not_public(self):
        for path in ('/classic', '/classic/', '/index.html'):
            response = self.client.get(path, follow_redirects=False)
            self.assertEqual(response.status_code, 404)
            self.assertNotIn('ORIGINAL CONSOLE', response.text)


if __name__ == '__main__':
    unittest.main()
