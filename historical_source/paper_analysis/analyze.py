"""Read-only study analysis and ResearchBench figures. No model calls."""
import argparse,collections,concurrent.futures,csv,hashlib,itertools,json,math,os,platform,re,secrets,sqlite3,sys,time
from datetime import datetime,timezone
from pathlib import Path
from statistics import mean,median,stdev
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

METRICS=['evidence_support','mechanistic_specificity','novelty','plausibility','relevance']
LABELS=['Evidence','Mechanism','Novelty','Plausibility','Relevance']
DIMS=METRICS+['overall']
CONDITIONS=['C0','C1','C2','C3','C4']
SYSTEMS=['direct','cosci','robin','sakana']
COLORS=['#426886','#458e8a','#9c8268','#887ca3','#638462']
READS={}
ISSUES=[]

def canonical(v):
    return json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()

def digest(v):
    return hashlib.sha256(canonical(v)).hexdigest()

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def read(p):
    p=Path(p)
    raw=p.read_bytes()
    READS[str(p)]=hashlib.sha256(raw).hexdigest()
    return json.loads(raw)

def write(p,v):
    Path(p).write_bytes(canonical(v)+b'\n')

def csvwrite(p,rows,fields=None):
    rows=list(rows)
    fields=fields or list(dict.fromkeys(k for r in rows for k in r))
    with Path(p).open('w',newline='') as f:
        w=csv.DictWriter(f,fields)
        w.writeheader()
        w.writerows(rows)

def csvread(p):
    p=Path(p)
    raw=p.read_bytes()
    READS[str(p)]=hashlib.sha256(raw).hexdigest()
    return list(csv.DictReader(raw.decode().splitlines()))

def numeric(v):
    if v in ('',None):
        return None
    n=float(v)
    if not math.isfinite(n):
        raise ValueError('NONFINITE_NUMBER')
    return n

def issue(text):
    ISSUES.append(text)
    print('NOTE:',text,flush=True)

def extend(ratings):
    if set(ratings)!=set(METRICS):
        raise ValueError('RUBRIC_DIMENSIONS_CHANGED')
    if any(v is not None and (type(v) is not int or not 1<=v<=5) for v in ratings.values()):
        raise ValueError('INVALID_RATING')
    overall=mean(ratings.values()) if all(v is not None for v in ratings.values()) else None
    return dict(ratings,overall=overall)

def alpha(units):
    paired=[u for u in units if len(u)>=2]
    counts=collections.Counter(x for u in paired for x in u)
    if not paired:
        return None,'no_paired_items'
    if len(counts)<2:
        return None,'constant_ratings'
    cats=sorted(counts)
    n=sum(counts.values())
    def dist(a,b):
        if a==b:
            return 0
        return (
            sum(counts[c] for c in cats if min(a,b)<=c<=max(a,b))
            -(counts[a]+counts[b])/2
        )**2
    observed=sum(
        sum(dist(a,b) for i,a in enumerate(u) for j,b in enumerate(u) if i!=j)
        /(len(u)-1) for u in paired
    )
    expected=sum(counts[a]*counts[b]*dist(a,b) for a in cats for b in cats)
    return 1-observed*(n-1)/expected,'computed'

def ranks(values):
    order=sorted(range(len(values)),key=values.__getitem__)
    out=[None]*len(values)
    i=0
    while i<len(order):
        j=i+1
        while j<len(order) and values[order[j]]==values[order[i]]:
            j+=1
        for k in order[i:j]:
            out[k]=(i+j+1)/2
        i=j
    return out

def rho(pairs):
    if len(pairs)<3:
        return None,'fewer_than_three_matched_items'
    x,y=map(ranks,zip(*pairs))
    a,b=mean(x),mean(y)
    xx=sum((v-a)**2 for v in x)
    yy=sum((v-b)**2 for v in y)
    if not xx or not yy:
        return None,'constant_ratings'
    return sum((u-a)*(v-b) for u,v in zip(x,y))/math.sqrt(xx*yy),'computed'

def stat(values):
    return dict(
        n=len(values),
        mean=mean(values) if values else None,
        median=median(values) if values else None,
        sd=stdev(values) if len(values)>1 else None,
    )

def figure(out,name,fig):
    fig.tight_layout()
    for suffix in ('pdf','png'):
        fig.savefig(out/(name+'.'+suffix),dpi=300,bbox_inches='tight',facecolor='white')
    plt.close(fig)
    print('FIGURE:',name,flush=True)

