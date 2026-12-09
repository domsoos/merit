"""Pure task contracts; no model imports or network side effects."""
import collections
import hashlib
import json
import math
import os
import re
import secrets
from pathlib import Path

SYSTEMS = ('direct', 'cosci', 'robin', 'sakana')
PROTOCOL = 'researchbench_gold_title_abstract_native_v147'


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      separators=(',', ':'), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp-' + secrets.token_hex(6))
    with tmp.open('xb') as f:
        f.write(encoded(value) + b'\n')
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def load(path):
    return json.loads(Path(path).read_bytes())


def rows(path):
    with Path(path).open() as f:
        return [json.loads(s) for s in f if s.strip()]


def ident(sample_id):
    return hashlib.sha256(sample_id.encode()).hexdigest()[:24]


def generation_view(row):
    inspirations = row.get('gold_inspirations') or row.get('true_retrieve')
    if not isinstance(inspirations, list) or not inspirations:
        raise ValueError('NO_GOLD_INSPIRATIONS')
    view = {'research_question': row['research_question'], 'inspirations': []}
    for paper in inspirations:
        title, abstract = paper.get('title'), paper.get('abstract', '')
        if not isinstance(title, str) or not title.strip():
            raise ValueError('EMPTY_INSPIRATION_TITLE')
        if not isinstance(abstract, str):
            raise ValueError('INSPIRATION_ABSTRACT_IS_NOT_TEXT')
        view['inspirations'].append({'title': title, 'abstract': abstract})
    return view


def native_request(row):
    view = generation_view(row)
    # This exact string is supplied to all four native interfaces. No answers,
    # reasons, survey, target metadata, or whole benchmark rows are serialized.
    goal = 'RESEARCH QUESTION\n' + view['research_question']
    goal += '\n\nSUPPLIED INSPIRATION PAPERS\n'
    for i, paper in enumerate(view['inspirations'], 1):
        goal += f'\nPaper {i}\nTitle: {paper["title"]}\nAbstract: {paper["abstract"]}\n'
    goal += ('\nUse the supplied inspiration papers to propose a specific, '
             'testable hypothesis addressing the research question.')
    return {'run_id': 'rb147-' + ident(row['sample_id']), 'mode': 'baseline',
            'use_mesh': False, 'goal': goal, 'systems': list(SYSTEMS),
            'constraints': [], 'metadata': {}}


def retrieve_view(row):
    papers = [{'title': c['title'], 'abstract': c.get('abstract', '')}
              for c in row['candidates']]
    if not papers:
        raise ValueError('RETRIEVAL_CANDIDATE_POOL_EMPTY')
    return {'sample_id': row['sample_id'],
            'research_question': row['research_question'], 'candidates': papers}


def bm25_scores(query, documents):
    token = lambda s: re.findall(r'\w+', s.casefold())
    counts = [collections.Counter(token(s)) for s in documents]
    lengths = [sum(c.values()) for c in counts]
    n = len(counts)
    avg = sum(lengths) / n or 1
    df = collections.Counter(t for c in counts for t in c)
    terms = sorted(set(token(query)))
    return [sum(math.log(1 + (n - df[t] + .5) / (df[t] + .5)) * c[t] * 2.2 /
                (c[t] + 1.2 * (.25 + .75 * length / avg))
                for t in terms if c[t]) for c, length in zip(counts, lengths)]


def score_order(scores, documents):
    # Content-based ties work identically in reversed presentations.
    return sorted(range(len(scores)), key=lambda i: (-scores[i], digest(documents[i])))


def window_selection(row, scores, method):
    documents = [c['title'] + '\n' + c.get('abstract', '') for c in row['candidates']]
    order = score_order(scores, documents)
    rank = {i: n for n, i in enumerate(order)}
    first = [i for start in range(0, len(documents), 15)
             for i in sorted(range(start, min(start + 15, len(documents))), key=rank.__getitem__)[:3]]
    second = [i for start in range(0, len(first), 15)
              for i in sorted(first[start:start + 15], key=rank.__getitem__)[:3]]
    return {'sample_id': row['sample_id'], 'model': method,
            'selected_round1_titles': [row['candidates'][i]['title'] for i in first],
            'selected_round2_titles': [row['candidates'][i]['title'] for i in second]}


def ranking_prediction(row, texts, scores, run_ranking_record, ranking_prompt):
    # Model scores are computed before this scoring-only adapter is invoked.
    score_by_text = dict(zip(texts, scores))
    mapping = {}
    for negative in row['fake_negative_hypotheses'] + row['model_negative_hypotheses']:
        for a, b in ((row['gold_hypothesis'], negative), (negative, row['gold_hypothesis'])):
            ka, kb = (-score_by_text[a], digest(a)), (-score_by_text[b], digest(b))
            winner = 1 if ka <= kb else 2
            prompt = ranking_prompt(row['research_question'], a, b)
            response = '**Selection of research hypothesis candidate**: candidate ' + str(winner)
            if prompt in mapping and mapping[prompt] != response:
                raise ValueError('AMBIGUOUS_DUPLICATE_RANKING_PROMPT')
            mapping[prompt] = response

    class Client:
        is_mock = False

        def generate(self, prompt, *, temperature=0):
            return mapping[prompt]

    return run_ranking_record(row, Client(), order='both')
