"""Repair workspace assets in an isolated derivative image only."""
import hashlib
import json
from pathlib import Path
import sys

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def install(root):
    root = Path(root)
    payload = Path(__file__).parent
    gateway = root / 'services/gateway'
    page = gateway / 'site/workspace/index.html'
    route = gateway / 'cleanup_root_v1.py'
    assets = page.parent / 'assets'
    expected = {
        page: '5432b1e09d32c7f44e5333026ddfd6240d5bbad7b23bf9d02666792e84b7f027',
        route: 'cde89f140345965e26e3accdc95ab7f53f5b2bda31c93ae2c45addb204f2199e',
    }
    for path, pin in expected.items():
        if not path.is_file() or path.is_symlink() or sha(path) != pin:
            raise SystemExit('Parent source differs; stopped: ' + str(path))
    extensions = {'.py', '.js', '.html', '.css', '.svg', '.png', '.jpg', '.jpeg'}
    def manifest():
        return {str(p.relative_to(root)): sha(p) for p in (root / 'services').rglob('*')
                if p.is_file() and not p.is_symlink() and p.suffix in extensions}
    before = manifest()
    html = page.read_text()
    old = '<span class="mit-wordmark">MIT</span>'
    new = '<img class="merit-partner-logo" src="/workspace/assets/mit-logo.svg?v=assets2" width="78" height="41" alt="MIT logo" loading="lazy">'
    if html.count(old) != 1:
        raise SystemExit('MIT markup differs; stopped.')
    html = html.replace(old, new).replace('?v=cleanup5', '?v=assets2')
    route.write_bytes((payload / 'root_routes.py').read_bytes())
    page.write_text(html)
    (assets / 'mit-logo.svg').write_bytes((payload / 'mit-logo.svg').read_bytes())
    for p in (route, page, assets / 'mit-logo.svg'):
        p.chmod(0o644)
    after = manifest()
    allowed = {'services/gateway/cleanup_root_v1.py',
               'services/gateway/site/workspace/index.html',
               'services/gateway/site/workspace/assets/mit-logo.svg'}
    changed = {p for p in set(before) | set(after) if before.get(p) != after.get(p)}
    if changed != allowed:
        raise SystemExit('Unexpected changed paths: ' + repr(sorted(changed)))
    report = gateway / 'cleanup_assets_v2_manifest.json'
    report.write_text(json.dumps({'changed': sorted(changed), 'before': before,
        'after': after, 'auth_and_review_source_unchanged': True,
        'production_data_accessed': False}, indent=2) + '\n')
    report.chmod(0o644)
    print('ASSET_REPAIR=PASS; AUTH_AND_REVIEW_SOURCE_UNCHANGED')

if __name__ == '__main__':
    install(sys.argv[1] if len(sys.argv) > 1 else '/app')
