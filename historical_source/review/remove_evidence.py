import re
from pathlib import Path

root = Path('/app/services/review_v53')
index = root / 'index.html'
ui = root / 'ui.js'

html = index.read_text()
pattern = r'''<details\b(?=[^>]*\bid=["']sourceDetails["'])[^>]*>.*?</details>'''
html, count = re.subn(pattern, '', html, flags=re.S)
if count != 1:
    raise ValueError('EXPECTED_ONE_HYPOTHESIS_EVIDENCE_PANEL')

js = ui.read_text()
start = js.index('function renderSources(sources){')
end = js.index('async function openClaim(id){', start)
js = js[:start] + js[end:]

call = 'renderSources(claim.output.sources||[]);'
if js.count(call) != 1:
    raise ValueError('EXPECTED_ONE_HYPOTHESIS_EVIDENCE_RENDER')
js = js.replace(call, '', 1)

assert 'sourceDetails' not in js
assert 'function renderLiterature(packets)' in js
assert 'claim.output.hypothesis' in js
assert 'id="literatureTasks"' in html
assert 'id="ratingForm"' in html

index.write_text(html)
ui.write_text(js)
for path in (index, ui):
    path.chmod(0o644)

print('V98=PASS; REPEATED_EVIDENCE_PANEL_REMOVED; LITERATURE_SECTION_RETAINED; REVIEW_DATA_UNCHANGED')