def snapshot(dbpath,out):
    print('Reading submitted reviews in one read-only transaction...',flush=True)
    db=sqlite3.connect(Path(dbpath).resolve().as_uri()+'?mode=ro',uri=True,timeout=30)
    db.row_factory=sqlite3.Row
    try:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        items=[dict(r) for r in db.execute('SELECT * FROM items ORDER BY id')]
        claims=[dict(r) for r in db.execute(
            "SELECT id,item,reviewer,payload,payload_sha,rubric_snapshot,submitted_at "
            "FROM claims WHERE state='submitted' ORDER BY submitted_at,id"
        )]
        states=dict(db.execute('SELECT state,COUNT(*) FROM claims GROUP BY state'))
        drafts=dict(db.execute(
            "SELECT state,COUNT(*) FROM claims "
            "WHERE draft IS NOT NULL AND draft!='' GROUP BY state"
        ))
    finally:
        db.close()

    if len(items)!=25 or {r['rubric'] for r in items}!={'naacl-demo-v4'}:
        raise ValueError('EXPECTED_25_V4_ITEMS')
    if (
        len({(r['problem'],r['condition']) for r in items})!=25
        or {r['condition'] for r in items}!=set(CONDITIONS)
    ):
        raise ValueError('STUDY_CELLS_CHANGED')

    lookup={r['id']:r for r in items}
    # V153_PRIMARY_FIRST_TWO: selection only; the production database stays read-only.
    all_claims = claims
    for c in all_claims:
        if c['item'] not in lookup or c['reviewer'] in (None, ''):
            raise ValueError('UNKNOWN_REVIEW_ITEM_OR_HUMAN')
        try:
            timestamp = float(c['submitted_at'])
        except (TypeError, ValueError):
            raise ValueError('MISSING_OR_INVALID_SUBMISSION_TIMESTAMP') from None
        if isinstance(c['submitted_at'], bool) or not math.isfinite(timestamp) or timestamp <= 0:
            raise ValueError('MISSING_OR_INVALID_SUBMISSION_TIMESTAMP')
    ordered = sorted(all_claims, key=lambda c: (float(c['submitted_at']), str(c['id'])))
    claims = []
    picked = collections.defaultdict(list)
    seen_submissions = set()
    selection_audit = []
    for c in ordered:
        key = (c['item'], c['reviewer'])
        if key in seen_submissions:
            reason = 'later_submission_from_same_human'
        elif len(picked[c['item']]) >= 2:
            reason = 'after_first_two_distinct_humans'
        else:
            reason = 'primary'
            picked[c['item']].append(c)
            claims.append(c)
        seen_submissions.add(key)
        selection_audit.append(dict(
            claim_id=c['id'], item_id=c['item'], submitted_at=c['submitted_at'],
            reviewer=hashlib.sha256(str(c['reviewer']).encode()).hexdigest()[:16],
            payload_sha=c['payload_sha'], selected=reason == 'primary', reason=reason,
        ))
    incomplete = [dict(item_id=i, problem=lookup[i]['problem'],
                       condition=lookup[i]['condition'], selected=len(picked[i]))
                  for i in lookup if len(picked[i]) != 2]
    if incomplete:
        raise ValueError('PRIMARY_COHORT_INCOMPLETE: ' + json.dumps(incomplete, sort_keys=True))
    if len(claims) != 50:
        raise ValueError('EXPECTED_50_PRIMARY_HUMAN_REVIEWS')
    humans=collections.defaultdict(list)
    seen=set()
    private=[]
    for c in claims:
        payload=json.loads(c['payload'])
        if digest(payload)!=c['payload_sha']:
            raise ValueError('HUMAN_PAYLOAD_HASH_MISMATCH')
        if (c.get('rubric_snapshot') or lookup[c['item']]['rubric'])!='naacl-demo-v4':
            raise ValueError('MIXED_HUMAN_RUBRICS')
        key=c['item'],c['reviewer']
        if key in seen:
            raise ValueError('DUPLICATE_REVIEWER_ITEM')
        seen.add(key)
        ratings=extend(payload['ratings'])
        for metric in METRICS:
            if ratings[metric] is not None and payload.get('cannot_assess',{}).get(metric):
                raise ValueError('ABSTENTION_CONFLICT')
        humans[c['item']].append(ratings)
        private.append(dict(
            claim_id=c['id'],submitted_at=c['submitted_at'],
            item_id=c['item'],
            reviewer=hashlib.sha256(str(c['reviewer']).encode()).hexdigest()[:16],
            payload_sha=c['payload_sha'],
            ratings=ratings,
        ))
    if any(len(v)>2 for v in humans.values()):
        raise ValueError('MORE_THAN_TWO_REVIEWERS_ON_ITEM')

    write(out/'humans.private.json',private)
    write(out/'items.private.json',items)
    report=dict(
        snapshot_utc=datetime.now(timezone.utc).isoformat(),
        submitted=len(claims),target=50,
        total_submissions=len(all_claims),
        additional_submissions=len(all_claims)-len(claims),
        selection_policy='Earliest two submitted reviews from distinct Humans per hypothesis; preserve abstentions.',
        selection_order=['submitted_at ascending', 'claim ID ascending for exact timestamp ties'],
        selection_audit=selection_audit,
        selection_sha256=digest(selection_audit),
        paired_items=sum(len(v)==2 for v in humans.values()),
        claim_states=states,draft_copy_counts=drafts,
        database_open_mode='ro; query_only; transaction snapshot',
        payload_hashes=[c['payload_sha'] for c in claims],
    )
    write(out/'human-snapshot.json',report)
    print('HUMANS:',len(claims),'/50; PAIRED ITEMS:',report['paired_items'],flush=True)
    return lookup,humans,report

def judge_rows(base,lookup):
    config=read(base/'config.json')
    key=read(base/'open-key.private.json')
    inputs=read(base/'open-inputs.json')
    for name in ('open-key.private.json','open-inputs.json'):
        if sha(base/name)!=config['pins'][name]:
            raise ValueError('FROZEN_STUDY_FILE_CHANGED: '+name)

    result={}
    versions={}
    base_sha=sha(base/'config.json')
    for judge,folder in [('Gemini',base/'gemini-study-v131'),('Qwen',base/'scores')]:
        print('Reading 25 frozen '+judge+' judgments...',flush=True)
        scores={}
        models=set()
        if judge=='Gemini':
            gc=read(folder/'config.json')
            if (
                gc['cohort_sha']!=sha(base/'open-inputs.json')
                or gc['base_config_sha']!=base_sha
            ):
                raise ValueError('GEMINI_COHORT_CHANGED')
            config_sha=sha(folder/'config.json')
        else:
            config_sha=base_sha

        for item in inputs:
            path=folder/item['id']/'score.json'
            if not path.is_file():
                continue
            value=read(path)
            if (
                value['input_sha']!=item['input_sha']
                or digest(item['messages'])!=item['input_sha']
                or value['config_sha']!=config_sha
            ):
                raise ValueError('JUDGE_SCORE_BINDING_CHANGED')
            k=key[item['id']]
            live=lookup[k['item_id']]
            if (k['problem'],k['condition'])!=(live['problem'],live['condition']):
                raise ValueError('JUDGE_CELL_CHANGED')

            bound=False
            for frozen_name,live_name in [
                ('display_sha256','display_sha'),('display_sha','display_sha')
            ]:
                if k.get(frozen_name):
                    if k[frozen_name]!=live.get(live_name):
                        raise ValueError('REVIEWED_DISPLAY_VERSION_CHANGED')
                    bound=True
            if not bound:
                body=json.loads(item['messages'][1]['content'])
                output=json.loads(live['output'])
                def contains(obj,wanted):
                    if obj==wanted:
                        return True
                    if isinstance(obj,dict):
                        return any(contains(v,wanted) for v in obj.values())
                    if isinstance(obj,list):
                        return any(contains(v,wanted) for v in obj)
                    return False
                if not all(contains(body,output[n]) for n in (
                    'research_question','hypothesis','sources'
                )):
                    raise ValueError('JUDGE_EXACT_OUTPUT_BINDING_UNPROVEN')

            ratings=extend(value['value']['ratings'])
            raw_text=re.sub(r'^```(?:json)?\s*','',value['raw_text'].strip())
            raw_text=re.sub(r'\s*```$','',raw_text)
            if json.loads(raw_text)!=value['value']:
                raise ValueError('JUDGE_SAVED_VALUE_CHANGED')
            scores[k['item_id']]=ratings
            models.add(value.get('model_version') or 'Qwen3-32B')
        result[judge]=scores
        versions[judge]=sorted(models)
    return result,versions

