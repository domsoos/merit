"""Wire corrected data/figures into the existing paper refresh entry points."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def point(path, value):
    temporary = path.with_name(path.name + '.v151.tmp')
    temporary.write_text(str(value) + '\n')
    os.replace(temporary, path)


def refresh_study_archive(cfg, archive, out):
    """Retain the existing live, read-only Human review refresh and freeze its result."""
    import analyze as legacy
    import matplotlib.pyplot as plt
    with zipfile.ZipFile(archive) as z:
        # Check every archived input before combining it with fresh review exports.
        for name in ['manifest.json', 'serving/manifest.json']:
            for member, wanted in json.loads(z.read(name))['file_sha256'].items():
                if hashlib.sha256(z.read(member)).hexdigest() != wanted:
                    raise ValueError('INPUT_HASH_CHANGED: ' + member)
        original_items = json.loads(z.read('study/items.private.json'))
    live = out / 'live-study.private'
    live.mkdir()
    lookup, humans, human_snapshot = legacy.snapshot(cfg['database'], live)
    old = {r['id']: r for r in original_items}
    if set(old) != set(lookup) or any(old[i]['display_sha'] != lookup[i]['display_sha'] or
            json.loads(old[i]['output']) != json.loads(lookup[i]['output']) for i in old):
        raise ValueError('REVIEWED_OUTPUT_COHORT_CHANGED')
    judges, models = legacy.judge_rows(Path(cfg['judge_root']), lookup)
    previous = legacy.figure
    legacy.figure = lambda folder, name, fig: plt.close(fig)
    try:
        legacy.analyze_study(live, lookup, humans, judges, cfg.get('primary_judge', 'Gemini'))
    finally:
        legacy.figure = previous
    names = ['items.private.json', 'human-snapshot.json', 'item-ratings.csv', 'condition-summary.csv',
             'human-agreement.csv', 'human-llm-correlations.csv', 'within-problem-differences.csv',
             'condition-difference-summary.csv', 'expert_results.tex']
    overlay = {'study/' + name: (live / name).read_bytes() for name in names}
    # V154_CURRENT_COMMUNITY_RESOURCES: freeze the current CSV alongside current Human reviews.
    import csv, io
    resource = Path(cfg['study_root']) / 'analysis/condition_synthesis_resources.csv'
    raw = resource.read_bytes()
    resource_rows = list(csv.DictReader(io.StringIO(raw.decode())))
    resource_keys = [(r['problem'], r['condition']) for r in resource_rows]
    if len(resource_keys) != 25 or len(set(resource_keys)) != 25 or set(resource_keys) != {(r['problem'], r['condition']) for r in lookup.values()}:
        raise ValueError('CURRENT_COMMUNITY_COST_COHORT_DIFFERS')
    resource_sha = hashlib.sha256(raw).hexdigest()
    legacy.READS[str(resource.resolve())] = resource_sha
    overlay['study/condition-synthesis-resources.csv'] = raw
    overlay['study/community-resource-source.json'] = json.dumps({
        'source_path': str(resource.resolve()), 'sha256': resource_sha,
        'scope': 'recorded community synthesis tokens; shared native generation excluded',
    }, indent=2).encode()
    print('FROZEN_CURRENT_COMMUNITY_COSTS:', resource, 'SHA256:', resource_sha, flush=True)
    overlay['study/manifest.json'] = json.dumps({'configuration': cfg, 'human_snapshot': human_snapshot,
        'judge_models': models, 'input_hashes': legacy.READS, 'source_sha256': sha(legacy.__file__),
        'database_mode': 'ro; query_only; transaction snapshot', 'review_database_copied': False},
        indent=2).encode()
    overlay['sources/analyze.py'] = Path(legacy.__file__).read_bytes()
    overlay['sources/config.json'] = json.dumps(cfg, indent=2).encode()
    destination = out / 'frozen-input.zip'
    with zipfile.ZipFile(archive) as source, zipfile.ZipFile(destination, 'w', zipfile.ZIP_DEFLATED) as target:
        manifest = json.loads(source.read('manifest.json'))
        manifest['parent_input_archive_sha256'] = sha(archive)
        manifest['parent_study_snapshot'] = manifest.get('study_snapshot')
        manifest['study_snapshot'] = str(live)
        manifest['human_snapshot'] = human_snapshot
        manifest['parent_source_hashes'] = manifest.pop('source_hashes', {})
        manifest['source_hashes'] = {str(Path(legacy.__file__).resolve()): sha(legacy.__file__), **legacy.READS}
        for name, value in overlay.items():
            manifest['file_sha256'][name] = hashlib.sha256(value).hexdigest()
        for name in source.namelist():
            if name != 'manifest.json': target.writestr(name, overlay.pop(name, source.read(name)))
        for name, value in overlay.items(): target.writestr(name, value)
        target.writestr('manifest.json', json.dumps(manifest, indent=2).encode())
    print('FROZEN_CURRENT_REVIEW_EXPORT:', destination, flush=True)
    return destination


def refresh(config, bundle, layout='both', frozen_reviews=False):
    cfg = json.loads(Path(config).read_text())
    paper = Path(cfg['analysis_root']).resolve()
    archive = Path(bundle).expanduser().resolve(strict=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out = paper / 'snapshots' / (stamp + '-v151-' + secrets.token_hex(3))
    paper.mkdir(parents=True, exist_ok=True)
    with (paper / 'refresh.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        out.mkdir(parents=True)
        refresh_reviews = cfg.get('refresh_submitted_reviews', False) and not frozen_reviews
        original_archive = archive
        if refresh_reviews:
            archive = refresh_study_archive(cfg, archive, out)
        layouts = ['wide', 'column'] if layout == 'both' else [layout]
        env = dict(os.environ, OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', PYTHONDONTWRITEBYTECODE='1')
        print('FROZEN_CORRECTED_INPUT:', archive, 'SHA256:', sha(archive), flush=True)
        for size in layouts:
            subprocess.run([sys.executable, '-B', str(Path(__file__).with_name('paper_figures.py')),
                            '--bundle', str(archive), '--out', str(out / size), '--layout', size],
                           env=env, check=True)
        primary = out / ('wide' if 'wide' in layouts else layouts[0])
        for p in primary.iterdir():
            if p.is_dir():
                shutil.copytree(p, out / p.name)
            else:
                shutil.copy2(p, out / p.name)
        for p in (out / 'tables').iterdir():
            shutil.copy2(p, out / p.name)
        for p in (out / 'figures').glob('*.pdf'):
            shutil.copy2(p, out / p.name)
        for name in ['analyze.py', 'rb_paper_v145.py', 'paper_workflow.py']:
            shutil.copy2(Path(__file__).with_name(name), out / name)
        marker = {'workflow': 'corrected-paper-v151', 'input_archive': str(archive),
                  'input_archive_sha256': sha(archive), 'layouts': layouts,
                  'parent_input_archive': str(original_archive),
                  'human_source': ('Current submitted reviews read in one read-only transaction; the exact derived input is frozen-input.zip.'
                                   if refresh_reviews else 'Submitted-review snapshot frozen in the verified input archive; no live database read.'),
                  'title_free': True, 'display_names': ['Human', 'Gemini', 'Qwen', 'Direct', 'CoSci', 'Robin', 'Sakana'],
                  'outputs_sha256': {str(p.relative_to(out)): sha(p) for p in out.rglob('*') if p.is_file()}}
        (out / 'paper-figures-manifest.json').write_text(json.dumps(marker, indent=2) + '\n')
        point(paper / 'latest.txt', out)
        print('ANALYSIS_COMPLETE:', out, flush=True)
        print('WIDE_PDFS:', out / 'wide/figures' if 'wide' in layouts else 'not requested', flush=True)
        print('COLUMN_PDFS:', out / 'column/figures' if 'column' in layouts else 'not requested', flush=True)
        print('TABLE:', out / 'researchbench_results.tex', flush=True)
        print((out / 'researchbench_results.tex').read_text(), flush=True)
        print('NO_MODEL_CALLS_OR_REVIEW_DATABASE_WRITES', flush=True)
    return out


def supplement(paper, snapshot):
    marker = snapshot / 'paper-figures-manifest.json'
    if not marker.is_file():
        return False
    data = json.loads(marker.read_text())
    if data.get('workflow') != 'corrected-paper-v151':
        raise ValueError('UNKNOWN_CORRECTED_WORKFLOW')
    for rel, expected in data['outputs_sha256'].items():
        if sha(snapshot / rel) != expected:
            raise ValueError('CORRECTED_OUTPUT_CHANGED: ' + rel)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out = paper / 'supplements' / snapshot.name / (stamp + '-v151-' + secrets.token_hex(3))
    out.mkdir(parents=True)
    for p in (snapshot / 'figures').iterdir():
        if p.name.startswith('rb-'):
            shutil.copy2(p, out / p.name)
    for name in ['researchbench_results.tex', 'rb-native-disciplines.tex']:
        shutil.copy2(snapshot / name, out / name)
    (out / 'manifest.json').write_text(json.dumps({'snapshot': str(snapshot), 'source_manifest_sha256': sha(marker),
        'output_sha256': {p.name: sha(p) for p in out.iterdir() if p.is_file()}}, indent=2) + '\n')
    point(paper / 'latest-supplement.txt', out)
    print('SUPPLEMENT_COMPLETE:', out, flush=True)
    return True
