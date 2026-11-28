"""Export native resource evidence and locate separate RB subtasks; no job changes."""
import collections, contextlib, csv, datetime, hashlib, importlib.util, io, json
import math, os, re, sqlite3, subprocess, sys, tempfile, time
from pathlib import Path

SYSTEMS = ('direct', 'cosci', 'robin', 'sakana')

def number(v):
    return v if type(v) in (int, float) and math.isfinite(v) and v >= 0 else None

def read(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}

def write_csv(path, rows):
    if not rows:
        path.write_text('')
        return
    with path.open('w', newline='') as f:
        writer = csv.DictWriter(f, list(dict.fromkeys(k for r in rows for k in r)))
        writer.writeheader()
        writer.writerows(rows)

def tokens(payload):
    u = payload.get('usage') or {}
    if not isinstance(u, dict):
        u = {}
    p = number(u.get('prompt_tokens', u.get('input_tokens')))
    c = number(u.get('completion_tokens', u.get('output_tokens')))
    total = number(u.get('total_tokens'))
    complete = (p is not None and c is not None
                and (total is None or total == p+c)
                and u.get('token_counts_complete', True) is True
                and u.get('unknown_usage_attempts', 0) == 0)
    return p, c, p+c if complete else None, complete, number(u.get('llm_calls'))

def source_locations(roots, output):
    """Find launch references without executing scripts or printing source text."""
    roots = [p for p in roots if p.is_dir()]
    if not roots:
        return [], []
    pattern = r'run-retrieve|score-retrieve|run-rank|score-rank|retrieve\.jsonl|ranking\.jsonl|mesh_researchbench_full_retrieval'
    argv = ['rg', '-l', '-0', '--max-filesize', '512K', '--glob', '*.py', '--glob', '*.sh',
            '--glob', '*.slurm', '--glob', '!**/data/**', '--glob', '!**/envs/**',
            '--glob', '!**/third_party/**', '--glob', '!**/analysis/**', '--glob', '!**/native/**',
            pattern]+[str(p) for p in roots]
    try:
        q = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
        if q.returncode not in (0, 1):
            return [], ['SOURCE_SEARCH_FAILED']
    except (OSError, subprocess.TimeoutExpired) as error:
        return [], [type(error).__name__]
    references = []
    literal = re.compile(r'(?:/(?:pscratch|global|lustre)/|\$(?:PSCRATCH|HOME)/)[A-Za-z0-9_./${}-]+')
    for filename in sorted(set(os.fsdecode(q) for q in q.stdout.split(b'\0') if q)):
        p = Path(filename)
        try:
            text = p.read_text(errors='replace')
        except OSError:
            continue
        paths = sorted(set(m.group(0) for m in literal.finditer(text)
                           if re.search(r'researchbench|retriev|rank', m.group(0), re.I)
                           and not re.search(r'secret|credential|private_key', m.group(0), re.I)))
        references.append(dict(source_file=filename, source_sha256=hashlib.sha256(text.encode()).hexdigest(),
                               path_literals=paths))
    (output/'subtask-source-references.json').write_text(json.dumps(references, indent=2)+'\n')
    return references, []

def cosci(path, calls):
    if not path.is_file():
        return None, None, None, False, None
    wal = Path(str(path)+'-wal')
    if wal.is_file() and wal.stat().st_size:
        raise ValueError('ACTIVE_WAL_REQUIRES_CONSISTENT_SNAPSHOT')
    before = (path.stat().st_size, path.stat().st_mtime_ns)
    with sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1', uri=True) as db:
        rows = list(db.execute('SELECT session_id,id,input_tokens,output_tokens FROM transcripts'))
    if before != (path.stat().st_size, path.stat().st_mtime_ns):
        raise ValueError('TRANSCRIPTS_CHANGED_DURING_READ')
    prompt = completion = unknown = 0
    for sid, tid, p, c in rows:
        valid = type(p) is int and type(c) is int and min(p, c) >= 0 and p+c > 0
        key = json.dumps([sid, tid], separators=(',', ':'))
        value = dict(session_id=sid, transcript_id=tid, prompt_tokens=p,
                     completion_tokens=c, valid=valid)
        if key in calls and calls[key] != value:
            raise ValueError('CONFLICTING_CALL_ID')
        calls[key] = value
        if valid:
            prompt += p
            completion += c
        else:
            unknown += 1
    complete = bool(rows) and unknown == 0
    return prompt, completion, prompt+completion if complete else None, complete, len(rows)

