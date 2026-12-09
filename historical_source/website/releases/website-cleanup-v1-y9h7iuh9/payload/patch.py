"""Apply only to an isolated image/copy. Production data are never opened."""
import ast
import hashlib
import json
from pathlib import Path
import re
import sys

PINS = {
    'workspace.js': '53dd0c5bf15c0649e014ba0522e7766fa2af8c43b69728f6c5bcf3c10be04c43',
    'workspace.css': '7b980c7e911305cbc83253dba644841582ea0c47c94b79aaf5c107a95327cfab',
    'demo_ba2zrnbo6.js': 'f446b1e165e2e255e1f5bde3e04bf123085ba645075f7873931b241310794e84',
}
INDEX_PIN = '1d46146ac6f73adac481f65a5a033dbad30a40a35a668e0bc0d20d2d83216cab'
ROOT_PIN = 'a0b6c699e428a162d5efebd921110f19e1f07455d30d84fdcb0306d287875952'


def once(text, old, new):
    if text.count(old) != 1:
        raise RuntimeError('Source anchor changed: ' + old[:100])
    return text.replace(old, new, 1)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def source_manifest(root):
    return {str(f.relative_to(root)): digest(f.read_bytes())
            for f in sorted((root / 'services').rglob('*'))
            if f.is_file() and not f.is_symlink()
            and f.suffix.lower() in {'.py', '.js', '.css', '.html', '.jpg', '.png', '.svg', '.jpeg'}}


def update_partners(partners):
    partners = partners.replace('alt="Berkeley Lab logo"', 'alt="Lawrence Berkeley National Laboratory logo"')
    partners = partners.replace('>Berkeley Lab</span>', '>Lawrence Berkeley National Laboratory</span>')
    mit = '''    <a class="merit-partner merit-partner-mit" href="https://www.mit.edu/" target="_blank" rel="noopener noreferrer"><span class="mit-wordmark">MIT</span><span><strong>Massachusetts Institute of Technology</strong><small>Research collaborators</small></span></a>
'''
    return once(partners, '  </div>\n</section>', mit + '  </div>\n</section>')


