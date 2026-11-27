"""CPU-only validation of the captured Robin ranking function."""
import ast, collections, copy, csv, hashlib, io, itertools, os, re, socket, sys
from pathlib import Path

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def validated_games(candidates, text):
    if not isinstance(candidates, list) or len(candidates) != 5:
        raise ValueError('FIVE_SAVED_CANDIDATES_REQUIRED')
    ids = {int(c['index']): c for c in candidates}
    if set(ids) != set(range(5)):
        raise ValueError('ORIGINAL_CANDIDATE_IDS_CHANGED')
    reader = csv.DictReader(io.StringIO(text))
    if not {'Winner', 'Loser'} <= set(reader.fieldnames or []):
        raise ValueError('NATIVE_CSV_COLUMNS_CHANGED')
    games, pair_indices = [], set()
    for row in reader:
        pair = []
        for key in ('Winner', 'Loser'):
            match = re.fullmatch(r'\((.*),\s*(\d+)\)', row[key].strip(), flags=re.S)
            if not match:
                raise ValueError('INVALID_CANDIDATE_LABEL')
            title, index = match.group(1).strip(), int(match.group(2))
            if index not in ids or title != str(ids[index]['title']).strip():
                raise ValueError('CANDIDATE_TITLE_AND_ID_MISMATCH')
            pair.append(index)
        if pair[0] == pair[1]:
            raise ValueError('SELF_COMPARISON')
        if 'pair_ids' in row:
            listed = ast.literal_eval(row['pair_ids'])
            if not isinstance(listed, (tuple, list)) or len(listed) != 2 or set(map(int, listed)) != set(pair):
                raise ValueError('PAIR_IDS_MISMATCH')
        if 'pair_index' in row:
            index = int(row['pair_index'])
            if index in pair_indices:
                raise ValueError('DUPLICATE_PAIR_INDEX')
            pair_indices.add(index)
        games.append(tuple(pair))
    expected = set(itertools.combinations(range(5), 2))
    if len(games) != 10 or {tuple(sorted(g)) for g in games} != expected:
        raise ValueError('TEN_DISTINCT_REAL_COMPARISONS_REQUIRED')
    if pair_indices and pair_indices != set(range(10)):
        raise ValueError('PAIR_INDICES_CHANGED')
    return games

def native_boundary(source):
    tree = ast.parse(source)
    matches = [n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'rank_candidates']
    if len(matches) != 1:
        raise ValueError('CAPTURED_RANK_CANDIDATES_FUNCTION_CHANGED')
    function = matches[0]
    writers = []
    for index, node in enumerate(function.body):
        if not isinstance(node, ast.With):
            continue
        for item in node.items:
            call = item.context_expr
            if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                    and isinstance(call.func.value, ast.Name)
                    and call.func.value.id == 'ranking_csv' and call.func.attr == 'open'
                    and call.args and isinstance(call.args[0], ast.Constant)
                    and call.args[0].value == 'w'):
                writers.append(index)
    if len(writers) != 1:
        raise ValueError('CAPTURED_DICTWRITER_BLOCK_CHANGED')
    index = writers[0]
    suffix = copy.deepcopy(function.body[index+1:])
    if not suffix or any(isinstance(n, (ast.Await, ast.Global, ast.Nonlocal)) for s in suffix for n in ast.walk(s)):
        raise ValueError('SCORING_SUFFIX_CHANGED')
    return function, function.body[:index+1], suffix, {'ranking_csv': 'path'}

def block_network_and_writes(output):
    root = Path(output).resolve()
    def denied(*args, **kwargs):
        raise RuntimeError('NETWORK_FORBIDDEN_DURING_CPU_PREFLIGHT')
    socket.socket.connect = denied
    socket.create_connection = denied
    def check(path):
        if not isinstance(path, int) and not Path(os.fsdecode(path)).resolve().is_relative_to(root):
            raise RuntimeError('WRITE_OUTSIDE_NEW_PREFLIGHT_DIRECTORY')
    def audit(event, args):
        if event == 'open' and (args[2] or 0) & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND):
            check(args[0])
        elif event in ('os.mkdir', 'os.remove', 'os.rmdir'):
            check(args[0])
        elif event in ('os.rename', 'os.link', 'os.symlink'):
            check(args[0]); check(args[1])
        elif event == 'subprocess.Popen':
            raise RuntimeError('SUBPROCESS_FORBIDDEN_DURING_CPU_PREFLIGHT')
    sys.addaudithook(audit)

def replay(module, source, request, output, model, base_url, candidates, csv_text):
    expected = validated_games(candidates, csv_text)
    _, _, suffix, _ = native_boundary(source)
    path = Path(output)/'ranking.csv'
    if path.read_text() != csv_text:
        raise ValueError('PREFLIGHT_CSV_COPY_DIFFERS')
    pairs = module.uniformly_random_pairs(len(candidates), seed=module.PAIR_SEED, n_games=None)
    env = dict(vars(module))
    arguments = ['candidates', 'output_dir', 'ranking_csv', 'pairs']
    function = ast.FunctionDef(name='_saved_scoring', args=ast.arguments(posonlyargs=[],
        args=[ast.arg(arg=n) for n in arguments], vararg=None, kwonlyargs=[],
        kw_defaults=[], kwarg=None, defaults=[]), body=suffix, decorator_list=[])
    program = ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[]))
    original = module.choix.ilsr_pairwise
    calls = []
    def checked(n_items, data, **kwargs):
        games = [tuple(map(int, game)) for game in data]
        if n_items != 5 or collections.Counter(games) != collections.Counter(expected):
            raise ValueError('SCORER_DID_NOT_RECEIVE_TEN_REAL_GAMES')
        if kwargs != {'alpha': module.CHOIX_ALPHA}:
            raise ValueError('NATIVE_SCORER_PARAMETERS_CHANGED')
        calls.append(dict(method='ilsr_pairwise', n_items=n_items, games=games, **kwargs))
        return original(n_items, games, **kwargs)
    module.choix.ilsr_pairwise = checked
    try:
        exec(compile(program, 'captured-native-scoring', 'exec'), env)
        winner, ranking = env['_saved_scoring'](copy.deepcopy(candidates), Path(output), path, pairs)
        if len(calls) != 1 or winner not in range(5) or ranking['winner_id'] != winner:
            raise ValueError('NATIVE_SCORING_CONTRACT_CHANGED')
        if collections.Counter(map(tuple, ranking['games'])) != collections.Counter(expected):
            raise ValueError('NATIVE_RANKING_GAMES_CHANGED')
        return (winner, ranking), calls
    finally:
        module.choix.ilsr_pairwise = original
