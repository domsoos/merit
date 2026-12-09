from pathlib import Path
import hashlib
root=Path('/app/services/gateway/site/workspace')
page=root/'index.html'
css=root/'assets/workspace.css'
assert hashlib.sha256(page.read_bytes()).hexdigest()=='494cf3ce5b266ab08ba010346918955ede5178e12adf3a6d6feb444794c6f5dc', 'HTML differs; stopped'
assert hashlib.sha256(css.read_bytes()).hexdigest()=='175313ea2a8654bd6a8759b7ef696c4d5c42f65650baaaa8bfcf8e76d4674f24', 'CSS differs; stopped'
html=page.read_text()
old='<small>Research collaborators</small>'
assert html.count(old)==1
assert html.count('workspace.css?v=forum4')==1
html=html.replace(old,'').replace('workspace.css?v=forum4','workspace.css?v=logos5')
style='\n.merit-cleanup-v1 .merit-partner img[alt="Oak Ridge National Laboratory logo"]{width:126px;height:68px;max-width:100%;object-fit:contain}\n'
css.write_text(css.read_text()+style)
page.write_text(html)
print('ORNL_LARGER_AND_MIT_SUBTITLE_REMOVED=PASS')