def update_html(html):
    html = once(html, '<body>', '<body class="merit-cleanup-v1">')
    html = once(html, 'href="/workspace/" aria-label=', 'href="/" aria-label=')
    html = once(html, '<strong>MERIT</strong><small>RESEARCH SYSTEMS</small>', '<strong>MERIT</strong>')
    html = once(html, '<span class="brand-orbit">✳</span>', '<span class="brand-orbit">✳︎</span>')
    a = html.index('  <div class="pilot-drafts">')
    b = html.index('  <p class="pilot-warning">', a)
    drafts = html[a:b].replace('Your prepared runs', 'Recent research')
    public_example = '''    <div id="completedExample" aria-label="Completed research example">
      <button id="meritDemoBa2ZrNbO6Btn" type="button">
        <strong>COMPLETED · C3 · Ba2ZrNbO6</strong>
        <span>Open completed run · saved example</span>
      </button>
      <p class="completed-example-note">No sign-in required</p>
    </div>
    <div id="recentDrafts"'''
    drafts = once(drafts, '    <div id="recentDrafts"', public_example)
    html = html[:a] + html[b:]
    a = html.index('    <div class="side-eyebrow">WORKSPACE</div>')
    b = html.index('    <div class="sidebar-spacer"></div>', a)
    navigation = re.search(r'<nav class="side-nav"[\s\S]*?</nav>', html[a:b]).group()
    navigation = navigation.replace('class="side-nav"', 'class="section-menu"')
    navigation = navigation.replace('aria-label="Primary navigation"', 'aria-label="Workspace sections"')
    navigation = navigation.replace('Live progress</a>', 'Execution details</a>').replace('Full pipeline</a>', 'Six milestones</a>')
    sidebar = '''    <a class="new-research" href="/#configure"><span aria-hidden="true">+</span> New research</a>
    <section class="history-block" aria-label="Your saved research and conversations">
''' + drafts + '''    </section>
'''
    html = html[:a] + sidebar + html[b:]
    a = html.index('    <div class="side-workflow">')
    b = html.index('    <div class="side-footer">', a)
    html = html[:a] + html[b:]
    a = html.index('      <div class="breadcrumb">')
    b = html.index('\n', a)
    menu = '''      <div class="topbar-left"><div class="breadcrumb">Research workspace</div>
        <details class="section-navigation" id="sectionNavigation">
          <summary>Jump to section</summary>
          <div class="section-popover">''' + navigation + '''
            <nav class="tool-menu" aria-label="Other research tools">
              <a href="/review">Expert review</a>
              <a href="/scientist-console-v5.html">Compute console</a>
              <a href="/api/workspace/v1/live-v113/ui">Live research pilot</a>
            </nav>
          </div>
        </details>
      </div>'''
    html = html[:a] + menu + html[b:]
    html = once(html, '<span class="environment-pill">● STAGED WORKSPACE</span><div class="avatar">PR</div>', '')
    html = once(html, 'Preview researcher', 'Researcher')
    a = html.index('    <section class="hero">')
    b = html.index('    <div class="content-width">', a)
    html = html[:a] + '''    <section class="hero">
      <div class="hero-grid">
        <h1>Scientific discovery<br><em>with AI co-scientists</em></h1>
        <p>Bring independent co-scientists and human researchers into one conversation, grounded in shared scientific evidence.</p>
      </div>
    </section>

''' + html[b:]
    partners = re.search(r'<section class="merit-partners"[\s\S]*?</section>', html).group()
    html = once(html, partners, update_partners(partners))
    html = html.replace('Connect your research account</h2>', 'Research account</h2>')
    html = html.replace('Choose your research mode</h2>', 'New investigation</h2>')
    html = html.replace('Configure your research</h2>', 'Research question and settings</h2>')
    html = once(html, '<p>Keep open scientific exploration separate from controlled evaluation.</p>', '')
    a = html.index('            <label class="field-label" for="profile">Research profile</label>')
    b = html.index('            <div id="questionGroup">', a)
    # Keep the existing internal open_science value and selectors; the public
    # form starts directly with the question and has no benchmark mode choice.
    html = html[:a] + '''            <div hidden aria-hidden="true">
              <select id="profile" tabindex="-1"><option value="open_science" selected>Open Science</option></select>
              <p id="profileNote"></p>
            </div>
''' + html[b:]
    html = once(html, '<div class="summary-metric"><span>Research</span><strong id="sumProfile">Open Science</strong></div>', '<div class="summary-metric" hidden><span>Research</span><strong id="sumProfile">Open Science</strong></div>')
    html = once(html, 'Prepare an open-science or ResearchBench run to create its versioned record.', 'Prepare a research run to create its saved record.')
    html = html.replace('From question to discovery</h2>', 'Run status</h2>')
    html = html.replace('Progress is driven by recorded backend events, never invented completion percentages.', 'Inspect execution details and the six research milestones below.')
    html = html.replace('The research conversation</h2>', 'Research conversation</h2>')
    html = once(html, '        <div class="progress-track" id="stageTrack">', '        <details class="execution-details"><summary>Execution details</summary>\n        <div class="progress-track" id="stageTrack">')
    html = once(html, '<span class="banner-meta" id="runIdView">—</span></div>', '<span class="banner-meta" id="runIdView">—</span></div>\n        </details>')
    html = html.replace('Post to thread ↑', 'Post to thread')
    html = once(html, '<p><a href="/api/workspace/v1/live-v113/ui">Live research and conversation pilot</a></p>', '')
    return re.sub(r'(/workspace/assets/[^"?]+)\?v=\d+', r'\1?v=cleanup5', html)