def analyze_study(out,lookup,humans,judges,primary):
    source={
        'Human':{
            i:{
                metric:mean(v) if v else None
                for metric in DIMS
                for v in [[r[metric] for r in humans[i] if r[metric] is not None]]
            } for i in lookup
        },
        **judges,
    }
    item_rows=[
        dict(
            source=s,item_id=i,problem=lookup[i]['problem'],
            condition=lookup[i]['condition'],dimension=metric,
            rating=ratings[metric],
            assessable_humans=sum(r[metric] is not None for r in humans[i]),
        )
        for s,data in source.items()
        for i,ratings in data.items()
        for metric in DIMS
    ]
    csvwrite(out/'item-ratings.csv',item_rows)

    aggregates=[]
    for s,data in source.items():
        for condition in CONDITIONS:
            for metric in DIMS:
                values=[
                    r[metric] for i,r in data.items()
                    if lookup[i]['condition']==condition and r[metric] is not None
                ]
                aggregates.append(dict(
                    source=s,condition=condition,dimension=metric,**stat(values)
                ))
    csvwrite(out/'condition-summary.csv',aggregates)

    agreements=[]
    for metric in METRICS:
        units=[[r[metric] for r in humans[i] if r[metric] is not None] for i in lookup]
        paired=[u for u in units if len(u)>=2]
        a,status=alpha(units)
        differences=[abs(u[0]-u[1]) for u in paired]
        agreements.append(dict(
            dimension=metric,paired_items=len(paired),ordinal_alpha=a,status=status,
            exact_fraction=mean(d==0 for d in differences) if differences else None,
            within_one_fraction=mean(d<=1 for d in differences) if differences else None,
            mean_absolute_difference=mean(differences) if differences else None,
        ))
    csvwrite(out/'human-agreement.csv',agreements)

    correlations=[]
    for name,data in judges.items():
        for minimum,label in [(2,'primary_two_humans'),(1,'sensitivity_one_or_more')]:
            for metric in DIMS:
                pairs=[]
                for i,ratings in data.items():
                    values=[r[metric] for r in humans[i] if r[metric] is not None]
                    if len(values)>=minimum and ratings[metric] is not None:
                        pairs.append((mean(values),ratings[metric]))
                r,status=rho(pairs)
                correlations.append(dict(
                    judge=name,analysis=label,dimension=metric,n_items=len(pairs),
                    spearman=r,status=status,
                    mae=mean(abs(a-b) for a,b in pairs) if pairs else None,
                ))
    csvwrite(out/'human-llm-correlations.csv',correlations)

    differences=[]
    problems=sorted({r['problem'] for r in lookup.values()})
    cells={(r['problem'],r['condition']):i for i,r in lookup.items()}
    for s,data in source.items():
        for left,right in itertools.combinations(CONDITIONS,2):
            for metric in DIMS:
                for problem in problems:
                    a=data.get(cells[problem,left],{}).get(metric)
                    b=data.get(cells[problem,right],{}).get(metric)
                    if a is not None and b is not None:
                        differences.append(dict(
                            source=s,problem=problem,left=left,right=right,
                            dimension=metric,difference=b-a,
                        ))
    csvwrite(out/'within-problem-differences.csv',differences)
    summaries=[]
    for s in source:
        for left,right in itertools.combinations(CONDITIONS,2):
            for metric in DIMS:
                values=[
                    r['difference'] for r in differences
                    if (r['source'],r['left'],r['right'],r['dimension'])
                    ==(s,left,right,metric)
                ]
                summaries.append(dict(
                    source=s,left=left,right=right,dimension=metric,**stat(values)
                ))
    csvwrite(out/'condition-difference-summary.csv',summaries)

    fmt=lambda v:'--' if v is None else f'{v:.2f}'
    lines=[
        r'\begin{table*}[t]',r'\centering',r'\small',
        r'\begin{tabular}{lrrrrrr}',r'\toprule',
        r'\textbf{Config.} & \textbf{Evidence} & \textbf{Mechanism} & \textbf{Novelty} & \textbf{Plausibility} & \textbf{Relevance} & \textbf{Overall} \\',
        r'\midrule',
    ]
    for condition in CONDITIONS:
        values=[
            next(r['mean'] for r in aggregates if (
                r['source'],r['condition'],r['dimension']
            )==('Human',condition,metric)) for metric in DIMS
        ]
        lines.append(condition+' & '+' & '.join(map(fmt,values))+r' \\')
    lines += [
        r'\midrule',
        r'Agreement ($\alpha$) & '
        +' & '.join(fmt(r['ordinal_alpha']) for r in agreements)+r' & -- \\',
    ]
    selected=[
        next(r for r in correlations if (
            r['judge'],r['analysis'],r['dimension']
        )==(primary,'primary_two_humans',metric)) for metric in DIMS
    ]
    lines += [
        r'Human--LLM ($\rho$) & '
        +' & '.join(fmt(r['spearman']) for r in selected)+r' \\',
        r'\bottomrule',r'\end{tabular}',
        r'\caption{Human ratings (1--5), using the first two submissions from distinct reviewers per hypothesis. Each hypothesis is averaged across assessable reviewers, then each available problem receives equal weight within a condition. Overall is the mean of all five dimensions within a complete review, then averaged by hypothesis and problem. Ordinal Krippendorff\textquotesingle s $\alpha$ uses hypotheses with at least two assessable ratings, separately per dimension; no ordinal $\alpha$ is assigned to the composite. Spearman\textquotesingle s $\rho$ compares the mean of two assessable human ratings with one '
        +primary+
        r' judgment on the same hypothesis. Dashes denote undefined or unavailable estimates. Coverage and matched sample sizes accompany this table in the analysis exports.}',
        r'\label{tab:expert_results}',r'\end{table*}',
    ]
    counts=[r['n'] for r in aggregates if r['source']=='Human']
    coverage_note=(
        'Submitted reviews: '+str(sum(len(v) for v in humans.values()))+'/50; '
        'cell coverage: '+str(min(counts))+'--'+str(max(counts))+' problems. '
        'Paired-item counts for the five dimensions: '
        +', '.join(str(r['paired_items']) for r in agreements)
        +'. Human--LLM matched-item counts in column order: '
        +', '.join(str(r['n_items']) for r in selected)+'.'
    )
    lines=[
        line.replace(
            'Coverage and matched sample sizes accompany this table in the analysis exports.',
            coverage_note,
        ) for line in lines
    ]
    (out/'expert_results.tex').write_text('\n'.join(lines)+'\n')
    markdown=[
        'Human ratings: item means, then equal weight per available problem. '
        'Overall requires all five dimensions within a reviewer.',
        '',
        '| Condition | Evidence | Mechanism | Novelty | Plausibility | Relevance | Overall |',
        '|---|---:|---:|---:|---:|---:|---:|',
    ]
    for condition in CONDITIONS:
        values=[
            next(r['mean'] for r in aggregates if (
                r['source'],r['condition'],r['dimension']
            )==('Human',condition,metric)) for metric in DIMS
        ]
        markdown.append('| '+condition+' | '+' | '.join(map(fmt,values))+' |')
    markdown += [
        '',coverage_note,'','Primary human–LLM judge: '+primary+
        '. Undefined statistics remain unavailable; no p-values are reported.',
    ]
    (out/'expert-results.md').write_text('\n'.join(markdown)+'\n')
    (out/'table-coverage.txt').write_text(
        '\n'.join(
            condition+': '+', '.join(
                metric+' n='+str(next(r['n'] for r in aggregates if (
                    r['source'],r['condition'],r['dimension']
                )==('Human',condition,metric))) for metric in DIMS
            ) for condition in CONDITIONS
        )+'\nPrimary human–LLM matched items: '
        +', '.join(r['dimension']+' n='+str(r['n_items']) for r in selected)+'\n'
    )

    fig,axes=plt.subplots(1,5,figsize=(7.4,2.8),sharey=True)
    for ax,metric,title in zip(axes,METRICS,LABELS):
        for j,(s,color) in enumerate(zip(source,COLORS)):
            rows=[
                next(r for r in aggregates if (
                    r['source'],r['condition'],r['dimension']
                )==(s,condition,metric)) for condition in CONDITIONS
            ]
            x=np.arange(5)+(j-(len(source)-1)/2)*.15
            ax.errorbar(
                x,[r['mean'] if r['mean'] is not None else np.nan for r in rows],
                yerr=[r['sd'] or 0 for r in rows],fmt='o',ms=4,capsize=2,
                color=color,label=s,
            )
        ax.set(xticks=range(5),xticklabels=CONDITIONS,ylim=(.7,5.3),title=title)
        ax.grid(axis='y',alpha=.18)
    axes[0].set_ylabel('Rating (mean ± SD)')
    axes[-1].legend(frameon=False,fontsize=7)
    figure(out,'study-dimension-ratings',fig)

    fig,axes=plt.subplots(1,2,figsize=(9,3.4))
    axes[0].barh(
        LABELS,[r['ordinal_alpha'] if r['ordinal_alpha'] is not None else np.nan
                for r in agreements],color=COLORS[0],
    )
    axes[0].axvline(0,color='gray',lw=.8)
    axes[0].set(
        xlim=(min([-1]+[
            r['ordinal_alpha']-.1 for r in agreements
            if r['ordinal_alpha'] is not None
        ]),1),
        xlabel='Ordinal Krippendorff’s α',
    )
    for j,label in enumerate(LABELS):
        axes[0].text(
            .98,j,'n='+str(agreements[j]['paired_items']),
            ha='right',va='center',
            transform=axes[0].get_yaxis_transform(),fontsize=8,
        )
    for name,color in zip(judges,COLORS[1:]):
        values=[
            next(r for r in correlations if (
                r['judge'],r['analysis'],r['dimension']
            )==(name,'primary_two_humans',metric)) for metric in METRICS
        ]
        axes[1].plot(
            [r['spearman'] if r['spearman'] is not None else np.nan for r in values],
            range(5),'o',label=name,color=color,
        )
    axes[1].set(
        yticks=range(5),yticklabels=LABELS,xlim=(-1.05,1.05),
        xlabel='Human–LLM Spearman’s ρ',
    )
    axes[1].axvline(0,color='gray',lw=.8)
    axes[1].legend(frameon=False)
    figure(out,'study-agreement',fig)

    for s in source:
        fig,axes=plt.subplots(1,5,figsize=(7.4,2.6),sharey=True)
        for ax,metric,title in zip(axes,METRICS,LABELS):
            for problem in problems:
                values=[
                    next((
                        r['difference'] for r in differences if (
                            r['source'],r['problem'],r['left'],r['right'],r['dimension']
                        )==(s,problem,'C0',condition,metric)
                    ),np.nan) for condition in CONDITIONS[1:]
                ]
                ax.plot(range(4),values,'o-',alpha=.55,lw=.8,ms=3)
            ax.axhline(0,color='gray',lw=.8)
            ax.set(
                xticks=range(4),xticklabels=CONDITIONS[1:],
                title=title,ylim=(-4.2,4.2),
            )
        axes[0].set_ylabel(s+' rating difference from C0')
        figure(out,'study-differences-'+s.lower(),fig)
    return source

