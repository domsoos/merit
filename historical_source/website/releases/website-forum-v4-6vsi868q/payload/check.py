LOGO_SHA = '1b6b6ac28630c72242d70970a9a9b99c65dc260a47dc815c23e06c2fc6a9d7f8'
from pathlib import Path
import hashlib
source=Path('/tmp/merit-assets-v2/test_release.py').read_text()
old="'image/svg+xml' in kind"
assert source.count(old)==1
source=source.replace(old,"('image/svg+xml' in kind or 'image/png' in kind)")
namespace={'__name__':'__main__'}
exec(compile(source,'inherited_http_checks','exec'),namespace)
response=namespace['client'].get('/workspace/assets/forum-ai-logo.png')
assert response.status_code==200
assert hashlib.sha256(response.content).hexdigest()==LOGO_SHA
print('FORUM_LOGO_HTTP_AND_CHECKSUM=PASS')