def update_workspace(js):
    js = once(js, '    currentRun = run;\n', '''    const selectionChanged = currentRun?.id !== run.id;
    currentRun = run;
    if (selectionChanged && run.request) {
      const request = run.request;
      for (const [id, value] of [['profile', request.profile], ['community', request.community_level], ['gpus', request.gpu_count]]) {
        if (value != null && [...$(id).options].some(option => option.value === String(value))) $(id).value = String(value);
      }
      $('question').value = request.question || '';
      $('humanEnabled').checked = request.human_enabled === true;
      if (['warm_session', 'queued_job'].includes(request.execution_mode)) setMode(request.execution_mode);
      if (request.duration_hours != null && [...$('duration').options].some(option => option.value === String(request.duration_hours))) $('duration').value = String(request.duration_hours);
      update();
    }
    window.dispatchEvent(new CustomEvent('merit:owned-run-selected', {detail:{id:run.id}}));
    document.body.dataset.meritView = 'owned';
    if (historyOwner && run.id) {
      try { sessionStorage.setItem('merit:last-run:' + historyOwner, run.id); } catch (_) {}
    }
    document.querySelectorAll('#recentDrafts button').forEach(button => {
      button.setAttribute('aria-current', String(button.dataset.runId === run.id));
    });
''')
    js = once(js, '  let draftSequence = 0;', '''  let draftSequence = 0;
  let historyOwner = '';
  let selectionSequence = 0;

  window.addEventListener('merit:demo-selected', () => {
    // Stop real-run polling/rendering from overwriting the saved example.
    currentRun = null;
    pipelineSeq++;
    pilotDisplaySeq++;
    selectionSequence++;
    const pipeline = $('meritFullPipeline');
    if (pipeline) {
      pipeline.dataset.v13Run = '';
      pipeline.querySelector('#meritV13RealWorkerEvents')?.replaceChildren();
    }
    if (meritV13WorkerPoll) clearInterval(meritV13WorkerPoll);
    document.body.dataset.meritView = 'example';
    document.querySelectorAll('#recentDrafts button').forEach(button => button.removeAttribute('aria-current'));
  });''')
    js = once(js, "    csrfToken = '';\n    sessionGeneration++;", "    csrfToken = '';\n    historyOwner = '';\n    selectionSequence++;\n    window.dispatchEvent(new Event('merit:workspace-reset'));\n    sessionGeneration++;")
    js = once(js, "      csrfToken = session.csrf;", "      csrfToken = session.csrf;\n      historyOwner = String(session.user);")
    js = once(js, '      await loadDrafts();', '''      await loadDrafts();
      const query = new URLSearchParams(location.search);
      let remembered = '';
      try { remembered = sessionStorage.getItem('merit:last-run:' + historyOwner) || ''; } catch (_) {}
      const restoreId = query.get('run') || remembered;
      if (restoreId && !query.has('example') && location.hash !== '#configure') {
        const sequence = ++selectionSequence;
        try {
          const saved = await api('/runs/' + encodeURIComponent(restoreId));
          if (sequence === selectionSequence) displayRun(saved);
        } catch (err) {
          if (sequence === selectionSequence && err.status !== 401) notify('Saved research could not be reopened: ' + err.message);
        }
      }''')
    js = once(js, "      button.type = 'button';\n      const state = document.createElement('strong');", "      button.type = 'button';\n      button.dataset.runId = String(item.id);\n      button.setAttribute('aria-current', String(currentRun?.id === item.id));\n      const state = document.createElement('strong');")
    js = once(js, "      state.textContent = item.state || 'DRAFT';", "      state.textContent = item.question || item.request?.question || ('Research run · ' + String(item.id).slice(0,8));")
    js = once(js, "      meta.textContent = `${String(item.id).slice(0,12)} · ${String(item.created_at || '').slice(0,16)}`;", "      meta.textContent = `${String(item.state || 'DRAFT').replaceAll('_', ' ')} · ${String(item.created_at || '').slice(0,10)}`;")
    js = once(js, "          displayRun(await api(`/runs/${encodeURIComponent(item.id)}`));", "          const sequence = ++selectionSequence;\n          const saved = await api(`/runs/${encodeURIComponent(item.id)}`);\n          if (sequence !== selectionSequence) return;\n          displayRun(saved);\n          const url = new URL(location.href); url.searchParams.delete('example'); url.searchParams.set('run', item.id);\n          history.replaceState(null, '', url.pathname + url.search + url.hash);")
    js = once(js, '      if (seen.size >= 12) break;', '      // All records returned by the existing owner-scoped API remain accessible.')
    js = once(js, "    location.replace('/workspace/');", "    location.replace('/');")
    js = once(js, "      $('prepareButton').textContent = 'Prepare run →';", "      $('prepareButton').textContent = 'Prepare run';")
    js = once(js, "    title.textContent = 'Research execution · six milestones';", "    title.textContent = 'Research progress · six milestones';")
    js = once(js, '  pipelinePanel();\n', '''  // Older workspace bookmarks and auth returns use the same app at the root.
  if (location.pathname === '/workspace/' || location.pathname === '/workspace') {
    history.replaceState(null, '', '/' + location.search + location.hash);
  }
  document.querySelector('a[href="#configure"]').addEventListener('click', event => {
    if (document.body.dataset.meritView === 'example') {
      event.preventDefault();
      location.assign('/#configure');
      location.reload();
    }
  });
  document.querySelectorAll('.section-popover a').forEach(link => link.addEventListener('click', () => {
    $('sectionNavigation').open = false;
  }));
  document.addEventListener('click', event => {
    const menu = $('sectionNavigation');
    if (menu.open && !menu.contains(event.target)) menu.open = false;
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      const menu = $('sectionNavigation');
      if (menu.open) { menu.open = false; menu.querySelector('summary').focus(); }
    }
  });
  pipelinePanel();
''')
    js = once(js, "        notify(`Workspace backend unavailable: ${err.message}`);\n    }\n  }", "        notify(`Workspace backend unavailable: ${err.message}`);\n    } finally {\n      window.meritWorkspaceInitialized = true;\n      window.dispatchEvent(new Event('merit:workspace-initialized'));\n    }\n  }")
    return js