def automatic_study_cost(lookup,study_root):
    report=Path(study_root)/'analysis/condition_synthesis_resources.csv'
    publication=Path(study_root)/'MERIT_25_hypotheses_mp25.json'
    if not report.is_file() or not publication.is_file():
        return []
    rows=csvread(report)
    published=read(publication)
    source_sha=READS[str(report)]
    if rows and not any(k in rows[0] for k in (
        'unknown_usage_attempts','token_counts_complete','usage_complete'
    )):
        issue(
            'Study cost CSV lacks completeness flags: reported community-token '
            'sums are shown conservatively as lower bounds.'
        )

    def contains(obj,wanted):
        if obj==wanted:
            return True
        if isinstance(obj,dict):
            return any(contains(v,wanted) for v in obj.values())
        if isinstance(obj,list):
            return any(contains(v,wanted) for v in obj)
        return False

    def objects(obj):
        if isinstance(obj,dict):
            yield obj
            for value in obj.values():
                yield from objects(value)
        elif isinstance(obj,list):
            for value in obj:
                yield from objects(value)

    normalized=[]
    for i,r in lookup.items():
        output=json.loads(r['output'])
        matches=[
            p for p in objects(published)
            if (p.get('condition') or p.get('configuration') or p.get('config'))
            ==r['condition']
            and all(contains(p,output[n]) for n in (
                'research_question','hypothesis','sources'
            ))
        ]
        if len(matches)!=1:
            issue('Study cost join withheld for '+i+': publication output binding not unique.')
            continue
        cells=[
            row for row in rows
            if (row.get('problem') or row.get('problem_id') or row.get('case'))
            ==r['problem']
            and (row.get('condition') or row.get('configuration') or row.get('config'))
            ==r['condition']
        ]
        if len(cells)!=1:
            issue('Study resource columns/cells need mapping: '+repr(list(rows[0])))
            return []
        row=cells[0]
        total=numeric(row.get('total_tokens'))
        known=numeric(row.get('known_total_tokens'))
        if total is None and known is None:
            issue('No recorded study token count for '+i)
            continue
        unknown=numeric(row.get('unknown_usage_attempts'))
        flag=row.get('token_counts_complete',row.get('usage_complete'))
        complete=(
            str(flag).lower()=='true' if flag is not None
            else total is not None and unknown==0
        )
        if unknown is not None and unknown>0:
            complete=False
        normalized.append(dict(
            item_id=i,display_sha256=r.get('display_sha'),
            total_tokens=total if total is not None else known,
            tokens_complete=complete,cost_scope='community_only',
            source_path=str(report),source_sha256=source_sha,
        ))
    return normalized