def discover(roots, output):
    found, seen, errors, seen_files = [], set(), [], set()
    started, examined = time.monotonic(), 0
    skip = {'native', 'allocations', 'analysis', '.git', '__pycache__', 'envs',
            'models', 'node_modules', 'openalexpaper_catalog_v1'}
    for base in roots:
        if not base.is_dir() or str(base.resolve()) in seen:
            continue
        seen.add(str(base.resolve()))
        for folder, dirs, files in os.walk(base, followlinks=False, onerror=lambda e: errors.append(str(e))):
            path = Path(folder)
            depth = len(path.relative_to(base).parts)
            dirs[:] = sorted(d for d in dirs if d not in skip and depth < 8
                             and 'contamin' not in d.lower() and not d.startswith('openalex_abstract_scan'))
            for name in sorted(files):
                examined += 1
                if examined > 150000 or time.monotonic()-started > 40:
                    return found, errors+['DISCOVERY_LIMIT_REACHED; SEARCH_IS_PARTIAL']
                target = path/name
                label = str(target).lower()
                if not ('researchbench' in label or 'research_bench' in label or '/rb-' in label):
                    continue
                if not re.search(r'retriev|inspir|rank', label):
                    continue
                if target.suffix.lower() not in ('.jsonl', '.json', '.csv', '.sqlite', '.db'):
                    continue
                if any(word in name.lower() for word in ('secret', 'token', 'credential', 'client')):
                    continue
                if target.is_symlink():
                    continue
                canonical = str(target.resolve())
                if canonical in seen_files:
                    continue
                seen_files.add(canonical)
                item = dict(path=str(target), bytes=target.stat().st_size,
                            role='dataset' if any(p in ('data', 'tiny', 'third_party') for p in target.parts)
                            else 'unclassified_artifact', rows=None, keys='')
                if target.suffix in ('.json', '.jsonl', '.csv') and item['bytes'] <= 16_000_000:
                    try:
                        if target.suffix == '.jsonl':
                            with target.open() as f:
                                count, first = 0, None
                                for line in f:
                                    if line.strip():
                                        value = json.loads(line)
                                        if first is None:
                                            first = value
                                        count += 1
                            item['rows'] = count
                            item['keys'] = ','.join(sorted(first)) if isinstance(first, dict) else type(first).__name__
                        elif target.suffix == '.csv':
                            with target.open(newline='') as f:
                                reader = csv.reader(f)
                                item['keys'] = ','.join(next(reader, []))
                                item['rows'] = sum(1 for _ in reader)
                        else:
                            value = read(target)
                            item['keys'] = ','.join(sorted(value)) if isinstance(value, dict) else type(value).__name__
                            if isinstance(value, dict) and {'shard', 'matched_catalog_rows', 'matches'} <= set(value):
                                continue
                            item['rows'] = len(value) if isinstance(value, list) else None
                    except (OSError, ValueError) as error:
                        item['parse_error'] = type(error).__name__
                found.append(item)
    return found, errors