def update_demo(js):
    js = once(js, '  let demoActive = false;', '''  let demoActive = false;
  const replayTimers = new Set();
  function replayTimer(fn, delay) {
    const id = window.setTimeout(() => { replayTimers.delete(id); if (demoActive) fn(); }, delay);
    replayTimers.add(id);
    return id;
  }
  function leaveReplay() {
    if (!demoActive) return;
    demoActive = false;
    for (const id of replayTimers) clearTimeout(id);
    replayTimers.clear();
    document.body.dataset.meritView = 'owned';
    for (const id of ['meritDemoMilestonesAndLit', 'meritDftVerification']) document.getElementById(id)?.remove();
    document.querySelectorAll('.agent-state').forEach(badge => { badge.textContent = 'IDLE'; badge.style.color = ''; });
  }
  window.addEventListener('merit:owned-run-selected', leaveReplay);
  window.addEventListener('merit:workspace-reset', leaveReplay);''')
    # Keep original scientific text, base64 images and transcript constants byte-for-byte.
    js = js.replace('      setTimeout(() => {', '      replayTimer(() => {')
    js = once(js, "      banner.insertAdjacentElement('afterend', agentsPanel);", '      progressSec.appendChild(agentsPanel);')
    js = once(js, '      demoActive = true;\n', '''      for (const id of replayTimers) clearTimeout(id);
      replayTimers.clear();
      window.dispatchEvent(new Event('merit:demo-selected'));
      demoActive = true;
      const url = new URL(location.href); url.searchParams.delete('run'); url.searchParams.set('example', 'ba2zrnbo6');
      history.replaceState(null, '', url.pathname + url.search + url.hash);
      document.getElementById('meritFullPipelineGrid')?.replaceChildren();
''')
    js = once(js, "const container = document.getElementById('recentDrafts');", "const container = document.getElementById('completedExample') || document.getElementById('recentDrafts');")
    js = once(js, "      if (!container || document.getElementById('meritDemoBa2ZrNbO6Btn')) return;", '''      if (!container) return;
      // The public completed-example button is rendered in the HTML, outside
      // both authentication controls and owner-scoped history updates.
      const existing = document.getElementById('meritDemoBa2ZrNbO6Btn');
      if (existing) {
        if (existing.dataset.meritReplayBound !== '1') {
          existing.addEventListener('click', activateBa2ZrNbO6Demo);
          existing.dataset.meritReplayBound = '1';
        }
        return;
      }''')
    js = once(js, "if (strong) strong.textContent = 'Completed C3 synthesis · Ba2ZrNbO6 (>300 GPa)';", "if (strong) strong.textContent = 'Completed C3 synthesis · Ba2ZrNbO6 · saved example';")
    js = once(js, "if (p) p.textContent = 'SFAPI task: 8644109 · Slurm job: 61309412 · 6/6 milestones complete · 4/4 co-scientists complete';", "if (p) p.textContent = 'Saved demonstration · 6 milestones · 4 co-scientists · no active compute';")
    js = once(js, "pipeStatus.textContent = '6/6 milestones complete · Slurm 61309412 · Ba2ZrNbO6 C3 synthesis verified';", "pipeStatus.textContent = '6/6 milestones complete · Ba2ZrNbO6 · saved demonstration';")
    js = once(js, "if (dlgStatus) dlgStatus.textContent = 'Interactive C3 thread active · Human feedback enabled';", "if (dlgStatus) dlgStatus.textContent = 'Saved C3 conversation · demonstration replies are scripted';")
    js = once(js, "if (statusEl) statusEl.textContent = 'C3 co-scientists deliberating on human input…';", "if (statusEl) statusEl.textContent = 'Preparing a scripted demonstration reply…';")
    js = once(js, "badge.textContent = 'RUNNING…';", "badge.textContent = 'REPLAY…';")
    js = once(js, "'SFAPI task 8644109',", "'Illustrated SFAPI task 8644109',")
    js = once(js, "'Slurm job 61309412',", "'Illustrated Slurm job 61309412',")
    js = once(js, "el.textContent = 'Allocated: 4 × A100 80 GB · Muse-Glimmer-30B TP=2 + GPU Qwen3 · Slurm 61309412';", "el.textContent = 'Saved example · illustrated hardware: 4 × A100 80 GB, Glimmer TP=2 + Qwen3 · no active allocation';")
    js = once(js, 'meta.textContent = `${DEMO_SHORT} · ${DEMO_CREATED} · E_[110] > 300 GPa`;', 'meta.textContent = `Saved example · ${DEMO_CREATED.slice(0,10)} · hypothesis target >300 GPa`;')
    # Fix the old disclosure grid stretching one short card to the height of its neighbor.
    js = once(js, "const startObserver = () => {\n    ensureDemoButton();", "window.addEventListener('merit:workspace-initialized', () => {\n    if (new URLSearchParams(location.search).get('example') === 'ba2zrnbo6') activateBa2ZrNbO6Demo();\n  });\n  const startObserver = () => {\n    ensureDemoButton();\n    if (window.meritWorkspaceInitialized && new URLSearchParams(location.search).get('example') === 'ba2zrnbo6') activateBa2ZrNbO6Demo();")
    # There is a stable mount point now; authentication never replaces it.
    a = js.index('    const obs = new MutationObserver(')
    b = js.index('\n  };', a)
    js = js[:a] + js[b:]
    return js