def study_cost(out,lookup,source,costpath,study_root,frozen=None):
    fields=[
        'item_id','display_sha256','total_tokens','tokens_complete',
        'cost_scope','source_path','source_sha256',
    ]
    csvwrite(
        out/'study-costs-template.csv',
        [dict(
            item_id=i,display_sha256=r.get('display_sha'),total_tokens='',
            cost_scope='',source_path='',source_sha256='',
        ) for i,r in lookup.items()],
        fields,
    )
    write(
        out/'study-cost-source-inventory.json',
        [dict(
            item_id=i,problem=r['problem'],condition=r['condition'],
            output_top_level_keys=sorted(json.loads(r['output'])),
        ) for i,r in lookup.items()],
    )
    if frozen:
        path=Path(frozen)/'study-costs.csv'
        costrows=csvread(path) if path.is_file() else []
    else:
        costrows=(
            csvread(costpath) if costpath and Path(costpath).is_file()
            else automatic_study_cost(lookup,study_root)
        )
    if not costrows:
        issue(
            'C0–C4 cost figure withheld: exact output/cost binding unavailable; '
            'inspect study-cost-source-inventory.json and use study-costs-template.csv.'
        )
        return

    csvwrite(out/'study-costs.csv',costrows)
    costs={}
    pins={}
    scopes=set()
    for row in costrows:
        if row.get('total_tokens','')=='':
            continue
        i=row['item_id']
        r=lookup[i]
        if i in costs:
            raise ValueError('DUPLICATE_STUDY_COST')
        if row['display_sha256']!=r.get('display_sha'):
            raise ValueError('COST_OUTPUT_VERSION_CHANGED')
        path=Path(row['source_path'])
        if not path.is_absolute() or not row['source_sha256']:
            raise ValueError('COST_PROVENANCE_REQUIRED')
        if str(path) not in pins:
            if frozen:
                pins[str(path)]=read(
                    Path(frozen)/'manifest.json'
                )['input_hashes'][str(path)]
            else:
                pins[str(path)]=sha(path)
            READS[str(path)]=pins[str(path)]
        if pins[str(path)]!=row['source_sha256']:
            raise ValueError('COST_SOURCE_CHANGED')
        n=numeric(row['total_tokens'])
        if n<0 or n!=int(n):
            raise ValueError('INVALID_TOKEN_COUNT')
        if row['cost_scope'] not in ('end_to_end_per_condition','community_only'):
            raise ValueError('UNDECLARED_COST_SCOPE')
        costs[i]=(n,str(row.get('tokens_complete')).lower()=='true')
        scopes.add(row['cost_scope'])
    if len(scopes)!=1:
        raise ValueError('MIXED_STUDY_COST_SCOPES')

    community=next(iter(scopes))=='community_only'
    cells={(r['problem'],r['condition']):i for i,r in lookup.items()}
    points=[]
    for s,data in source.items():
        problems=[
            p for p in sorted({r['problem'] for r in lookup.values()})
            if all(
                cells[p,c] in costs
                and data.get(cells[p,c],{}).get('overall') is not None
                for c in CONDITIONS
            ) and (community or costs[cells[p,'C0']][1])
        ]
        if not problems:
            issue('No complete matched problem cohort for '+s+' quality–cost plot.')
            continue
        fig,ax=plt.subplots(figsize=(6,4))
        for condition,color in zip(CONDITIONS,COLORS):
            x=[
                costs[cells[p,condition]][0]
                -(0 if community else costs[cells[p,'C0']][0])
                for p in problems
            ]
            y=[data[cells[p,condition]]['overall'] for p in problems]
            complete=all(costs[cells[p,condition]][1] for p in problems)
            ax.errorbar(
                mean(x),mean(y),
                xerr=stdev(x) if len(x)>1 and complete else 0,
                yerr=stdev(y) if len(y)>1 else 0,
                fmt='o',ms=8,capsize=3,color=color,
                mfc=color if complete else 'white',
            )
            ax.annotate(
                condition+(' (cost ≥)' if not complete else ''),
                (mean(x),mean(y)),xytext=(5,7),textcoords='offset points',
            )
            points.append(dict(
                source=s,condition=condition,n_problems=len(problems),
                incremental_tokens_mean=mean(x),rating_mean=mean(y),
                tokens_sd=stdev(x) if len(x)>1 and complete else None,
                rating_sd=stdev(y) if len(y)>1 else None,
                cost_scope=next(iter(scopes)),
                reference='shared_native_generation' if community else 'C0',
                token_cost_complete=complete,
            ))
        ax.set(
            xlabel=(
                'Incremental community tokens beyond shared generation'
                if community else 'Additional recorded tokens relative to C0'
            ),
            ylabel=s+' overall rating (1–5)',ylim=(.7,5.3),
            title=f'Matched problems: n={len(problems)}; bars show SD',
        )
        ax.grid(alpha=.18)
        if community and all(
            costs[cells[p,c]][0]>0 for p in problems for c in CONDITIONS
        ):
            ax.set_xscale('log')
        figure(out,'study-quality-cost-'+s.lower(),fig)
    csvwrite(out/'study-quality-cost-points.csv',points)

