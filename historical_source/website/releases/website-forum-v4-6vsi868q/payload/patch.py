POLISH = '/* MERIT small layout refinements, v3 */\n.merit-partner{min-height:124px}\n.merit-partner:not(.merit-partner-mit) .merit-partner-logo{width:108px;height:58px;object-fit:contain}\n.merit-partner-primary{align-items:center;justify-content:center;padding:16px;text-align:center}\n.merit-partner-primary .merit-partner-meta{display:none}\n.merit-partner-primary .merit-partner-title{font-size:23px}\n.merit-partner-genesis .merit-partner-graphic{display:block;font-size:36px;line-height:1;margin-bottom:3px}\n.merit-full-pipeline{padding:24px;border:1px solid #e4e9e9;border-radius:11px;margin:20px 0 26px}\n.merit-full-pipeline h2{margin:0 0 8px}\n#meritFullPipelineStatus{padding:10px 12px;margin:12px 0 16px;border-radius:7px;line-height:1.6}\n.merit-full-pipeline-grid,#meritDemoMilestonesAndLit>div:first-child{gap:14px!important;align-items:start}\n.merit-full-pipeline-grid>details:not([open]),#meritDemoMilestonesAndLit>div:first-child>details:not([open]){min-height:112px;box-sizing:border-box}\n#meritGpuPlanSummary{padding:12px 14px;margin-top:16px;border-radius:7px;font-size:12px;line-height:1.6}\n@media(max-width:760px){\n .merit-full-pipeline{padding:18px}\n .merit-partner{min-height:124px}\n .merit-partner-mit{min-height:76px}\n .merit-full-pipeline-grid>details:not([open]),#meritDemoMilestonesAndLit>div:first-child>details:not([open]){min-height:0}\n}\n'
FORUM_STYLE = '.merit-partner-primary{background:#fff;box-shadow:0 2px 8px #172c3408}\n.forum-ai-logo{display:block;width:126px;height:104px;object-fit:contain;max-width:100%}\n'
LOGO_SHA = '1b6b6ac28630c72242d70970a9a9b99c65dc260a47dc815c23e06c2fc6a9d7f8'
from pathlib import Path
import hashlib
import re
import sys

root = Path(sys.argv[1] if len(sys.argv)>1 else '/app/services/gateway/site/workspace')
payload = Path(__file__).parent
page = root/'index.html'
css = root/'assets/workspace.css'
hashof = lambda b: hashlib.sha256(b).hexdigest()
base_css = '6d2a746dadfcdd37c1fde759ae652a5adb29819a9e3a4c5f697b2740e50d2c7a'
base_html = '4f848bba700571b8a292a5ed441fe516e316949514545276bd6ddfa9c993d87e'
polished_css = 'be1dc9b464a98e79fc84b812a2abda74800038fe778f55e33781282b4bf59fd2'
polished_html = '784b8dac529d71396a122fc6c43b1380a4c680e4e4e310f3811e3d6ac9149e47'
assert (hashof(css.read_bytes()),hashof(page.read_bytes())) in ((base_css,base_html),(polished_css,polished_html)), 'Parent workspace differs; stopped'
html = page.read_text()
old = '<span class="merit-partner-title">FORUM-AI</span>'
new = '<img class="forum-ai-logo" src="/workspace/assets/forum-ai-logo.png?v=forum4" alt="FORUM-AI logo" width="126" height="104">'
assert html.count(old)==1, 'FORUM-AI markup differs; stopped'
image = (payload/'forum-ai-logo.png').read_bytes()
assert hashof(image)==LOGO_SHA, 'Logo checksum differs; stopped'
style = css.read_text()
if hashof(css.read_bytes())==base_css:
    style += '\n'+POLISH
style += '\n'+FORUM_STYLE
html = html.replace(old,new)
html,count = re.subn(r'workspace\.css\?v=(assets2|polish3)', 'workspace.css?v=forum4',html)
assert count==1
css.write_text(style)
page.write_text(html)
(root/'assets/forum-ai-logo.png').write_bytes(image)
for p in (css,page,root/'assets/forum-ai-logo.png'):
    p.chmod(0o644)
print('FORUM_LOGO_AND_APPROVED_POLISH=PASS; ONLY_WORKSPACE_STATIC_FILES_CHANGED')