def install(app, payload):
    app, payload = Path(app), Path(payload)
    gateway = app / 'services/gateway'
    assets = gateway / 'site/workspace/assets'
    before = source_manifest(app)
    for filename, pin in PINS.items():
        if digest((assets / filename).read_bytes()) != pin:
            raise RuntimeError('Serving frontend changed; capture fresh source before patching: ' + filename)
    page = gateway / 'site/workspace/index.html'
    if digest(page.read_bytes()) != INDEX_PIN:
        raise RuntimeError('Serving workspace HTML changed; capture fresh source before patching')
    if digest((gateway / 'site/index.html').read_bytes()) != ROOT_PIN:
        raise RuntimeError('Former root page changed or moved; inspect its current location before patching')
    archive_receipt = json.loads((payload / 'archive_receipt.json').read_text())
    if archive_receipt.get('landing_sha256') != ROOT_PIN or archive_receipt.get('owner_only') is not True:
        raise RuntimeError('Verified owner-only archive of the old landing page is required')
    original = page.read_text()
    updated = update_html(original)
    # Preserve official assets/links; allow only the user's requested name and MIT credit.
    partners = re.search(r'<section class="merit-partners"[\s\S]*?</section>', original).group()
    if update_partners(partners) not in updated:
        raise RuntimeError('Unexpected change to affiliation block')
    page.write_text(updated)
    (assets / 'workspace.css').write_text((assets / 'workspace.css').read_text() + '\n' + (payload / 'cleanup.css').read_text())
    (assets / 'workspace.js').write_text(update_workspace((assets / 'workspace.js').read_text()))
    demo_path = assets / 'demo_ba2zrnbo6.js'
    demo_before = demo_path.read_text()
    demo_after = update_demo(demo_before)
    images = re.findall(r'data:image/jpeg;base64,[A-Za-z0-9+/=]+', demo_before)
    if len(images) != 2 or images != re.findall(r'data:image/jpeg;base64,[A-Za-z0-9+/=]+', demo_after):
        raise RuntimeError('Original figure bytes changed')
    # Preserve full scientific synthesis, evidence excerpts, and original saved messages.
    a = demo_before.index('  const RETRIEVED_PAPERS =')
    b = demo_before.index('  function promoteCoScientistStatusesAndExpandChat()')
    if demo_before[a:b] not in demo_after:
        raise RuntimeError('Saved scientific payload changed')
    demo_path.write_text(demo_after)
    backend = gateway / 'app.py'
    source = backend.read_text()
    tree = ast.parse(source)
    factory = next(n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == 'create_app')
    last = factory.body[-1]
    if not isinstance(last, ast.Return) or not isinstance(last.value, ast.Name) or last.value.id != 'app':
        raise RuntimeError('App factory changed; expected a final return app')
    lines = source.splitlines(keepends=True)
    lines[last.lineno - 1:last.lineno - 1] = [
        '    from services.gateway.cleanup_root_v1 import install as install_cleanup_root_v1\n',
        '    install_cleanup_root_v1(app)\n']
    new_source = ''.join(lines)
    compile(new_source, str(backend), 'exec')
    backend.write_text(new_source)
    (gateway / 'cleanup_root_v1.py').write_bytes((payload / 'root_routes.py').read_bytes())
    # The old index is safely archived in the operator's private Perlmutter
    # home by the builder. Keeping it in StaticFiles would expose /index.html.
    (gateway / 'site/index.html').unlink()
    allowed = {'services/gateway/app.py', 'services/gateway/site/index.html', 'services/gateway/site/workspace/index.html'} | {
        'services/gateway/site/workspace/assets/' + name for name in PINS}
    after = source_manifest(app)
    for path, pin in before.items():
        if path not in allowed and after.get(path) != pin:
            raise RuntimeError('Unexpected change outside presentation: ' + path)
    manifest = {'schema': 'merit-cleanup-v1', 'changed': sorted(allowed),
                'added': ['services/gateway/cleanup_root_v1.py'],
                'removed_from_public_site': ['services/gateway/site/index.html'],
                'archive': archive_receipt,
                'before': before, 'after': after,
                'figure_sha256': [digest(x.encode()) for x in images],
                'review_code_unchanged': True, 'production_data_opened': False}
    (gateway / 'cleanup_v1_manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print('CLEANUP_PATCH=PASS; AFFILIATIONS_FIGURES_SCIENCE_PRESERVED; REVIEW_SOURCE_UNCHANGED; NO_DATA_ACCESSED')


if __name__ == '__main__':
    install(sys.argv[1] if len(sys.argv) > 1 else '/app', Path(__file__).parent)