def rb_joined(out,base,resource,cache,refresh,expected):
    print('Loading RB generation scores; frozen cache reused after first export...',flush=True)
    config=read(base/'config.json')
    inputs=read(base/'rb-inputs.json')
    config_sha=sha(base/'config.json')
    cohort=sha(base/'rb-inputs.json')
    if cohort!=config['pins']['rb-inputs.json']:
        raise ValueError('RB_INPUTS_CHANGED')
    if len(inputs)!=expected*4:
        raise ValueError('RB_COHORT_SIZE_CHANGED')

    signature=dict(configuration_sha=config_sha,cohort_sha=cohort)
    cache.mkdir(parents=True,exist_ok=True)
    path=cache/'rb-accepted-scores.json'
    if path.is_file() and not refresh:
        saved=read(path)
        if saved['signature']!=signature:
            raise ValueError('RB_CACHE_BINDING_CHANGED; use --refresh-rb')
        scores=saved['rows']
    else:
        def one(item):
            score_path=base/'scores'/item['id']/'score.json'
            raw=score_path.read_bytes()
            value=json.loads(raw)
            if (
                value['input_sha']!=item['input_sha']
                or value['config_sha']!=config_sha
            ):
                raise ValueError('RB_SCORE_BINDING_CHANGED')
            score=value['value']
            if (
                type(score) not in (int,float)
                or not math.isfinite(score) or not 0<=score<=5
            ):
                raise ValueError('INVALID_RB_SCORE')
            return dict(
                id=item['id'],system=item['system'],
                benchmark_index=int(item['benchmark_index']),
                sample_id=item['sample_id'],score=score,
                score_sha256=hashlib.sha256(raw).hexdigest(),
            )

        scores=[]
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            futures=[pool.submit(one,item) for item in inputs]
            for future in concurrent.futures.as_completed(futures):
                scores.append(future.result())
                if len(scores)%256==0:
                    print('RB_SCORE_EXPORT:',len(scores),'/',len(inputs),flush=True)
        scores.sort(key=lambda r:r['id'])
        temporary=path.with_suffix('.tmp')
        write(temporary,dict(signature=signature,rows=scores))
        os.replace(temporary,path)

    READS[str(path)]=sha(path)
    if len(scores)!=expected*4 or len({r['id'] for r in scores})!=len(scores):
        raise ValueError('RB_SCORE_COVERAGE_CHANGED')

    resources={}
    for row in csvread(Path(resource)/'native-selected.csv'):
        key=int(row['benchmark_index']),row['system']
        if key in resources:
            raise ValueError('DUPLICATE_SELECTED_NATIVE_RESOURCE')
        resources[key]=row

    joined=[]
    for score in scores:
        row=resources.get((score['benchmark_index'],score['system']))
        if row is None:
            raise ValueError('MISSING_NATIVE_RESOURCE')
        if row.get('sample_id') and row['sample_id']!=score['sample_id']:
            raise ValueError('RESOURCE_SAMPLE_ID_DIFFERS')
        complete=str(row['token_counts_complete']).lower()=='true'
        seconds=numeric(row['wall_seconds'])
        joined.append(dict(
            score,score=float(score['score']),
            total_tokens=numeric(row['total_tokens']) if complete else None,
            wall_minutes=seconds/60 if seconds is not None else None,
        ))
    return joined

def rb_generation(out,base,resource,cache,refresh,expected,frozen=None):
    if frozen:
        joined=csvread(Path(frozen)/'rb-generation-per-question.csv')
        for row in joined:
            row['benchmark_index']=int(row['benchmark_index'])
            for name in ('score','total_tokens','wall_minutes'):
                row[name]=numeric(row[name])
    else:
        joined=rb_joined(out,base,resource,cache,refresh,expected)
    csvwrite(out/'rb-generation-per-question.csv',joined)

    summaries=[]
    for system in SYSTEMS:
        selected=[r for r in joined if r['system']==system]
        if len(selected)!=expected:
            raise ValueError('RB_SYSTEM_COVERAGE_CHANGED')
        for metric in ('score','total_tokens','wall_minutes'):
            summaries.append(dict(
                system=system,metric=metric,
                **stat([r[metric] for r in selected if r[metric] is not None]),
            ))
    csvwrite(out/'rb-generation-summary.csv',summaries)

    work=Path(resource).parent.parent/'worklist.csv'
    workrows=csvread(work) if not frozen and work.is_file() else []
    if frozen:
        clusters={
            int(r['benchmark_index']):r['cluster_id']
            for r in csvread(Path(frozen)/'rb-clusters.csv')
        }
    else:
        clusters={
            int(r['index']):r.get('target_doi') or r['sample_id']
            for r in workrows
        }
    if not clusters:
        issue('RB cluster bootstrap uses sample IDs: worklist.csv unavailable.')
    lookup={(r['benchmark_index'],r['system']):r for r in joined}
    indices=sorted({r['benchmark_index'] for r in joined})
    groups=collections.defaultdict(list)
    for index in indices:
        groups[clusters.get(index,lookup[index,'direct']['sample_id'])].append(index)
    csvwrite(out/'rb-clusters.csv',[
        dict(
            benchmark_index=index,
            cluster_id=clusters.get(index,lookup[index,'direct']['sample_id']),
        ) for index in indices
    ])

    sums=np.array([
        [sum(lookup[index,system]['score'] for index in ids) for system in SYSTEMS]
        for ids in groups.values()
    ])
    counts=np.array([len(ids) for ids in groups.values()])
    rng=np.random.default_rng(143)
    boot=np.array([
        sums[ix].sum(axis=0)/counts[ix].sum()
        for ix in rng.integers(0,len(groups),size=(2000,len(groups)))
    ])
    effects=[]
    for a,b in itertools.combinations(range(4),2):
        differences=[
            lookup[index,SYSTEMS[b]]['score']-lookup[index,SYSTEMS[a]]['score']
            for index in indices
        ]
        lo,hi=np.quantile(boot[:,b]-boot[:,a],[.025,.975])
        effects.append(dict(
            left=SYSTEMS[a],right=SYSTEMS[b],n_questions=len(indices),
            n_clusters=len(groups),mean_right_minus_left=mean(differences),
            median_right_minus_left=median(differences),
            cluster_bootstrap_low=float(lo),cluster_bootstrap_high=float(hi),
        ))
    csvwrite(out/'rb-generation-paired-differences.csv',effects)

    fig,axes=plt.subplots(1,2,figsize=(9,3.8))
    for j,system in enumerate(SYSTEMS):
        for ax,metric,label in zip(
            axes,['total_tokens','wall_minutes'],
            ['Mean generation tokens per question','Mean native runtime (minutes)'],
        ):
            rows=[r for r in joined if r['system']==system and r[metric] is not None]
            x=mean(r[metric] for r in rows)
            y=mean(r['score'] for r in rows)
            errors=None
            if len(rows)==expected:
                lo,hi=np.quantile(boot[:,j],[.025,.975])
                errors=[[max(0,y-lo)],[max(0,hi-y)]]
            ax.errorbar(x,y,yerr=errors,fmt='o',ms=7,capsize=3,color=COLORS[j])
            ax.annotate(system,(x,y),xytext=(5,7),textcoords='offset points')
            ax.set(xlabel=label,ylabel='Qwen reference-match score (0–5)',ylim=(0,5))
            ax.grid(alpha=.18)
    if all(r['total_tokens'] is not None and r['total_tokens']>0 for r in joined):
        axes[0].set_xscale('log')
    figure(out,'rb-generation-quality-cost',fig)

    fig,axes=plt.subplots(1,2,figsize=(8,3.5))
    for ax,metric,label in zip(
        axes,['total_tokens','wall_minutes'],
        ['Generation tokens per question','Native runtime (minutes)'],
    ):
        values=[
            [r[metric] for r in joined if r['system']==system and r[metric] is not None]
            for system in SYSTEMS
        ]
        ax.boxplot(values,tick_labels=SYSTEMS,showfliers=False,whis=(5,95))
        ax.set_ylabel(label)
        ax.grid(axis='y',alpha=.18)
        if all(v and min(v)>0 for v in values):
            ax.set_yscale('log')
    figure(out,'rb-generation-resources',fig)
    return summaries

