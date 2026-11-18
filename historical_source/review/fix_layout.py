from pathlib import Path
from html.parser import HTMLParser

root = Path('/app/services/review_v53')
index = root / 'index.html'

old = '<div><span class="count" id="completed"></span><progress id="personalProgress" max="10" value="0" aria-label="Your submitted hypothesis reviews" style="display:block;width:100%"></progress><p id="studyProgressLabel" class="small"></p><progress id="studyProgress" max="50" value="0" aria-label="Study submitted hypothesis reviews" style="display:block;width:100%"></progress></div>'

new = '''<div class="review-progress" aria-label="Review progress">
  <div class="review-progress-card">
    <p class="review-progress-title">Your reviews</p>
    <span id="completed" class="review-progress-label"></span>
    <progress id="personalProgress" max="10" value="0"
      aria-label="Your submitted hypothesis reviews"></progress>
  </div>
  <div class="review-progress-card">
    <p class="review-progress-title">Study total</p>
    <span id="studyProgressLabel" class="review-progress-label"></span>
    <progress id="studyProgress" max="50" value="0"
      aria-label="Study submitted hypothesis reviews"></progress>
  </div>
</div>'''

html = index.read_text()
if html.count(old + '</div>') != 1:
    raise ValueError('EXPECTED_V96_PROGRESS_MARKUP_REQUIRED')

# Close the heading before inserting the separate progress row.
html = html.replace(old + '</div>', '</div>' + new, 1)

class Check(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.stack = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if 'id' in attrs:
            self.ids.append(attrs['id'])
        if tag == 'div':
            self.stack.append(attrs.get('class', ''))
        if tag == 'progress':
            assert not any(
                'section-heading' in value.split()
                for value in self.stack
            )
            assert 'style' not in attrs

    def handle_endtag(self, tag):
        if tag == 'div' and self.stack:
            self.stack.pop()

check = Check()
check.feed(html)
for identifier in (
    'completed', 'personalProgress',
    'studyProgressLabel', 'studyProgress'
):
    assert check.ids.count(identifier) == 1, identifier

script = root / 'app.js'
js = script.read_text()
for before, after in (
    (
        '${data.completed||0} / 10 hypothesis reviews submitted',
        '${data.completed||0} of 10 completed'
    ),
    (
        'Study progress: ${data.study_completed||0} / 50 hypothesis reviews submitted',
        '${data.study_completed||0} of 50 completed'
    )
):
    if js.count(before) != 1:
        raise ValueError('EXPECTED_V96_PROGRESS_LABEL_REQUIRED')
    js = js.replace(before, after, 1)

css = root / 'style.css'
styles = '''
/* Review desk progress, v97. */
#dashboard .review-progress {
  display:grid;
  grid-template-columns:repeat(2,minmax(0,1fr));
  gap:1rem;
  margin:0 0 1.5rem;
  width:100%;
  min-width:0;
}
#dashboard .review-progress-card {
  display:block;
  min-width:0;
  padding:1.1rem 1.25rem;
  background:#fff;
  border:1px solid #d5e0e7;
  border-radius:12px;
}
#dashboard .review-progress-title {
  display:block;
  margin:0 0 .35rem;
  color:#526b7b;
  font-size:.85rem;
  font-weight:600;
  line-height:1.4;
}
#dashboard .review-progress-label {
  display:block;
  margin:0 0 .8rem;
  color:#1d3547;
  font-size:1rem;
  font-weight:600;
  line-height:1.5;
  white-space:normal;
  overflow-wrap:anywhere;
}
#dashboard .review-progress progress {
  display:block;
  appearance:none;
  -webkit-appearance:none;
  width:100%;
  max-width:100%;
  height:.5rem;
  margin:0;
  border:0;
  border-radius:999px;
  overflow:hidden;
  background:#e5edf1;
  color:#1c6882;
  accent-color:#1c6882;
}
#dashboard .review-progress progress::-webkit-progress-bar {
  background:#e5edf1;
  border-radius:999px;
}
#dashboard .review-progress progress::-webkit-progress-value {
  background:#1c6882;
  border-radius:999px;
}
#dashboard .review-progress progress::-moz-progress-bar {
  background:#1c6882;
  border-radius:999px;
}
@media(max-width:640px) {
  #dashboard .review-progress {
    grid-template-columns:minmax(0,1fr);
    gap:.75rem;
  }
}
'''

index.write_text(html)
script.write_text(js)
with css.open('a') as stream:
    stream.write(styles)

for path in (index, script, css):
    path.chmod(0o644)

print('V97_LAYOUT_CHECK=PASS; REVIEW_DATA_UNCHANGED')
