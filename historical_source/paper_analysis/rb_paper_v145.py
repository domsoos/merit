"""Exact cost-cohort binding and RB figures; no database/model access."""
import argparse,ast,collections,csv,hashlib,io,json,math,os,secrets,textwrap
from datetime import datetime,timezone
from pathlib import Path
from statistics import mean,median,stdev
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

SYSTEMS=['direct','cosci','robin','sakana']
NAMES=['Direct','CoSci','ROBIN','Sakana']
PINS={}
BYTES={}

def raw(path):
    path=Path(path)
    if str(path) not in BYTES:
        BYTES[str(path)]=path.read_bytes()
        PINS[str(path)]=hashlib.sha256(BYTES[str(path)]).hexdigest()
    return BYTES[str(path)]

def load(path):
    return json.loads(raw(path))

def digest(value):
    return hashlib.sha256(json.dumps(
        value,sort_keys=True,separators=(',',':'),
        ensure_ascii=False,allow_nan=False
    ).encode()).hexdigest()

def readcsv(path):
    return list(csv.DictReader(io.StringIO(raw(path).decode())))

def csvbytes(rows):
    out=io.StringIO(newline='')
    writer=csv.DictWriter(out,list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue().encode()

def number(value):
    if value in ('',None):
        return None
    value=float(value)
    if not math.isfinite(value):
        raise ValueError('NONFINITE_NUMBER')
    return value

def savefig(out,name,fig):
    fig.tight_layout()
    for suffix in ('pdf','png'):
        fig.savefig(
            out/(name+'.'+suffix),dpi=300,
            bbox_inches='tight',facecolor='white'
        )
    plt.close(fig)
    print('FIGURE:',name,flush=True)

def bind_costs(paper,snapshot):
    cfg=load(paper/'config.json')
    study=Path(cfg['study_root'])
    items=load(snapshot/'items.private.json')
    published=load(study/'MERIT_25_hypotheses_mp25.json')
    source=study/'analysis/condition_synthesis_resources.csv'
    records=readcsv(source)
    outputs=[json.loads(item['output']) for item in items]

    if not isinstance(published,list) or len(published)!=25 or len(items)!=25:
        raise ValueError('EXPECTED_25_ITEM_COHORT')
    current=collections.Counter(map(digest,outputs))
    original=collections.Counter(map(digest,published))
    if current!=original or any(n!=1 for n in current.values()):
        raise ValueError(
            'PUBLISHED_AND_REVIEWED_OUTPUT_COHORTS_DIFFER_OR_ARE_AMBIGUOUS'
        )

    cells={(r['problem'],r['condition']):r for r in records}
    if (
        len(cells)!=len(records)
        or set(cells)!={(r['problem'],r['condition']) for r in items}
    ):
        raise ValueError('RESOURCE_CELL_COHORT_DIFFERS')

    rows=[]
    bindings=[]
    for item,output in zip(items,outputs):
        row=cells[item['problem'],item['condition']]
        tokens=number(row.get('total_tokens'))
        if tokens is None or tokens<0 or tokens!=int(tokens):
            raise ValueError(
                'RECORDED_TOKENS_UNAVAILABLE: '
                +str((item['problem'],item['condition']))
            )
        if not item.get('display_sha'):
            raise ValueError('DISPLAY_VERSION_REQUIRED')

        unknown=number(row.get('unknown_usage_attempts'))
        flag=row.get('token_counts_complete',row.get('usage_complete'))
        complete=(
            str(flag).lower()=='true' if flag is not None else unknown==0
        )
        if unknown is not None and unknown>0:
            complete=False

        rows.append(dict(
            item_id=item['id'],display_sha256=item['display_sha'],
            total_tokens=int(tokens),tokens_complete=complete,
            cost_scope='community_only',source_path=str(source),
            source_sha256=PINS[str(source)],
        ))
        bindings.append(dict(
            item_id=item['id'],problem=item['problem'],
            condition=item['condition'],
            scientific_output_sha256=digest(output),
        ))

    destination=Path(cfg['study_costs_csv'])
    payload=csvbytes(rows)
    history=paper/'cost-bindings'/(
        datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        +'-'+secrets.token_hex(3)
    )
    history.mkdir(parents=True)
    if destination.exists():
        (history/'previous-study-costs.csv').write_bytes(
            destination.read_bytes()
        )
    destination.parent.mkdir(parents=True,exist_ok=True)
    temporary=destination.with_name(
        destination.name+'.tmp-'+secrets.token_hex(3)
    )
    temporary.write_bytes(payload)
    os.replace(temporary,destination)
    (history/'binding.json').write_text(json.dumps(dict(
        snapshot=str(snapshot),
        method=(
            'Exact full scientific-output cohort equality; problem/condition '
            'labels from frozen review items; no publication row-order assumption'
        ),
        input_hashes=PINS,bindings=bindings,
        usage_complete_rows=sum(r['tokens_complete'] for r in rows),
    ),indent=2)+'\n')
    print('EXACT_25_OUTPUT_COHORT_MATCH=PASS; COST_ROWS_WRITTEN=25',flush=True)
    print(
        'Usage-complete rows:',sum(r['tokens_complete'] for r in rows),
        '; other reported sums remain lower bounds.',flush=True
    )
    print('REVIEW_DATABASE_NOT_OPENED; MODEL_CALLS=0',flush=True)

def render(paper,snapshot):
    # V151_CORRECTED_PAPER_WORKFLOW: use the same corrected outputs as refresh.sh.
    from paper_workflow import supplement
    if supplement(paper, snapshot):
        return
    manifest=load(snapshot/'manifest.json')
    required=[
        'rb-generation-per-question.csv','rb-retrieval-results.csv',
        'rb-retrieval-selection-sizes.csv','rb-ranking-official-results.json',
    ]
    for name in required:
        if hashlib.sha256(raw(snapshot/name)).hexdigest()!=manifest['outputs'].get(name):
            raise ValueError('SNAPSHOT_FILE_CHANGED: '+name)

    rows=readcsv(snapshot/'rb-generation-per-question.csv')
    for row in rows:
        row['benchmark_index']=int(row['benchmark_index'])
        for key in ('score','total_tokens','wall_minutes'):
            row[key]=number(row[key])
        if row['score'] is None or not 0<=row['score']<=5:
            raise ValueError('INVALID_SCORE')
    if len(rows)!=5468:
        raise ValueError('EXPECTED_5468_GENERATION_RESULTS')

    work=(
        Path(manifest['configuration']['native_resource_report'])
        .parent.parent/'worklist.csv'
    )
    metadata=readcsv(work)
    parent=manifest
    expected=None
    for _ in range(20):
        expected=parent['input_hashes'].get(str(work))
        if expected is not None or not parent.get('replay_of'):
            break
        parent=load(Path(parent['replay_of'])/'manifest.json')
    if expected!=PINS[str(work)]:
        raise ValueError('WORKLIST_BINDING_CHANGED')

    info={int(r['index']):r for r in metadata}
    lookup={}
    groups=collections.defaultdict(set)
    for row in rows:
        index=row['benchmark_index']
        meta=info[index]
        if meta['sample_id']!=row['sample_id'] or not meta.get('discipline'):
            raise ValueError('DISCIPLINE_JOIN_FAILED')
        key=index,row['system']
        if key in lookup:
            raise ValueError('DUPLICATE_RESULT')
        lookup[key]=row
        groups[meta['discipline']].add(index)
    for system in SYSTEMS:
        if sum(r['system']==system for r in rows)!=1367:
            raise ValueError('SYSTEM_COVERAGE_DIFFERS')
    if any(
        (i,s) not in lookup
        for ids in groups.values() for i in ids for s in SYSTEMS
    ):
        raise ValueError('UNPAIRED_DISCIPLINE_COHORT')

    disciplines=sorted(groups,key=str.casefold)
    stats=[]
    matrix=[]
    for discipline in disciplines:
        means=[]
        for system in SYSTEMS:
            selected=[lookup[i,system] for i in sorted(groups[discipline])]
            values=[r['score'] for r in selected]
            tokens=[
                r['total_tokens'] for r in selected
                if r['total_tokens'] is not None
            ]
            runtime=[
                r['wall_minutes'] for r in selected
                if r['wall_minutes'] is not None
            ]
            means.append(mean(values))
            stats.append(dict(
                discipline=discipline,system=system,n_questions=len(values),
                mean_score=mean(values),median_score=median(values),
                sd_score=stdev(values) if len(values)>1 else None,
                n_token_records=len(tokens),
                mean_tokens=mean(tokens) if tokens else None,
                n_runtime_records=len(runtime),
                mean_runtime_minutes=mean(runtime) if runtime else None,
            ))
        matrix.append(means)

    matrix=np.array(matrix)
    out=paper/'supplements'/snapshot.name/(
        datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        +'-v145-'+secrets.token_hex(3)
    )
    out.mkdir(parents=True)
    (out/'rb-native-by-discipline.csv').write_bytes(csvbytes(stats))
    overall=[]
    for j,system in enumerate(SYSTEMS):
        overall.extend([
            dict(
                system=system,aggregation='micro_question_weighted',
                n_questions=1367,n_disciplines=len(disciplines),
                mean_score=mean(r['score'] for r in rows if r['system']==system),
            ),
            dict(
                system=system,aggregation='macro_equal_discipline',
                n_questions=1367,n_disciplines=len(disciplines),
                mean_score=float(matrix[:,j].mean()),
            ),
        ])
    (out/'rb-native-micro-macro.csv').write_bytes(csvbytes(overall))
    plt.rcParams.update({
        'font.family':'DejaVu Sans','font.size':9,
        'axes.spines.top':False,'axes.spines.right':False,
        'pdf.fonttype':42,'ps.fonttype':42,
    })

    fig,ax=plt.subplots(figsize=(8.1,7.5),subplot_kw={'projection':'polar'})
    ax.set_theta_offset(np.pi/2)
    ax.set_theta_direction(-1)
    ax.grid(False)
    edges=np.linspace(0,2*np.pi,len(disciplines)+1)
    centers=(edges[:-1]+edges[1:])/2
    norm=matplotlib.colors.Normalize(0,5)
    cmap=plt.get_cmap('viridis')

    for k,discipline in enumerate(disciplines):
        for j in range(4):
            value=matrix[k,j]
            ax.bar(
                edges[k],1,width=edges[k+1]-edges[k],bottom=1.6+j,
                align='edge',color=cmap(norm(value)),
                edgecolor='white',linewidth=.8,
            )
            ax.text(
                centers[k],2.1+j,f'{value:.2f}',ha='center',va='center',
                fontsize=7.5,color='white' if value<2.7 else '#17202a',
            )
        horizontal=(
            'left' if np.sin(centers[k])>.3
            else 'right' if np.sin(centers[k])<-.3 else 'center'
        )
        vertical=(
            'bottom' if np.cos(centers[k])>.8
            else 'top' if np.cos(centers[k])<-.8 else 'center'
        )
        ax.text(
            centers[k],6.1,
            textwrap.fill(discipline.replace('_',' '),19)
            +'\n'+f'(n={len(groups[discipline])})',
            ha=horizontal,va=vertical,fontsize=8,clip_on=False,
        )
    ax.set(ylim=(0,7.05),xticks=[],yticks=[])
    ax.spines['polar'].set_visible(False)
    ax.text(
        .5,.5,'Rings: inside → out\nDirect\nCoSci\nROBIN\nSakana',
        transform=ax.transAxes,ha='center',va='center',fontsize=8,
    )
    fig.suptitle('ResearchBench generation by discipline',fontsize=13,y=.99)
    fig.colorbar(
        matplotlib.cm.ScalarMappable(norm=norm,cmap=cmap),
        ax=ax,orientation='horizontal',fraction=.035,pad=.04,shrink=.75,
    ).set_label('Mean Qwen3-32B reference-match score (0–5)')
    savefig(out,'rb-native-disciplines-annular',fig)

    for values,columns,name,delta in [
        (matrix,NAMES,'rb-native-disciplines-heatmap',False),
        (matrix[:,1:]-matrix[:,[0]],NAMES[1:],
         'rb-native-disciplines-vs-direct',True),
    ]:
        fig,ax=plt.subplots(figsize=(7.4,.34*len(disciplines)+1.5))
        bound=max(.1,float(np.abs(values).max()))
        image=ax.imshow(
            values,aspect='auto',cmap='RdBu' if delta else 'viridis',
            vmin=-bound if delta else 0,vmax=bound if delta else 5,
        )
        ax.set(
            xticks=range(len(columns)),xticklabels=columns,
            yticks=range(len(disciplines)),
            yticklabels=[
                d+f' (n={len(groups[d])})' for d in disciplines
            ],
        )
        for i in range(len(disciplines)):
            for j in range(len(columns)):
                value=values[i,j]
                white=abs(value)>bound*.55 if delta else value<2.7
                ax.text(
                    j,i,f'{value:+.2f}' if delta else f'{value:.2f}',
                    ha='center',va='center',fontsize=8,
                    color='white' if white else '#17202a',
                )
        fig.colorbar(
            image,ax=ax,
            label=(
                'Mean score difference from Direct'
                if delta else 'Mean reference-match score (0–5)'
            ),
        )
        savefig(out,name,fig)

    retrieval=readcsv(snapshot/'rb-retrieval-results.csv')
    sizes=readcsv(snapshot/'rb-retrieval-selection-sizes.csv')
    recall={}
    for method in ('BM25','Framework'):
        if [
            int(r['n_questions']) for r in sizes if r['method']==method
        ]!=[1367]:
            raise ValueError('RETRIEVAL_COVERAGE_DIFFERS')
        for stage in ('round1','round2'):
            values=[
                float(r['selection_ratio']) for r in retrieval
                if (r['method'],r['round'],r['label'])==(method,stage,'gold')
            ]
            if len(values)!=1 or not 0<=values[0]<=1:
                raise ValueError('INVALID_GOLD_RECALL')
            recall[method,stage]=values[0]

    ranking=load(snapshot/'rb-ranking-official-results.json')
    accuracy=number(ranking['summary']['overall_accuracy'])
    if accuracy is None or not 0<=accuracy<=1:
        raise ValueError('INVALID_OFFICIAL_ACCURACY')

    source_root=manifest['configuration'].get('subtask_root')
    if source_root:
        source=Path(source_root)/'official/researchbench/ranking.py'
        if source.is_file():
            tree=ast.parse(raw(source).decode())
            functions=[
                n for n in tree.body
                if isinstance(n,ast.FunctionDef) and n.name=='score_ranking'
            ]
            if len(functions)==1:
                definition=ast.unparse(functions[0])
                (out/'ranking_metric_definition.py').write_text(definition+'\n')
                print('OFFICIAL_SCORER_DEFINITION:\n'+definition[:2200],flush=True)

    lines=[
        r'\begin{table}[t]',r'\centering\small',
        r'\begin{tabular}{lrr}',r'\toprule',
        r'\multicolumn{3}{l}{\textit{Inspiration retrieval ($n=1,367$)}} \\',
        r'\textbf{Method} & \textbf{Gold R1 (\%)} & \textbf{Gold R2 (\%)} \\',
    ]
    for method,name in [('BM25','BM25'),('Framework',r'{\sc MERIT} selector')]:
        lines.append(
            name+f' & {100*recall[method,"round1"]:.2f}'
            +f' & {100*recall[method,"round2"]:.2f}'+r' \\'
        )
    lines += [
        r'\midrule',
        r'\multicolumn{3}{l}{\textit{Generation ($n=1,367$ per method)}} \\',
        r'\textbf{Method} & \textbf{Mean score} & \textbf{Median score} \\',
    ]
    for system,name in zip(SYSTEMS,NAMES):
        values=[r['score'] for r in rows if r['system']==system]
        lines.append(
            name+f' & {mean(values):.2f} & {median(values):.2f}'+r' \\'
        )
    lines += [
        r'\midrule',
        r'\multicolumn{3}{l}{\textit{Hypothesis ranking}} \\',
        r'\textbf{Method} & \textbf{Official acc. (\%)} & \textbf{Questions} \\',
        f'ROBIN comparator & {100*accuracy:.2f} & 1,323'+r' \\',
        r'\bottomrule\end{tabular}',
        r'\caption{ResearchBench component evaluations. Retrieval columns report gold recall after selection rounds 1 and 2 from supplied 75-paper pools; the production selector may return fewer than three final papers. Generation columns report Qwen3-32B reference-match scores (0--5). Ranking reports the benchmark scorer\textquotesingle s overall\_accuracy for the native ROBIN comparator, using both presentation orders. These component tests are distinct from the C0--C4 communication study.}',
        r'\label{tab:researchbench}',r'\end{table}',
    ]
    (out/'researchbench_results.tex').write_text('\n'.join(lines)+'\n')

    escape=lambda s:s.replace('&',r'\&').replace('_',r'\_').replace('%',r'\%')
    table=[
        r'\begin{table*}[t]',r'\centering\small',
        r'\begin{tabular}{lrrrrr}',r'\toprule',
        r'Discipline & $n$ & Direct & CoSci & ROBIN & Sakana \\',
        r'\midrule',
    ]
    for i,discipline in enumerate(disciplines):
        table.append(
            escape(discipline)+' & '+str(len(groups[discipline]))
            +' & '+' & '.join(f'{v:.2f}' for v in matrix[i])+r' \\'
        )
    table += [
        r'\bottomrule\end{tabular}',
        r'\caption{Mean Qwen3-32B reference-match scores (0--5) by discipline. All four methods use the same paired questions within each discipline.}',
        r'\label{tab:rb_disciplines}',r'\end{table*}',
    ]
    (out/'rb-native-disciplines.tex').write_text('\n'.join(table)+'\n')
    (out/'rb_paper_v145.py').write_bytes(Path(__file__).read_bytes())
    (out/'manifest.json').write_text(json.dumps(dict(
        snapshot=str(snapshot),input_hashes=PINS,
        n_disciplines=len(disciplines),
        discipline_counts={d:len(groups[d]) for d in disciplines},
        ranking_overall_accuracy=accuracy,ring_order=NAMES,score_scale=[0,5],
        numpy=np.__version__,matplotlib=matplotlib.__version__,
    ),indent=2)+'\n')
    temporary=paper/'latest-supplement.tmp'
    temporary.write_text(str(out)+'\n')
    os.replace(temporary,paper/'latest-supplement.txt')
    print('SUPPLEMENT_COMPLETE:',out,flush=True)
    print('OFFICIAL_RANKING_ACCURACY_PERCENT:',100*accuracy,flush=True)
    print('NO_MODEL_CALLS_OR_REVIEW_DATABASE_ACCESS',flush=True)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['bind-costs','render'])
    parser.add_argument('--paper',type=Path,default=Path(__file__).resolve().parent)
    parser.add_argument('--snapshot',type=Path)
    args=parser.parse_args()
    os.umask(0o077)
    paper=args.paper.resolve()
    snapshot=(
        args.snapshot.resolve() if args.snapshot
        else Path((paper/'latest.txt').read_text().strip())
    )
    import fcntl
    lock=(paper/'supplement.lock').open('a+')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if args.mode=='bind-costs':
        bind_costs(paper,snapshot)
    else:
        render(paper,snapshot)

if __name__=='__main__':
    main()