def main():
    os.umask(0o077)
    stage = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home()/'merit/staging/researchbench-recovery-v106'
    spec = importlib.util.spec_from_file_location('rb_audit_manager', stage/'manage.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    with contextlib.redirect_stdout(io.StringIO()):
        missing, selected = m.audit()
        work = m.rows()
    parent = m.PLAN/'analysis'
    parent.mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix='rb-accounting-v117-', dir=parent))
    snapshot = datetime.datetime.now(datetime.timezone.utc).isoformat()
    if isinstance(globals().get('_SOURCE'), bytes):
        (out/'audit-source.py').write_bytes(_SOURCE)
    print('ANALYSIS:', out, flush=True)
    by_index = {int(r['index']): dict(r, array_ordinal=i) for i, r in enumerate(work)}
    chosen = {str(Path(r['result_path']).resolve()): r for r in selected}
    meta, attempts, calls, issues, seen = {}, [], {}, [], set()
    for root in (m.PLAN/'results', m.DATA/'results'):
        for path in root.glob('tasks/*/native-execution.json'):
            manifest = read(path)
            for system, entry in (manifest.get('systems') or {}).items():
                if entry.get('output_dir'):
                    meta[str((Path(entry['output_dir'])/'result.json').resolve())] = dict(
                        entry, model_revision=manifest.get('model_revision'), code_commit=manifest.get('code_commit'))
        for directory in sorted(root.glob('tasks/*/native/*/*')):
            if not directory.is_dir():
                continue
            if not (directory.name.startswith(('attempt-', 'cpu-')) or (directory/'result.json').is_file()):
                continue
            path = directory/'result.json'
            key = str(path.resolve())
            if key in seen or path.parent.parent.name not in SYSTEMS:
                continue
            seen.add(key)
            idx, system = int(path.parents[3].name), path.parent.parent.name
            if idx not in by_index:
                continue
            raw = path.read_bytes() if path.is_file() else None
            digest = hashlib.sha256(raw).hexdigest() if raw is not None else None
            payload = read(path)
            if not isinstance(payload, dict):
                payload = {}
            if key in chosen and digest != chosen[key]['result_sha256']:
                raise ValueError('SELECTED_RESULT_CHANGED')
            p, c, total, complete, llm_calls = tokens(payload)
            source = 'result.usage'
            if system == 'cosci':
                source = 'co_scientist.db/transcripts'
                try:
                    p, c, total, complete, llm_calls = cosci(path.parent/'co_scientist.db', calls)
                except (OSError, ValueError, sqlite3.Error) as error:
                    p = c = total = llm_calls = None
                    complete = False
                    issues.append(dict(path=str(path), error=str(error)))
            wall = number(meta.get(key, {}).get('wall_seconds'))
            wall_source = 'native-execution.json'
            if wall is None:
                wall, wall_source = number(payload.get('elapsed_seconds')), 'result.elapsed_seconds'
            if wall is None:
                begin, end = number(payload.get('started_unix')), number(payload.get('ended_unix'))
                if begin is not None and end is not None and end >= begin:
                    wall, wall_source = end-begin, 'result.started_unix/ended_unix'
            row = dict(subtask='generation', benchmark_index=idx, array_ordinal=by_index[idx]['array_ordinal'],
                       sample_id=by_index[idx]['sample_id'], system=system, attempt=path.parent.name,
                       discipline=by_index[idx].get('discipline'), model=payload.get('model'),
                       request_sha256=by_index[idx].get('request_sha256'),
                       model_revision=meta.get(key, {}).get('model_revision'),
                       code_commit=meta.get(key, {}).get('code_commit'),
                       status=payload.get('status'), selected=key in chosen,
                       recorded_prompt_tokens=p, recorded_completion_tokens=c, total_tokens=total,
                       token_counts_complete=complete, token_source=source, llm_calls=llm_calls,
                       wall_seconds=wall, wall_source=wall_source if wall is not None else 'unavailable',
                       started_unix=payload.get('started_unix'), ended_unix=payload.get('ended_unix'),
                       gpu_hours_attribution='shared_allocation; see allocation ledger',
                       artifact_names=','.join(sorted(p.name for p in directory.iterdir())[:60]),
                       result_path=str(path), result_sha256=digest)
            attempts.append(row)
    write_csv(out/'native-all-attempts.csv', attempts)
    write_csv(out/'native-selected.csv', [r for r in attempts if r['selected']])
    assert len([r for r in attempts if r['selected']]) == len(selected), 'SELECTED_RESULT_NOT_IN_INVENTORY'
    lookup = {(r['benchmark_index'], r['system']): r for r in attempts if r['selected']}
    grid = []
    for idx, task in sorted(by_index.items()):
        for system in SYSTEMS:
            row = dict(benchmark_index=idx, array_ordinal=task['array_ordinal'], sample_id=task['sample_id'],
                       system=system, selected=False, status='NOT_VERIFIED', total_tokens=None,
                       token_counts_complete=False, wall_seconds=None)
            row.update(lookup.get((idx, system), {}))
            row['attempt_count'] = sum(r['benchmark_index'] == idx and r['system'] == system for r in attempts)
            grid.append(row)
    write_csv(out/'native-task-matrix.csv', grid)
    write_csv(out/'resource-gaps.csv', [r for r in grid if not r['token_counts_complete'] or r['wall_seconds'] is None])
    write_csv(out/'cosci-unique-calls.csv', list(calls.values()))
    arrays = {'59881564'}
    arrays.update(json.loads(Path('/global/u2/d/domsoos/merit/staging/rb-frozen-v122/config.json').read_text()).get('allocation_arrays', []))
    for path in (m.DATA/'logs').glob('wave-*_*.out'):
        match = re.fullmatch(r'wave-(\d+)_\d+\.out', path.name)
        if match:
            arrays.add(match[1])
    state = read(m.DATA/'state.json')
    if state.get('array'):
        arrays.add(str(state['array']))
    job_ids = set(arrays)
    for base in (m.PLAN/'allocations', m.DATA/'allocations'):
        for path in base.glob('job-*'):
            job = path.name[4:]
            if re.fullmatch(r'\d+(?:_\d+)?', job):
                job_ids.add(job)
    cmd = ['sacct', '-X', '-D', '-n', '-P', '-S', '2026-10-01', '-j', ','.join(sorted(job_ids)),
           '--format=JobID%60,JobIDRaw%60,State%40,ElapsedRaw,AllocTRES%250,Start,End']
    allocations = {}
    try:
        q = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=45)
        (out/'sacct.txt').write_text(q.stdout)
        if q.returncode:
            raise ValueError('SACCT_FAILED')
        for line in q.stdout.splitlines():
            parts = [p.strip() for p in line.split('|')]
            if len(parts) != 7:
                continue
            job, raw, status, elapsed, tres, start, end = parts
            match = re.fullmatch(r'(\d+)_(\d+)', job)
            if '.' in job or (not match and job not in job_ids):
                continue
            ordinal = int(match[2]) if match and match[1] in arrays else None
            ordinal = ordinal if ordinal is not None and ordinal < len(work) else None
            fields = dict(p.split('=', 1) for p in tres.split(',') if '=' in p)
            gpus = fields.get('gres/gpu')
            gpus = int(gpus) if gpus and gpus.isdigit() else None
            seconds = int(elapsed) if elapsed.isdigit() else None
            record = dict(job_id=job, job_id_raw=raw, array_ordinal=ordinal,
                          benchmark_index=work[ordinal]['index'] if ordinal is not None else None,
                          state=status, start=start, end=end,
                          allocated_gpus=gpus, elapsed_seconds=seconds,
                          allocated_gpu_hours=gpus*seconds/3600 if gpus is not None and seconds is not None else None,
                          attribution='task allocation shared by native systems; counted once'
                          if ordinal is not None else 'unmapped allocation; keep separate')
            if (raw, start) not in allocations or (seconds or 0) >= (allocations[(raw, start)]['elapsed_seconds'] or 0):
                allocations[(raw, start)] = record
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        issues.append(dict(stage='accounting', error=str(error)))
    write_csv(out/'task-allocations.csv', list(allocations.values()))
    print('NATIVE_VERIFIED:', len(selected), '/', len(work)*4, '| unfinished questions:', len(missing), flush=True)
    print('TASK_RESOURCE_MATRIX_ROWS:', len(grid), '| selected rows with resource gaps:',
          sum(r['selected'] and (not r['token_counts_complete'] or r['wall_seconds'] is None) for r in grid), flush=True)
    for system in SYSTEMS:
        rows = [r for r in attempts if r['system'] == system]
        pick = [r for r in rows if r['selected']]
        print(system, '| selected:', len(pick), '| complete token records:', sum(r['token_counts_complete'] for r in pick),
              '| timed:', sum(r['wall_seconds'] is not None for r in pick), '| all attempts:', len(rows),
              '| attempts with incomplete tokens:', sum(not r['token_counts_complete'] for r in rows), flush=True)
    print('ALLOCATION_RECORDS:', len(allocations), '| GPU-count gaps:', sum(r['allocated_gpus'] is None for r in allocations.values()), flush=True)
    scratch = Path('/pscratch/sd/d/domsoos')
    roots = [scratch/'merit/experiments', scratch/'merit/runs', scratch/'mesh/experiments',
             scratch/'mesh/runs', scratch/'merit/results', scratch/'mesh/results',
             scratch/'merit/third_party/ResearchBench',
             Path.home()/'merit/experiments', Path.home()/'mesh/experiments']
    refs, ref_errors = source_locations([Path.home()/'merit/scripts', Path.home()/'merit/experiments',
                                        scratch/'merit/experiments', scratch/'mesh/code', Path.home()/'mesh/scripts'], out)
    issues.extend(dict(stage='source-search', error=e) for e in ref_errors)
    for record in refs:
        for literal in record['path_literals']:
            p = Path(os.path.expandvars(literal))
            if any(p.is_relative_to(base) for base in (scratch/'merit', scratch/'mesh', Path.home()/'merit', Path.home()/'mesh')):
                if p.is_file():
                    roots.append(p.parent)
                elif p.is_dir():
                    roots.append(p)
    found, errors = discover(roots, out)
    write_csv(out/'retrieval-ranking-artifacts.csv', found)
    issues.extend(dict(stage='discovery', error=e) for e in errors)
    (out/'issues.json').write_text(json.dumps(issues, indent=2)+'\n')
    summary = dict(snapshot_utc=snapshot, verified_native_results=len(selected),
                   expected_native_results=len(work)*4, missing_ordinals=missing,
                   matrix_rows=len(grid), all_attempt_rows=len(attempts),
                   selected_resource_gaps=sum(r['selected'] and
                       (not r['token_counts_complete'] or r['wall_seconds'] is None) for r in grid),
                   issues=len(issues), csv_sha256={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in out.glob('*.csv')})
    (out/'summary.json').write_text(json.dumps(summary, indent=2)+'\n')
    print('RETRIEVAL_RANKING_ARTIFACTS:', len(found), '(inventory, not completion counts)')
    candidates = [r for r in found if r['role'] != 'dataset']
    candidates.sort(key=lambda r: (not (r['path'].endswith('.jsonl') or '.score.' in r['path']), r['path']))
    for row in candidates[:8]:
        print('SUBTASK_ARTIFACT:', row['path'], '| rows:', row['rows'], '| keys:', row['keys'][:180])
    print('SUBTASK_LAUNCH_REFERENCES:', len(refs))
    for record in refs[:4]:
        print('SUBTASK_SOURCE:', record['source_file'], '| paths:', ','.join(record['path_literals'][:2])[:300])
    print('ISSUES:', len(issues), '| DETAILS_SAVED:', out/'issues.json')
    print('AUDIT_COMPLETE; ONLY_NEW_ANALYSIS_FILES_WRITTEN; NO_JOB_OR_REVIEW_DATABASE_CHANGES')

if __name__ == '__main__':
    main()