def rb_subtasks(out,root,baseline,resource,judge,frozen=None):
    if frozen:
        root=baseline=resource=judge=Path(frozen)
    rows=[]
    selection_sizes=[]
    for method,path in [
        ('BM25',Path(baseline)/'bm25-official-scores.json'),
        ('Framework',Path(root)/'framework-official-scores.json'),
    ]:
        if not path.is_file():
            issue('Awaiting completed controller summary: '+str(path))
            continue
        report=read(path)
        write(out/path.name,report)
        for stage,values in report['summary'].items():
            for label,value in values.items():
                rows.append(dict(
                    method=method,round=stage,label=label,selection_ratio=value
                ))
        predictions=(
            Path(baseline)/'bm25-predictions.jsonl'
            if method=='BM25' else Path(root)/'framework-predictions.jsonl'
        )
        if predictions.is_file():
            raw=predictions.read_bytes()
            READS[str(predictions)]=hashlib.sha256(raw).hexdigest()
            (out/predictions.name).write_bytes(raw)
            records=[json.loads(line) for line in raw.splitlines() if line.strip()]
            first=[len(r['selected_round1_titles']) for r in records]
            final=[len(r['selected_round2_titles']) for r in records]
            selection_sizes.append(dict(
                method=method,n_questions=len(records),
                mean_round1_selected=mean(first),mean_final_selected=mean(final),
                zero_final=sum(n==0 for n in final),
                fewer_than_three_final=sum(n<3 for n in final),
            ))
    csvwrite(out/'rb-retrieval-results.csv',rows)
    csvwrite(out/'rb-retrieval-selection-sizes.csv',selection_sizes)

    if rows:
        fig,axes=plt.subplots(1,2,figsize=(9,3.5),sharey=True)
        labels=['gold','negative_t1','negative_t2','negative_t3']
        for ax,stage in zip(axes,['round1','round2']):
            for j,method in enumerate(['BM25','Framework']):
                values=[
                    next((
                        r['selection_ratio'] for r in rows
                        if (r['method'],r['round'],r['label'])==(method,stage,label)
                    ),np.nan) for label in labels
                ]
                ax.bar(
                    np.arange(4)+(j-.5)*.34,values,width=.34,
                    label=method,color=COLORS[j],
                )
            ax.set(
                xticks=range(4),
                xticklabels=['Gold','T1 negatives','T2 negatives','T3 negatives'],
                ylim=(0,1),title=stage,
            )
            ax.tick_params(axis='x',labelrotation=15)
        axes[0].set_ylabel('Selected / available papers in each class')
        axes[1].legend(frameon=False)
        figure(out,'rb-retrieval-selection',fig)

    rank=Path(root)/'ranking-official-scores.json'
    if rank.is_file():
        report=read(rank)
        write(out/'rb-ranking-official-results.json',report)
        write(out/rank.name,report)
        csvwrite(out/'rb-ranking-summary.csv',[
            dict(metric=k,value=v) for k,v in report['summary'].items()
            if isinstance(v,(int,float,str))
        ])
        predictions=Path(root)/'ranking-predictions.jsonl'
        if predictions.is_file():
            raw=predictions.read_bytes()
            READS[str(predictions)]=hashlib.sha256(raw).hexdigest()
            (out/predictions.name).write_bytes(raw)
            records=[json.loads(line) for line in raw.splitlines() if line.strip()]
            values=[r.get('rank') for r in records]
            if values and all(
                type(v) in (int,float) and math.isfinite(v) and v>=1 for v in values
            ):
                fig,ax=plt.subplots(figsize=(6,3.2))
                ax.hist(
                    values,bins=np.arange(.5,max(values)+1.5,1),
                    color=COLORS[0],rwidth=.85,
                )
                ax.set(
                    xlabel='Reference-hypothesis rank (official output)',
                    ylabel='Questions',title=f'Native ROBIN comparator; n={len(values):,}',
                )
                figure(out,'rb-ranking-rank-distribution',fig)
    else:
        issue('Ranking summary not yet written; controller may still be exporting.')

    allocations=[]
    native=Path(resource)/'task-allocations.csv'
    if native.is_file():
        native_rows=csvread(native)
        csvwrite(out/native.name,native_rows)
        for row in native_rows:
            hours=numeric(row.get('allocated_gpu_hours'))
            seconds=numeric(row.get('elapsed_seconds'))
            allocations.append(dict(
                campaign='Native generation',job_id=row['job_id'],
                state=row['state'],gpu_hours=hours,zero_elapsed=seconds==0,
            ))

    for name,path in [
        ('Generation judge',Path(judge)/'runtime-v134/accounting.json'),
        ('Retrieval + ranking',Path(root)/'allocation-accounting.json'),
    ]:
        if not path.is_file():
            issue('Allocation ledger unavailable: '+str(path))
            continue
        report=read(path)
        destination=(
            out/'runtime-v134/accounting.json'
            if name=='Generation judge' else out/path.name
        )
        destination.parent.mkdir(parents=True,exist_ok=True)
        write(destination,report)
        records=report['records']
        if isinstance(records,dict):
            records=[dict(v,job_id=v.get('job_id',k)) for k,v in records.items()]
        for row in records:
            allocations.append(dict(
                campaign=name,job_id=row.get('job_id',''),state=row['state'],
                gpu_hours=row.get('gpu_hours'),zero_elapsed=row.get('seconds')==0,
            ))
        missing=report.get('missing_job_ids',[])
        if missing:
            issue(name+' has missing accounting IDs: '+repr(missing))
            allocations.extend(dict(
                campaign=name,job_id=i,state='MISSING_ACCOUNTING',
                gpu_hours=None,zero_elapsed=False,
            ) for i in missing)

    csvwrite(out/'allocation-costs.csv',allocations)
    totals=[]
    for campaign in sorted({r['campaign'] for r in allocations}):
        subset=[r for r in allocations if r['campaign']==campaign]
        totals.append(dict(
            campaign=campaign,
            known_gpu_hours=sum(
                r['gpu_hours'] for r in subset if r['gpu_hours'] is not None
            ),
            unknown_nonzero_records=sum(
                r['gpu_hours'] is None and not r['zero_elapsed'] for r in subset
            ),
        ))
    csvwrite(out/'allocation-cost-summary.csv',totals)
    if totals:
        fig,ax=plt.subplots(figsize=(7,3))
        ax.barh(
            [r['campaign']+(' (≥)' if r['unknown_nonzero_records'] else '')
             for r in totals],
            [r['known_gpu_hours'] for r in totals],
            color=COLORS[:len(totals)],
        )
        ax.set_xlabel('Known allocation GPU-hours, including failed attempts')
        figure(out,'rb-allocation-cost',fig)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--config',required=True)
    parser.add_argument('--refresh-rb',action='store_true')
    parser.add_argument('--replay')
    parser.add_argument('--corrected-bundle', type=Path)
    parser.add_argument('--figure-layout', choices=['wide','column','both'], default='both')
    parser.add_argument('--frozen-reviews', action='store_true')
    args=parser.parse_args()
    os.umask(0o077)
    cfg=read(args.config)
    # V151_CORRECTED_PAPER_WORKFLOW: preserve legacy analysis when no corrected archive is configured.
    corrected = args.corrected_bundle or cfg.get('corrected_bundle')
    if corrected:
        if args.replay:
            parser.error('--replay uses its archived script; do not mix it with corrected_bundle')
        from paper_workflow import refresh
        refresh(args.config, corrected, args.figure_layout, args.frozen_reviews)
        return
    frozen=Path(args.replay).resolve() if args.replay else None

    if frozen:
        previous=read(frozen/'manifest.json')
        if sha(__file__)!=previous['source_sha256']:
            raise ValueError('REPLAY_REQUIRES_ARCHIVED_SCRIPT_VERSION')
        for name,wanted in previous['outputs'].items():
            if sha(frozen/name)!=wanted:
                raise ValueError('ARCHIVED_INPUT_CHANGED: '+name)
        cfg=previous['configuration']

    base=Path(cfg['judge_root'])
    home=Path(cfg['analysis_root'])
    home.mkdir(parents=True,exist_ok=True)
    import fcntl
    lock=(home/'refresh.lock').open('a+')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)

    out=home/'snapshots'/(
        datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        +'-'+secrets.token_hex(3)
    )
    out.mkdir(parents=True)
    print('SNAPSHOT:',out,flush=True)
    (out/'analyze.py').write_bytes(Path(__file__).read_bytes())
    plt.rcParams.update({
        'font.family':'DejaVu Sans','font.size':9,
        'axes.spines.top':False,'axes.spines.right':False,
        'pdf.fonttype':42,'ps.fonttype':42,
    })

    if frozen:
        lookup={r['id']:r for r in read(frozen/'items.private.json')}
        humans=collections.defaultdict(list)
        private=read(frozen/'humans.private.json')
        for row in private:
            humans[row['item_id']].append(row['ratings'])
        human_snapshot=read(frozen/'human-snapshot.json')
        judges=read(frozen/'judges.private.json')
        versions=previous['judge_models']
        write(out/'items.private.json',list(lookup.values()))
        write(out/'humans.private.json',private)
        write(out/'human-snapshot.json',human_snapshot)
    else:
        lookup,humans,human_snapshot=snapshot(cfg['database'],out)
        judges,versions=judge_rows(base,lookup)

    write(out/'judges.private.json',judges)
    source=analyze_study(
        out,lookup,humans,judges,cfg.get('primary_judge','Gemini')
    )
    study_cost(
        out,lookup,source,cfg.get('study_costs_csv'),cfg['study_root'],frozen
    )
    rb_generation(
        out,base,cfg['native_resource_report'],home/'cache',
        args.refresh_rb,cfg.get('rb_questions',1367),frozen,
    )
    rb_subtasks(
        out,cfg['subtask_root'],cfg['bm25_root'],
        cfg['native_resource_report'],base,frozen,
    )
    write(out/'issues.json',ISSUES)
    manifest=dict(
        created_utc=datetime.now(timezone.utc).isoformat(),
        source_sha256=sha(__file__),configuration=cfg,input_hashes=READS,
        human_snapshot=human_snapshot,judge_models=versions,
        seed=143,bootstrap_replicates=2000,
        bootstrap_unit='target DOI, falling back to sample ID',
        human_error_bars='SD across available problems; not confidence intervals',
        overall_policy='all five assessed within reviewer before averaging',
        primary_human_llm='two assessable humans per exact hypothesis',
        alpha_policy='ordinal per dimension; no alpha for overall composite',
        missing='excluded and counted, never zero',
        python=platform.python_version(),numpy=np.__version__,
        matplotlib=matplotlib.__version__,issues=ISSUES,
        replay_of=str(frozen) if frozen else None,
    )
    manifest['outputs']={
        str(path.relative_to(out)):sha(path)
        for path in out.rglob('*')
        if path.is_file() and path.suffix in ('.json','.jsonl','.csv','.py')
    }
    write(out/'manifest.json',manifest)
    temporary=home/'latest.tmp'
    temporary.write_text(str(out)+'\n')
    os.replace(temporary,home/'latest.txt')
    print('ANALYSIS_COMPLETE:',out,flush=True)
    print('NO_MODEL_CALLS_OR_REVIEW_DATABASE_WRITES',flush=True)

if __name__=='__main__':
    main()
