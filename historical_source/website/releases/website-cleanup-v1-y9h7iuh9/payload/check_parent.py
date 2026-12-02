"""Build-time verification against the exact serving pod snapshot."""
import hashlib
import importlib.metadata
import json
from pathlib import Path
import sys

root = Path('/app')
snapshot = Path('/tmp/merit-cleanup-snapshot')
manifest = json.loads((snapshot / 'manifest.json').read_text())
runtime = json.loads((snapshot / 'runtime.json').read_text())
for path, expected in manifest.items():
    file = root / path
    if not file.is_file() or file.is_symlink() or hashlib.sha256(file.read_bytes()).hexdigest() != expected:
        raise SystemExit('PARENT_SOURCE_MISMATCH: ' + path)
if runtime.get('python') and sys.version.split()[0] != runtime['python']:
    raise SystemExit('PARENT_PYTHON_MISMATCH')
for name, version in runtime['packages'].items():
    if importlib.metadata.version(name) != version:
        raise SystemExit('PARENT_PACKAGE_MISMATCH: ' + name)
print('PINNED_PARENT_SOURCE_MATCH=PASS; EXISTING_PACKAGES_INHERITED_UNCHANGED')
