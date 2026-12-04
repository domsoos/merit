"""Rebuild all paper figures/tables from the hash-verified corrected results ZIP.

No HPC access, review database access, model calls, or manually entered results.
"""
import argparse,collections,csv,hashlib,io,json,math,re,shutil,sys,tempfile,zipfile
from datetime import datetime,timezone
from pathlib import Path
from statistics import mean,median,stdev
from types import SimpleNamespace
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import figure_helpers as H
import paper_style as STYLE

SYSTEMS=H.SYSTEMS;NAMES=H.NAMES;COLORS=H.COLORS
SOURCES=['Human','Gemini','Qwen'];CONDITIONS=['C0','C1','C2','C3','C4']
METRICS=['evidence_support','mechanistic_specificity','novelty','plausibility','relevance']
LABELS=['Evidence','Mechanism','Novelty','Plausibility','Relevance'];CCOLORS=COLORS+['#638462']
FIGURES={};NOTES=[];ONLY=set()

def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def load(path):return json.loads(Path(path).read_bytes())
def csvread(path):return H.csvread(path)
def csvwrite(path,rows):H.csvwrite(path,rows)
def write(path,value):Path(path).write_text(json.dumps(value,sort_keys=True,indent=2,ensure_ascii=False,allow_nan=False)+'\n')
def number(v):return None if v in ('',None) else float(v)
def quantile(v,q):return float(np.quantile(v,q)) if len(v) else None
def figsave(out,name,fig):
    if ONLY and name not in ONLY:
        plt.close(fig)
        return
    STYLE.finish(fig,name)
    for ext in ['pdf','png']:
        fig.savefig(out/'figures'/(name+'.'+ext),dpi=300,bbox_inches='tight',facecolor='white',
                    **({'metadata':{'CreationDate':None,'ModDate':None}} if ext=='pdf' else {}))
    plt.close(fig);FIGURES.setdefault(name,{});print('FIGURE',name,flush=True)

def verify_extract(bundle,destination):
    with zipfile.ZipFile(bundle) as z:
        if len(z.namelist())!=len(set(z.namelist())):raise ValueError('DUPLICATE_ZIP_MEMBERS')
        for path in z.namelist():
            if not (destination/path).resolve().is_relative_to(destination.resolve()):raise ValueError('UNSAFE_PATH')
        for name in ['manifest.json','serving/manifest.json']:
            m=json.loads(z.read(name))
            for member,h in m['file_sha256'].items():
                if hashlib.sha256(z.read(member)).hexdigest()!=h:raise ValueError('HASH_CHANGED '+member)
        z.extractall(destination)

def read_native(data,out):
    source=csvread(data/'rb/generation-per-question.csv');records=[]
    if len(source)!=5468 or len({(r['sample_id'],r['system']) for r in source})!=5468:raise ValueError('GENERATION_COVERAGE')
    ids=None
    for s in SYSTEMS:
        selected={r['sample_id'] for r in source if r['system']==s}
        if len(selected)!=1367 or (ids is not None and ids!=selected):raise ValueError('UNPAIRED_NATIVE_QUESTIONS')
        ids=selected
    for r in source:
        v=float(r['score'])
        if not math.isfinite(v) or not 0<=v<=5 or r['complete']!='True':raise ValueError('INVALID_NATIVE_SCORE')
        if not math.isclose(v,float(r['matched_score'])):raise ValueError('JUDGE_EXPORT_DIFFERS')
        known=float(r['known_all_attempt_completion_tokens'])+float(r['known_all_attempt_prompt_tokens'])
        complete=int(r['unknown_usage_attempts'])==0
        records.append(dict(sample_id=r['sample_id'],system=r['system'],benchmark_index=int(r['benchmark_index']),
            discipline=r['discipline'],cluster_id=r['target_doi'] or r['sample_id'],score=v,
            known_campaign_tokens=known,total_tokens=known if complete else None,tokens_complete=complete,
            wall_minutes=float(r['task_wall_seconds'])/60,unknown_usage_attempts=int(r['unknown_usage_attempts']),
            provider_attempts=int(r['provider_attempts']),result_sha256=r['result_sha256'],score_sha256=r['score_sha256'],
            native_logical_usage=r['native_logical_usage'],recovery_policy=r['recovery_policy']))
    csvwrite(out/'data/rb-generation-per-question.csv',records)
    summaries=[]
    for s in SYSTEMS:
        rows=[r for r in records if r['system']==s];v=[r['score'] for r in rows]
        summaries.append(dict(system=s,n=len(v),mean_score=mean(v),median_score=median(v),normalized_mean_percent=20*mean(v),
            sd_score=stdev(v),incomplete_usage_questions=sum(not r['tokens_complete'] for r in rows)))
    csvwrite(out/'data/rb-generation-summary.csv',summaries)
    # Paired effects use the same 992 DOI clusters for all four methods.
    by={(r['sample_id'],r['system']):r for r in records};groups=collections.defaultdict(list)
    for r in records:
        if r['system']=='direct':groups[r['cluster_id']].append(r['sample_id'])
    cells=[groups[k] for k in sorted(groups)];counts=np.array([len(v) for v in cells])
    sums=np.array([[sum(by[i,s]['score'] for i in group) for s in SYSTEMS] for group in cells])
    rng=np.random.default_rng(143);boot=np.array([sums[ix].sum(0)/counts[ix].sum() for ix in rng.integers(0,len(cells),(2000,len(cells)))])
    effects=[]
    for a in range(4):
        for b in range(a+1,4):
            differences=[by[i,SYSTEMS[b]]['score']-by[i,SYSTEMS[a]]['score'] for i in sorted(ids)]
            lo,hi=np.quantile(boot[:,b]-boot[:,a],[.025,.975])
            effects.append(dict(left=SYSTEMS[a],right=SYSTEMS[b],n_questions=1367,n_clusters=len(cells),
                mean_difference=mean(differences),median_difference=median(differences),ci_low=float(lo),ci_high=float(hi)))
    csvwrite(out/'data/rb-generation-paired-differences.csv',effects)
    return records,summaries

def components(data,out):
    def get(name,n,wrap):
        r=load(data/'components'/name)
        if wrap:
            if r['n']!=n or not r['coverage_complete']:raise ValueError('COMPONENT_COVERAGE '+name)
            r=r['score']
        return r
    retrieval=[];tiers=[]
    for method,file,wrapped in [('BM25','bm25-retrieval.json',False),('MERIT (Glimmer)','official-retrieve-official-glimmer.json',True),
        ('Qwen','semantic-retrieve-qwen-cosine.json',True),('BM25+Qwen','semantic-retrieve-rrf.json',True)]:
        r=get(file,1367,wrapped)
        retrieval.append(dict(method=method,n=1367,hr15=r['summary']['round1']['gold'],hr3=r['summary']['round2']['gold']))
        for stage,values in r['summary'].items():
            for label,v in values.items():tiers.append(dict(method=method,round=stage,label=label,ratio=v))
    ranks=[];cohort=None
    for method,file,wrapped in [('Robin','robin-ranking.json',False),('BM25','bm25-ranking.json',False),('Qwen','semantic-ranking-qwen-cosine.json',True)]:
        r=get(file,1323,wrapped);ids={p['sample_id'] for p in r['per_sample']}
        if len(ids)!=1323 or (cohort is not None and ids!=cohort):raise ValueError('RANK_COHORT')
        cohort=ids;c=r['summary']['pair_counts'];correct=c.get('both_correct',0);wrong=c.get('both_wrong',0);dis=c.get('self_contradictory',0)
        total=correct+wrong+dis
        if total!=1323*15:raise ValueError('EXPECTED_19845_PAIRS')
        ranks.append(dict(method=method,n_questions=1323,n_pairs=total,n_directional=2*total,
            both_correct=correct,both_wrong=wrong,disagree=dis,pair_accuracy=(2*correct+dis)/(2*total),
            disagreement=dis/total,both_correct_fraction=correct/total,both_wrong_fraction=wrong/total,
            released_code_majority_accuracy=r['summary']['overall_accuracy'],
            majority_order_flip=r['summary']['sample_outcome_ratios']['gold_wins_exactly_one_order']))
    csvwrite(out/'data/rb-retrieval.csv',retrieval);csvwrite(out/'data/rb-retrieval-tier-ratios.csv',tiers);csvwrite(out/'data/rb-ranking.csv',ranks)
    fig,axes=plt.subplots(1,2,figsize=(7.15,2.85),sharey=True)
    for ax,key,title in zip(axes,['hr15','hr3'],['Round 1: HR@15','Round 2: HR@3']):
        values=[100*r[key] for r in retrieval];ax.barh(range(4),values,color=COLORS)
        ax.set(yticks=range(4),yticklabels=[r['method'] for r in retrieval],xlim=(0,100),xlabel=('HR@15 (%)' if key=='hr15' else 'HR@3 (%)'))
        ax.grid(axis='x',alpha=.15)
        for i,v in enumerate(values):ax.text(v+1,i,f'{v:.2f}',va='center',fontsize=7)
    axes[0].invert_yaxis();figsave(out,'rb-retrieval-selection',fig)
    fig,axes=plt.subplots(1,2,figsize=(7.15,2.9))
    for ax,stage in zip(axes,['round1','round2']):
        for j,r in enumerate(retrieval):
            vals=[100*next(x['ratio'] for x in tiers if (x['method'],x['round'],x['label'])==(r['method'],stage,k)) for k in ['gold','negative_t1','negative_t2','negative_t3']]
            ax.bar(np.arange(4)+(j-1.5)*.19,vals,width=.19,color=COLORS[j],label=r['method'])
        ax.set(xticks=range(4),xticklabels=['Gold','T1','T2','T3'],ylim=(0,100),ylabel='Selected / available (%)',xlabel='Candidate class (round '+stage[-1]+')')
    axes[1].legend(frameon=False,fontsize=6.5);figsave(out,'rb-retrieval-distance-analysis',fig)
    fig,axes=plt.subplots(1,2,figsize=(7.15,2.85))
    vals=[100*r['pair_accuracy'] for r in ranks];axes[0].barh(range(3),vals,color=COLORS[:3])
    axes[0].set(yticks=range(3),yticklabels=[r['method'] for r in ranks],xlim=(0,100),xlabel='Pairwise accuracy (%)');axes[0].invert_yaxis()
    for i,v in enumerate(vals):axes[0].text(v+1,i,f'{v:.2f}',va='center',fontsize=8)
    left=np.zeros(3)
    for key,label,color in [('both_correct_fraction','Both choose gold','#458e8a'),('disagreement','Orders disagree','#c39a56'),('both_wrong_fraction','Both choose negative','#b17975')]:
        v=np.array([100*r[key] for r in ranks]);axes[1].barh(range(3),v,left=left,color=color,label=label);left+=v
    axes[1].set(yticks=range(3),yticklabels=[r['method'] for r in ranks],xlim=(0,100),xlabel='Reversed-order pair outcomes (%)');axes[1].invert_yaxis()
    axes[1].legend(loc='upper center',bbox_to_anchor=(.5,-.2),ncol=1,frameon=False,fontsize=7)
    figsave(out,'rb-ranking-accuracy-consistency',fig)
    return retrieval,ranks

def tables(out,retrieval,ranks,summary):
    lines=[r'\begin{table}[t]',r'\centering\small',r'\setlength{\tabcolsep}{4pt}',r'\begin{tabular}{@{}lrr@{}}',r'\toprule',
        r'\multicolumn{3}{@{}l}{\textit{Retrieval ($n=1,367$)}} \\',r'Method & HR@15 & HR@3 \\']
    for r in retrieval:lines.append(r['method']+f' & {100*r["hr15"]:.2f} & {100*r["hr3"]:.2f}'+r' \\')
    lines += [r'\midrule',r'\multicolumn{3}{@{}l}{\textit{Generation ($n=1,367$)}} \\',r'Method & Mean MS & Median \\']
    for r,name in zip(summary,NAMES):lines.append(name+f' & {r["mean_score"]:.2f} & {r["median_score"]:.2f}'+r' \\')
    lines += [r'\midrule',r'\multicolumn{3}{@{}l}{\textit{Ranking ($n=1,323$)}} \\',r'Method & Pair acc. & Disagr. \\']
    for r in ranks:lines.append(r['method']+f' & {100*r["pair_accuracy"]:.2f} & {100*r["disagreement"]:.2f}'+r' \\')
    lines += [r'\bottomrule',r'\end{tabular}',r'\caption{ResearchBench components. Retrieval and ranking values are percentages. HR is gold-inspiration recall at the nominal 15/3-paper budgets. Generation reports 0--5 matched scores (MS). Ranking reports pairwise accuracy and order disagreement. Qwen denotes Qwen3-Embedding-4B; BM25+Qwen uses RRF60.}',r'\label{tab:researchbench}',r'\end{table}']
    (out/'tables/researchbench_results.tex').write_text('\n'.join(lines)+'\n')
    expanded=['Method,Mean matched score,Median matched score,Normalized mean percent']+[','.join(map(str,[NAMES[i],r['mean_score'],r['median_score'],r['normalized_mean_percent']])) for i,r in enumerate(summary)]
    (out/'tables/generation-metrics.csv').write_text('\n'.join(expanded)+'\n')

def study_figures(data,out):
    ratings=csvread(data/'study/item-ratings.csv');summary=csvread(data/'study/condition-summary.csv')
    agreement=csvread(data/'study/human-agreement.csv');corr=csvread(data/'study/human-llm-correlations.csv')
    differences=csvread(data/'study/within-problem-differences.csv')
    # Recompute correlations from exported exact-item means. Alpha requires raw reviews.
    def rank(values):
        order=sorted(range(len(values)),key=values.__getitem__);ranks=[0.0]*len(values);start=0
        while start<len(order):
            end=start+1
            while end<len(order) and values[order[end]]==values[order[start]]:end+=1
            for i in order[start:end]:ranks[i]=(start+end+1)/2
            start=end
        return ranks
    diagnostics=[]
    for row in corr:
        metric=row['dimension'];minimum=2 if row['analysis']=='primary_at_least_two_humans' else 1
        humans={r['item_id']:float(r['rating']) for r in ratings if r['source']=='Human' and r['dimension']==metric and r['rating'] and int(r['assessable_humans'])>=minimum}
        judge={r['item_id']:float(r['rating']) for r in ratings if r['source']==row['judge'] and r['dimension']==metric and r['rating']}
        ids=sorted(set(humans)&set(judge));x=[humans[i] for i in ids];y=[judge[i] for i in ids]
        if len(ids)!=int(row['n_items']):raise ValueError('CORRELATION_MATCHED_COHORT_DIFFERS')
        constant_human=len(set(x))<2;constant_llm=len(set(y))<2
        if row['spearman']:
            rho=float(np.corrcoef(rank(x),rank(y))[0,1])
            if not math.isclose(rho,float(row['spearman']),abs_tol=1e-12):raise ValueError('SPEARMAN_RECOMPUTATION_DIFFERS')
        elif row['status']=='constant_ratings' and not (constant_human or constant_llm):raise ValueError('UNDEFINED_CORRELATION_WITH_NONCONSTANT_INPUTS')
        diagnostics.append(dict(judge=row['judge'],analysis=row['analysis'],dimension=metric,n_items=len(ids),constant_human=constant_human,constant_llm=constant_llm,llm_distinct_values=';'.join(map(str,sorted(set(y)))),spearman=row['spearman']))
    csvwrite(out/'data/agreement-diagnostics.csv',diagnostics)
    for r in summary:
        values=[float(x['rating']) for x in ratings if (x['source'],x['condition'],x['dimension'])==(r['source'],r['condition'],r['dimension']) and x['rating']]
        if len(values)!=int(r['n']) or (values and not math.isclose(mean(values),float(r['mean']))):raise ValueError('STUDY_SUMMARY_DIFFERS')
    for name in ['item-ratings.csv','condition-summary.csv','human-agreement.csv','human-llm-correlations.csv','within-problem-differences.csv','condition-difference-summary.csv']:
        shutil.copy2(data/'study'/name,out/'data'/name)
    (out/'tables/expert_results.tex').write_text((data/'study/expert_results.tex').read_text().replace('Human expert ratings','Human ratings'))
    fig,axes=plt.subplots(1,5,figsize=(7.15,2.6),sharey=True)
    for ax,metric,title in zip(axes,METRICS,LABELS):
        for j,(source,color,marker) in enumerate(zip(SOURCES,COLORS,['o','s','^'])):
            rows=[next(r for r in summary if (r['source'],r['condition'],r['dimension'])==(source,c,metric)) for c in CONDITIONS]
            ax.errorbar(np.arange(5)+(j-1)*.14,[number(r['mean']) for r in rows],yerr=[number(r['sd']) or 0 for r in rows],
                        fmt=marker,ms=3.5,capsize=2,color=color,label='Human' if source=='Human' else source)
        ax.set(xticks=range(5),xticklabels=CONDITIONS,ylim=(.7,5.5),xlabel=title);ax.grid(axis='y',alpha=.18)
        ax.tick_params(axis='x',labelsize=6.5)
    axes[0].set_ylabel('Rating (mean ± SD)');axes[-1].legend(frameon=False,fontsize=6,loc='lower right')
    figsave(out,'study-dimension-ratings',fig)
    fig,axes=plt.subplots(1,2,figsize=(7.15,3.2))
    av=[next(r for r in agreement if r['dimension']==m) for m in METRICS]
    axes[0].barh(range(5),[number(r['ordinal_alpha']) if r['ordinal_alpha'] else np.nan for r in av],color=COLORS[0])
    axes[0].set(yticks=range(5),yticklabels=LABELS,xlim=(-.5,1),xlabel='Ordinal Krippendorff α');axes[0].axvline(0,color='gray',lw=.7)
    for i,r in enumerate(av):axes[0].text(.97,i,'n='+r['paired_items'],ha='right',va='center',transform=axes[0].get_yaxis_transform(),fontsize=7)
    for j,(source,color,marker) in enumerate(zip(SOURCES[1:],COLORS[1:],['s','^'])):
        selected=[next(r for r in corr if (r['judge'],r['analysis'],r['dimension'])==(source,'primary_at_least_two_humans',m)) for m in METRICS]
        axes[1].plot([number(r['spearman']) if r['spearman'] else np.nan for r in selected],np.arange(5)+(j-.5)*.12,
                     marker,ms=5,color=color,label=source)
        for i,r in enumerate(selected):
            if not r['spearman']:axes[1].text(.98,i+(j-.5)*.42,source+': N/A*',ha='right',va='center',transform=axes[1].get_yaxis_transform(),fontsize=9,color=color)
    axes[1].set(yticks=range(5),yticklabels=LABELS,xlim=(-1.05,1.05),ylim=(-.5,4.5),xlabel='Human–LLM Spearman ρ');axes[1].axvline(0,color='gray',lw=.7)
    axes[1].legend(frameon=False,fontsize=9,loc='upper left',bbox_to_anchor=(0,-.2),ncol=2)
    axes[1].text(0,-.42,'*Constant LLM ratings',transform=axes[1].transAxes,fontsize=9)
    figsave(out,'study-agreement',fig)
    problems=sorted({r['problem'] for r in ratings})
    for source in SOURCES:
        fig,axes=plt.subplots(1,5,figsize=(7.15,2.5),sharey=True)
        for ax,m,title in zip(axes,METRICS,LABELS):
            for j,p in enumerate(problems):
                values=[next((float(r['difference']) for r in differences if (r['source'],r['problem'],r['left'],r['right'],r['dimension'])==(source,p,'C0',c,m)),np.nan) for c in CONDITIONS[1:]]
                if any(np.isfinite(values)):ax.plot(range(4),values,'o-',color=CCOLORS[j],ms=3,lw=.9,alpha=.7)
            ax.axhline(0,color='gray',lw=.7);ax.set(xticks=range(4),xticklabels=CONDITIONS[1:],xlabel=title,ylim=(-4.2,4.2));ax.tick_params(axis='x',labelsize=9)
        axes[0].set_ylabel(('Human' if source=='Human' else source)+' change from C0');figsave(out,'study-differences-'+source.lower(),fig)
    # The helper uses the exact same hypotheses for all three sources within a condition.
    shutil.copy2(out/'data/item-ratings.csv',out/'item-ratings.csv')
    H.study_overall(out,SimpleNamespace(CONDITIONS=CONDITIONS,COLORS=CCOLORS))
    return ratings

def recorded_community_cost(row):
    """Preserve actual missing-usage evidence; absence of flags is an unknown status."""
    from decimal import Decimal
    def integer(value):
        n=Decimal(str(value).replace(',','').strip())
        if not n.is_finite() or n<0 or n!=int(n):
            raise ValueError('INVALID_RECORDED_COMMUNITY_COUNT')
        return int(n)
    raw=row.get('total_tokens')
    if raw in (None,''):
        raw=row.get('known_total_tokens')
    if raw in (None,''):
        raise ValueError('NO_RECORDED_COMMUNITY_TOKENS')
    tokens=integer(raw)
    prompt=row.get('prompt_tokens')
    completion=row.get('completion_tokens')
    # V154A_ZERO_FILLED_SPLIT: retain totals; unavailable splits are not measured zeros.
    reported_prompt=integer(prompt) if prompt not in (None,'') else None
    reported_completion=integer(completion) if completion not in (None,'') else None
    zero_filled_split=tokens>0 and reported_prompt==0 and reported_completion==0
    if zero_filled_split:
        prompt=completion=None
    if prompt not in (None,'') and completion not in (None,''):
        if integer(prompt)+integer(completion)!=tokens:
            raise ValueError('COMMUNITY_PROMPT_COMPLETION_TOTAL_MISMATCH')
    if row.get('status') and str(row['status']).upper()!='COMPLETED':
        raise ValueError('COMMUNITY_RUN_NOT_COMPLETED')
    flag=None
    for key in ('token_counts_complete','usage_complete','tokens_complete'):
        if row.get(key) not in (None,''):
            text=str(row[key]).lower()
            if text not in ('true','false','1','0'):
                raise ValueError('INVALID_USAGE_COMPLETENESS_FLAG')
            value=text in ('true','1')
            if flag is not None and flag!=value:
                raise ValueError('CONFLICTING_USAGE_COMPLETENESS_FLAGS')
            flag=value
    unknown=integer(row['unknown_usage_attempts']) if row.get('unknown_usage_attempts') not in (None,'') else None
    if flag is True and unknown is not None and unknown>0:
        raise ValueError('CONTRADICTORY_USAGE_COMPLETENESS')
    complete=False if unknown is not None and unknown>0 else flag
    if complete is None and unknown==0:
        complete=True
    return dict(recorded_tokens=tokens,tokens_complete=complete,
        completeness_status='complete' if complete is True else 'incomplete' if complete is False else 'not_reported',
        cost_is_lower_bound=complete is False,unknown_usage_attempts=unknown,
        raw_prompt_tokens=reported_prompt,raw_completion_tokens=reported_completion,
        prompt_tokens=None if zero_filled_split else reported_prompt,
        completion_tokens=None if zero_filled_split else reported_completion,
        token_split_status=('unavailable_zero_filled_columns' if zero_filled_split else
            'reported' if reported_prompt is not None and reported_completion is not None else 'not_reported'))

def cost_figures(data,out,ratings):
    # V154_RECORDED_COMMUNITY_COSTS: use CSV values; never infer missing tokens from missing flags.
    items=load(data/'study/items.private.json');published=load(data/'study/published-hypotheses.json')
    outputs={r['id']:json.loads(r['output']) for r in items}
    projection=collections.defaultdict(list)
    for r in published:projection[digest(r['scientific_projection'])].append(r)
    if len(items)!=25 or len(projection)!=25 or set(map(digest,outputs.values()))!=set(projection) or any(len(v)!=1 for v in projection.values()):
        raise ValueError('EXACT_25_SCIENTIFIC_PROJECTIONS_DO_NOT_MATCH')
    resources=csvread(data/'study/condition-synthesis-resources.csv')
    cells={(r['problem'],r['condition']):r for r in resources}
    if len(resources)!=25 or len(cells)!=25 or set(cells)!={(r['problem'],r['condition']) for r in items}:
        raise ValueError('COST_CELL_COHORT_DIFFERS')
    proof=[];costs={};metadata={}
    for r in items:
        key=(r['problem'],r['condition']);row=cells[key]
        publication=projection[digest(outputs[r['id']])][0]
        if outputs[r['id']]['research_question']!=publication['research_question']:
            raise ValueError('COST_QUESTION_DIFFERS')
        meta=recorded_community_cost(row);costs[key]=meta['recorded_tokens'];metadata[key]=meta
        proof.append(dict(item_id=r['id'],problem=r['problem'],condition=r['condition'],
            publication_output_id=publication['output_id'],scientific_projection_sha256=digest(outputs[r['id']]),
            display_sha256=r['display_sha'],**meta,cost_scope='community_only'))
    csvwrite(out/'data/study-cost-bindings.csv',proof)
    csvwrite(out/'data/study-community-resource-totals.csv',[
        dict(problem=p,condition=c,**metadata[p,c]) for p,c in sorted(costs)])
    write(out/'data/study-cost-binding-proof.json',dict(exact_unique_scientific_projection_matches=25,resource_cells=25,
        method='Exact question+hypothesis+sources equality to published scientific_projection, plus unique matching reviewed problem/condition resource cells; publication order unused.',
        published_sha256=sha(data/'study/published-hypotheses.json'),items_sha256=sha(data/'study/items.private.json'),
        resource_sha256=sha(data/'study/condition-synthesis-resources.csv'),
        accounting='Recorded community token integers are used directly. Shared native generation is excluded. Missing completeness flags do not imply a lower bound.',
        completeness_counts=dict(collections.Counter(r['completeness_status'] for r in proof))))
    lookup={(r['source'],r['problem'],r['condition']):float(r['rating']) for r in ratings if r['dimension']=='overall' and r['rating']}
    problems=sorted({r['problem'] for r in items});points=[];cohort_sizes={}
    def draw(ax,source,selected,analysis):
        if not selected:raise ValueError('NO_MATCHED_COST_COHORT '+source)
        for c,color in zip(CONDITIONS,CCOLORS):
            x=[costs[p,c] for p in selected];y=[lookup[source,p,c] for p in selected]
            avgx,avgy=mean(x),mean(y);sd=stdev(y) if len(y)>1 else None
            lower=any(metadata[p,c]['cost_is_lower_bound'] for p in selected)
            states={metadata[p,c]['completeness_status'] for p in selected}
            status='incomplete' if lower else 'complete' if states=={'complete'} else 'not_reported'
            ax.errorbar(avgx/1e6,avgy,yerr=sd,fmt='o',ms=6,mfc='white' if lower else color,color=color,capsize=3)
            offset={'C0':(5,6),'C1':(-20,10),'C2':(5,-12),'C3':(5,9),'C4':(5,6)}[c]
            ax.annotate(c+(' ≥' if lower else ''),(avgx/1e6,avgy),xytext=offset,textcoords='offset points',fontsize=8)
            points.append(dict(analysis=analysis,source=source,condition=c,n_problems=len(selected),problems=';'.join(selected),
                recorded_tokens_sum=sum(x),recorded_tokens_mean=avgx,overall_mean=avgy,overall_sd=sd,
                cost_is_lower_bound=lower,cost_completeness=status))
        ax.set(ylim=(.7,5.5),xlabel='Recorded community tokens (millions)')
        ax.plot([],[],color='none',label=source+f' (n={len(selected)})')
        ax.legend(frameon=False,handlelength=0,handletextpad=0,loc='lower right');ax.grid(alpha=.18)
    for source in SOURCES:
        selected=[p for p in problems if all((source,p,c) in lookup for c in CONDITIONS)]
        cohort_sizes[source]=len(selected)
        fig,ax=plt.subplots(figsize=(4.7,3.2));draw(ax,source,selected,'complete_within_source')
        ax.set_ylabel('Overall rating (mean ± SD)');figsave(out,'study-quality-cost-'+source.lower(),fig)
    common=[p for p in problems if all((s,p,c) in lookup for s in SOURCES for c in CONDITIONS)]
    fig,axes=plt.subplots(1,3,figsize=(7.15,3.0),sharey=True)
    for ax,s in zip(axes,SOURCES):draw(ax,s,common,'common_across_all_evaluators')
    axes[0].set_ylabel('Overall rating (mean ± SD)');figsave(out,'study-quality-cost-all-evaluators',fig)
    csvwrite(out/'data/study-quality-cost-points.csv',points)
    NOTES.append(f'Quality-cost binding: 25 exact scientific-projection matches. Common all-evaluator cost cohort is {len(common)} problems; source-specific cohorts {cohort_sizes}. Community token values are read directly from the frozen resource CSV; no lower-bound claim is inferred from absent completeness flags.')

def throughput(data,out):
    events=csvread(data/'serving/request-attempts.csv');alloc={}
    for p in sorted((data/'serving/allocations').glob('*/allocation.json')):alloc[p.parent.name]=load(p)
    pilots=[]
    for path in sorted((data/'pilot').glob('slot-*-job-*/results.json')):
        m=re.fullmatch(r'slot-(\d+)-job-(\d+)',path.parent.name);slot,job=m.groups()
        for cell in load(path):
            c=cell['concurrency_per_node'];selected=[r for r in events if r['tag'].startswith(f'pilot-j{job}-s{slot}-c{c}-')]
            if len(selected)!=cell['attempts']:raise ValueError('PILOT_TRACE_COHORT_DIFFERS')
            valid=[r for r in selected if r['usage_complete']=='True' and not r['error'] and r['finish_reason'] in ['stop','tool_calls']]
            known=[r for r in selected if r['usage_complete']=='True']
            latency=[float(r['seconds'])+float(r['queue_seconds']) for r in valid]
            ttft=[float(r['ttft_seconds']) for r in valid if r['ttft_seconds']]
            rate=sum(float(r['completion_tokens']) for r in known)/cell['cell_seconds']
            if not math.isclose(rate,cell['all_known_output_tokens_per_second']):raise ValueError('PILOT_RATE_DIFFERS')
            pilots.append(dict(slot=int(slot),job_id=job,concurrency=c,n_requests=len(selected),n_valid=len(valid),unknown_usage=len(selected)-len(known),
                cell_seconds=cell['cell_seconds'],output_tokens_per_second=rate,latency_p50=quantile(latency,.5),latency_p95=quantile(latency,.95),
                ttft_p50=quantile(ttft,.5),ttft_p95=quantile(ttft,.95)))
    csvwrite(out/'data/throughput-pilot.csv',pilots)
    fig,axes=plt.subplots(1,3,figsize=(7.15,2.75))
    for slot,color in enumerate(COLORS[:2]):
        r=sorted((p for p in pilots if p['slot']==slot),key=lambda p:p['concurrency']);x=[v['concurrency'] for v in r]
        axes[0].plot(x,[v['output_tokens_per_second'] for v in r],'o-',ms=4,lw=1.3,color=color,label=f'Node {slot}')
        for ax,key in [(axes[1],'latency'),(axes[2],'ttft')]:
            ax.plot(x,[v[key+'_p50'] for v in r],'o-',ms=3.5,color=color)
            ax.plot(x,[v[key+'_p95'] for v in r],'^--',ms=3.5,color=color)
    for ax in axes:
        ax.set_xscale('log',base=2);ax.set_xticks([16,32,64,128],labels=['16','32','64','128']);ax.set_xlabel('Requests per node');ax.grid(alpha=.18)
    axes[0].set_ylabel('Completion tokens / second');axes[0].legend(frameon=False,fontsize=7)
    axes[1].set_ylabel('Request latency (s)');axes[2].set_ylabel('TTFT after admission (s)')
    axes[1].legend(handles=[Line2D([],[],color='gray',marker='o',label='Median'),Line2D([],[],color='gray',ls='--',marker='^',label='p95')],frameon=False,fontsize=7)
    figsave(out,'rb-throughput-latency',fig)
    production=[];intervals={}
    for job,a in alloc.items():
        r=[x for x in events if x['job_id']==job and x['provider_started']=='True' and x['tag'].startswith(('gen-','official-'))]
        if not r:continue
        if any(not x['start_utc'] or not x['end_utc'] for x in r):raise ValueError('UNFINISHED_PROVIDER_INTERVAL')
        starts=[float(x['start_utc']) for x in r];ends=[float(x['end_utc']) for x in r]
        begin,finish=min(starts),max(ends);window=finish-begin
        if any(b<a for a,b in zip(starts,ends)):raise ValueError('NEGATIVE_PROVIDER_INTERVAL')
        edges=sorted([(t,1) for t in starts]+[(t,-1) for t in ends]);run=peak=0;steps=[]
        for t,change in edges:run+=change;peak=max(peak,run);steps.append(((t-begin)/3600,run))
        if run!=0:raise ValueError('UNBALANCED_PROVIDER_INTERVALS')
        known=[x for x in r if x['usage_complete']=='True'];valid=[x for x in known if not x['error'] and x['finish_reason'] in ['stop','tool_calls']]
        latency=[float(x['seconds'])+float(x['queue_seconds']) for x in valid];settings=a['settings']
        production.append(dict(job_id=job,slot=a['slot'],role=a.get('role','shared_pipeline'),task_workers=settings['task_workers'],
            client_ceiling=settings['client_limit_per_node'],sequence_slots_per_replica=settings['server_max_seqs'],provider_attempts=len(r),
            begin_utc=begin,end_utc=finish,observation_seconds=window,unknown_usage_attempts=len(r)-len(known),
            known_completion_tokens=sum(float(x['completion_tokens']) for x in known),
            output_tokens_per_second=sum(float(x['completion_tokens']) for x in known)/window,
            mean_inflight=sum(b-a for a,b in zip(starts,ends))/window,peak_inflight=peak,
            latency_p50=quantile(latency,.5),latency_p95=quantile(latency,.95)))
        intervals[job]=steps
    csvwrite(out/'data/throughput-production.csv',production)
    fig,axes=plt.subplots(1,2,figsize=(7.15,3.0))
    for r in production:
        color=COLORS[0] if r['client_ceiling']==128 else COLORS[1]
        axes[0].plot(r['mean_inflight'],r['output_tokens_per_second'],'o',ms=5,color=color,
                     mfc='white' if r['unknown_usage_attempts'] else color)
    axes[0].set(xlabel='Mean observed in-flight requests per node',ylabel='Recorded completion tokens / second',ylim=(0,1800),xlim=(0,155));axes[0].grid(alpha=.18)
    axes[0].legend(handles=[Line2D([],[],color=COLORS[0],marker='o',ls='',label='64 workers; client cap 128'),
        Line2D([],[],color=COLORS[1],marker='o',ls='',label='128/4 workers; client cap 512')],fontsize=6.5,frameon=False,loc='upper left')
    caps=sorted({r['client_ceiling'] for r in production});peaks=[max(r['peak_inflight'] for r in production if r['client_ceiling']==cap) for cap in caps]
    axes[1].bar(np.arange(len(caps))-.17,caps,.34,color='#d4dade',label='Configured ceiling')
    axes[1].bar(np.arange(len(caps))+.17,peaks,.34,color=COLORS[:2],label='Observed peak')
    for i,v in enumerate(peaks):axes[1].text(i+.17,v+8,str(v),ha='center',fontsize=8)
    axes[1].set(xticks=range(len(caps)),xticklabels=[f'Client cap {c}' for c in caps],ylabel='Requests per node',ylim=(0,560))
    axes[1].legend(frameon=False,fontsize=7);figsave(out,'rb-throughput-production',fig)
    bulk=[r for r in production if r['provider_attempts']>=5000]
    fig,axes=plt.subplots(2,1,figsize=(7.15,3.6),sharex=True)
    for ax,slot in zip(axes,[0,1]):
        for j,r in enumerate(sorted((r for r in bulk if r['slot']==slot),key=lambda r:r['begin_utc'])):
            steps=intervals[r['job_id']];x,y=zip(*steps)
            ax.step(x,y,where='post',lw=.8,color=COLORS[j],alpha=.8,label=f'{r["job_id"]} (cap {r["client_ceiling"]})')
        ax.set(ylabel=f'Node slot {slot}\nin-flight requests',ylim=(0,175));ax.grid(alpha=.18);ax.legend(frameon=False,fontsize=6,ncol=3,loc='upper right')
    axes[-1].set_xlabel('Hours since first production request in each allocation')
    figsave(out,'rb-observed-concurrency',fig)
    metric_manifest=load(data/'serving/manifest.json')
    if metric_manifest['metric_rows']==0:
        NOTES.append('No Prometheus metric samples were recorded (CSV contains only its header). Production throughput is a per-allocation recorded-token/window rate, not an instantaneous server-token counter. TTFT is reported only for the streaming pilot. Observed concurrency is reconstructed from complete provider intervals.')
    return production,alloc

def allocation_and_gpu(data,out,alloc):
    ledger=load(data/'rb/status.json')['allocation_accounting'];records=ledger['records'];csvwrite(out/'data/allocation-costs.csv',records)
    totals=collections.defaultdict(float)
    for r in records:
        role=alloc[r['job_id']].get('role','shared_pipeline');totals[role]+=r['gpu_hours']
    fig,ax=plt.subplots(figsize=(5.0,2.6));labels={'shared_pipeline':'Shared retrieval + native generation','rescue':'Native recovery','judge':'Generation judging'}
    keys=['shared_pipeline','rescue','judge'];vals=[totals[k] for k in keys]
    ax.barh(range(3),vals,color=COLORS[:3]);ax.set(yticks=range(3),yticklabels=[labels[k] for k in keys],xlabel='Recorded allocation GPU-hours',xlim=(0,max(vals)*1.2));ax.invert_yaxis()
    for i,v in enumerate(vals):ax.text(v+1,i,f'{v:.2f}',va='center')
    figsave(out,'rb-allocation-cost',fig)
    stats=[]
    for job,a in alloc.items():
        path=data/'serving/allocations'/job/'gpu.csv'
        if not path.is_file():continue
        rows=list(csv.reader(path.open()))
        valid=[r for r in rows if len(r)==5 and all(x.strip() not in ('N/A','[N/A]') for x in r[2:])]
        if valid:stats.append(dict(job_id=job,role=a.get('role','shared_pipeline'),client_ceiling=a['settings']['client_limit_per_node'],
            samples=len(valid),gpu_util_mean=mean(float(r[2]) for r in valid),memory_gib_mean=mean(float(r[3])/1024 for r in valid),
            power_w_mean=mean(float(r[4]) for r in valid)))
    csvwrite(out/'data/gpu-serving-samples-summary.csv',stats)
    fig,axes=plt.subplots(1,3,figsize=(7.15,2.9));positions=range(len(stats))
    for ax,key,label in zip(axes,['gpu_util_mean','memory_gib_mean','power_w_mean'],['Mean GPU utilization (%)','Mean allocated memory (GiB)','Mean power per GPU (W)']):
        for i,r in enumerate(stats):
            ax.plot(i,r[key],'o',ms=4,color=COLORS[0] if r['client_ceiling']==128 else COLORS[1])
        ax.set(xticks=list(positions),xticklabels=[str(i+1) for i in positions],xlabel='Allocation index',ylabel=label);ax.grid(alpha=.18)
    figsave(out,'rb-gpu-utilization',fig)
    NOTES.append('Allocation GPU-hours include startup, idle time, and all outcomes, counted once. Slurm FAILED states in rotating v147 waves include the intentional resumable exit code 75; they are not scientific-output failure counts. GPU samples are serving-period nvidia-smi observations, not allocation-wide energy measurements.')

def discipline_table(out,records,stats,matrix,disciplines):
    csvwrite(out/'data/rb-native-micro-macro.csv',[dict(system=s,n_questions=1367,n_disciplines=len(disciplines),
        micro_mean=mean(r['score'] for r in records if r['system']==s),macro_discipline_mean=float(matrix[:,j].mean())) for j,s in enumerate(SYSTEMS)])
    lines=[r'\begin{table*}[t]',r'\centering\small',r'\begin{tabular}{lrrrrr}',r'\toprule',
           r'Discipline & $n$ & Direct & CoSci & Robin & Sakana \\',r'\midrule']
    for i,d in enumerate(disciplines):
        n=next(r['n_questions'] for r in stats if r['discipline']==d)
        lines.append(d.replace('&',r'\&')+f' & {n} & '+' & '.join(f'{x:.2f}' for x in matrix[i])+r' \\')
    lines += [r'\bottomrule\end{tabular}',r'\caption{Mean Qwen3-32B matched score (0--5), using the same supplied gold-inspiration questions for all four native generators within each discipline.}',r'\label{tab:rb_disciplines}',r'\end{table*}']
    (out/'tables/rb-native-disciplines.tex').write_text('\n'.join(lines)+'\n')

def documentation(out,data,bundle,production):
    hs=load(data/'study/human-snapshot.json')
    paired_counts=', '.join(r['paired_items'] for r in csvread(data/'study/human-agreement.csv'))
    cost_points=csvread(out/'data/study-quality-cost-points.csv')
    n_common=next(r['n_problems'] for r in cost_points if r['analysis']=='common_across_all_evaluators')
    n_source={s:next(r['n_problems'] for r in cost_points if r['source']==s and r['analysis']=='complete_within_source') for s in SOURCES}
    common='Sources: the verified input ZIP; every plotted quantity has a CSV export in data/. '
    captions={
      'rb-retrieval-selection':'Pooled gold-inspiration hit ratio at the nominal first/second-round budgets of 15/3 papers from 75 candidates. Underfilled model selections are preserved by the pinned scorer; this is recall over gold inspirations, not precision or binary any-hit success.',
      'rb-retrieval-distance-analysis':'Selected/available candidate ratio per gold/negative distance class under both rounds; all four retrieval methods use the same 1,367-question cohort.',
      'rb-ranking-accuracy-consistency':'1,323 questions × 15 gold-negative pairs, each evaluated in both orders: 19,845 pairs and 39,690 directional decisions per method. Pairwise accuracy = both-correct fraction + one-half disagreement fraction. Disagreement means the chosen hypothesis changes after swapping candidate positions. Deterministic embedding/BM25 order invariance is by construction.',
      'rb-generation-quality-cost':(out/'rb-resource-caption.txt').read_text(),
      'rb-generation-resources':'Token boxplots use complete all-attempt provider-token totals only (n shown). Runtime uses accepted native-attempt wall time. Whiskers show 5th/95th percentiles; fliers are hidden. Costs include native recovery/retries, unlike a selected-successful-call-only logical token count.',
      'rb-native-disciplines-radar':'Twelve categorical discipline spokes; four method polygons, with circle/square/pentagon/triangle markers. Radius is mean matched score on a fixed 0–5 scale; no per-method normalization or polygon-area interpretation. Wide layout labels disciplines and n; column layout uses numbered spokes mapped in data/radar-spokes.csv.',
      'rb-native-disciplines-heatmap':'Mean matched score (0–5), all 12 disciplines × 4 methods; same paired questions within each discipline.',
      'rb-native-disciplines-vs-direct':'Within-discipline mean-score difference from Direct on identical questions; zero-centered symmetric color scale.',
      'rb-allocation-cost':'Whole-campaign GPU-hours counted once from allocation accounting: shared retrieval/native work, native recovery, and independent judging. Includes startup/idle/retries. Resumable exit-code-75 allocations can have Slurm FAILED states without failed scientific outputs.',
      'rb-gpu-utilization':'Means of recorded nvidia-smi GPU utilization, allocated memory, and power samples during serving. Allocation indices follow data/gpu-serving-samples-summary.csv. Blue/teal denote client ceilings 128/512 per node. These samples are not a complete energy meter or GPU-hour attribution by native method.',
      'rb-throughput-latency':'Controlled warm-service pilot on two four-GPU nodes, two TP=2 replicas per node. Same 128 requests per cell; fixed increasing concurrency order, one repetition. Throughput includes all known completion tokens divided by full cell duration, including burst drain. Latency and TTFT include normal stop and tool-call finishes. TTFT starts after router admission; latency also includes router queue time. Node cells are independently timed. p95 curves are quantiles, not confidence intervals.',
      'rb-throughput-production':'Observational production allocations, excluding pilot and Qwen-judge calls. x is time-average provider concurrency from request start/end intervals; y is all known completion tokens / full first-start to last-end window. Open markers indicate unknown usage, hence lower bounds. Workloads differ across allocations, so this is not an additional controlled concurrency sweep. Right panel compares configured request ceilings with observed peaks: 128 vs 80 and 512 vs 158.',
      'rb-observed-concurrency':'Provider requests in flight reconstructed exactly from recorded closed intervals in the six bulk allocations with ≥5,000 provider attempts. Pilot and judge calls excluded. Lines are aligned separately to each allocation’s first production request. All allocations, including tail/recovery, are retained in throughput-production.csv.',
      'study-dimension-ratings':f'Current {hs["submitted"]} submitted Human reviews across {hs.get("n_hypotheses",25)} hypotheses; paired-item counts by dimension {paired_counts}, alongside frozen Gemini and Qwen judgments. Item means are averaged across available problems. Error bars are descriptive SD across problems, not confidence intervals. Missing human cells are not zero.',
      'study-agreement':f'Ordinal alpha from the verified submitted-review export; paired-item counts by rubric dimension {paired_counts}. Human–LLM Spearman rho uses the hypothesis cohort with at least two assessable Humans, averaging all available Human ratings and is independently recomputed from exact-item means. N/A denotes constant LLM ratings, not missing judgments. Exact constants and cohorts are in data/agreement-diagnostics.csv. Reviewer-level ratings are not in this bundle; alpha is plotted from the hash-verified statistical export without truncating negative estimates.',
      'study-overall-ratings':f'Overall ratings require five dimensions within a complete review, then average assessable reviewers by exact hypothesis. The left panel uses the same hypotheses across evaluator sources within each condition, with n shown; the right panel uses paired C0/condition problems. SD is descriptive. Human coverage is {hs["submitted"]} submitted Human reviews across {hs.get("n_hypotheses",25)} hypotheses.',
      'study-quality-cost-all-evaluators':f'Same {n_common} complete problems across all five conditions and all three evaluator sources. Recorded condition-synthesis token costs are incremental beyond shared native generation and use the recorded CSV integers. Error bars are SD across these {n_common} problems.'
    }
    for s in SOURCES:
        captions['study-differences-'+s.lower()]='Per-problem paired changes from C0 for '+s+' across the five rubric dimensions. Lines represent actual matched problems; missing pairs are absent. There are at most five independent problem clusters; no significance tests are implied.'
        captions['study-quality-cost-'+s.lower()]='Same complete problem cohort across all five conditions within '+s+': n='+n_source[s]+'. Exact scientific-projection cohort and unique resource-cell keys bind costs to reviewed outputs. Recorded community tokens come directly from the resource CSV. Error bars show across-problem SD.'
    # V156_OVERALL_PANEL_CAPTIONS
    captions['study-overall-ratings-only']='Overall Human, Gemini and Qwen ratings across C0–C4, using the same hypotheses across evaluators within each condition. Error bars are SD across problems; n denotes matched problems. Human values average all assessable submitted reviews per hypothesis, then problems equally.'
    captions['study-overall-differences-only']='Paired differences from C0 within each problem, with the same matched problems across Human, Gemini and Qwen for each comparison. Error bars are SD across paired problem differences. n denotes matched problem pairs.'
    aliases={'rb-native-disciplines-annular':'rb-native-disciplines-radar'}
    for alias,target in aliases.items():
        if target not in FIGURES:continue
        for ext in ['pdf','png']:shutil.copy2(out/'figures'/(target+'.'+ext),out/'figures'/(alias+'.'+ext))
        FIGURES[alias]={'alias_of':target};captions[alias]=captions[target]+' Compatibility filename replacing the old annular layout.'
    index=[]
    for name in FIGURES:
        caption=captions.get(name,'Recomputed from the corrected frozen export.')
        index.append(dict(figure=name,pdf='figures/'+name+'.pdf',png='figures/'+name+'.png',caption=caption,alias_of=FIGURES[name].get('alias_of','')))
    csvwrite(out/'FIGURE_INDEX.csv',index)
    (out/'CAPTIONS.txt').write_text('\n\n'.join(r['figure']+'\n'+r['caption'] for r in index)+'\n')
    (out/'README.md').write_text('''# Corrected paper figures and tables

Every numerical figure uses the supplied, hash-verified results ZIP. No simulated points or hand-entered result values are used.

## Reproduce

```bash
python paper_figures.py --bundle inputs/results.zip --out reproduced
```

Requires Python 3.12 and the existing NumPy/Matplotlib plotting environment. The validated stack uses numpy 2.3.5 and matplotlib 3.10.8. The standalone generator, paper_style.py, and figure_helpers.py need no Perlmutter access, review database, model calls, or allocations. CSV outputs and deterministic PDF rendering reproduce with the recorded stack; paths/timestamps in the manifest can differ. The input ZIP preserves original source scripts and both source manifests. Use --layout wide or --layout column. Repeat --only FIGURE_STEM to export selected figures while still rebuilding data and tables.

## Metrics

Retrieval HR@15/HR@3 denotes first/second-round gold recall at nominal 15/3-paper budgets. The pinned scorer pools gold hits divided by gold candidates; it is not binary any-hit rate. Generation uses 0–5 matched scores; normalized percentage is 20 × mean score. The paper defines ranking accuracy over individual pairs and reversed orders, plus pair-level order disagreement. The released Python scorer additionally reports a majority-win overall_accuracy; that different metric is retained only in data/rb-ranking.csv.

Original reference: https://aclanthology.org/2026.findings-acl.644.pdf (Sections 4.1–4.3, Tables 2, 4–6). Pinned release scorers are in the input ZIP under sources/.

## Contents

- figures/: every figure in PDF and PNG, including all previous figure families and the requested throughput, replacement discipline radar, overall human/LLM quality, and quality-versus-cost panels.
- tables/researchbench_results.tex: compact single-column table using HR@15, HR@3, matched scores, paper pairwise ranking accuracy, and disagreement.
- tables/expert_results.tex: table using all submitted Human reviews, with actual coverage and undefined estimates.
- data/: every plotted derived numeric dataset, source statistical exports, bootstrap comparisons, costs/binding proof, and production timing summaries.
- FIGURE_INDEX.csv and CAPTIONS.txt: complete figure list, definitions, cohorts, uncertainty, and limitations.
- manifest.json: verified input archive and output hashes, code hashes, software versions, seeds, and audit notes.

The old filename rb-native-disciplines-annular is a compatibility copy of the requested radar. No old question-only generation scores are reused. The historical Robin ranking is retained on the same ranking cohort.

## Audit notes

'''+ '\n'.join('- '+n for n in NOTES)+'\n')
    summary={'generation_results':5468,'generation_questions_per_method':1367,'ranking_questions':1323,'ranking_pairs_per_method':19845,
             'reviews':load(data/'study/human-snapshot.json'),'production_peak_inflight':max(r['peak_inflight'] for r in production),
             'production_max_recorded_tokens_per_second':max(r['output_tokens_per_second'] for r in production)}
    write(out/'summary.json',summary)

def main(argv=None):
    FIGURES.clear();NOTES.clear()
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--bundle',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--layout',choices=['wide','column'],default='wide')
    p.add_argument('--only',action='append',default=[],help='Figure filename stem; repeat to render selected figures only. Statistics and tables still rebuild.')
    a=p.parse_args(argv);ONLY.clear();ONLY.update(a.only)
    if 'rb-native-disciplines-annular' in ONLY:ONLY.add('rb-native-disciplines-radar')
    if a.out.exists():raise ValueError('OUTPUT_EXISTS; choose a new snapshot directory')
    a.out.mkdir(parents=True);out=a.out.resolve()
    for name in ['figures','data','tables']:(out/name).mkdir()
    STYLE.configure(a.layout)
    plt.subplots=STYLE.subplots
    H.figsave=figsave
    with tempfile.TemporaryDirectory(prefix='merit-render-') as tmp:
        data=Path(tmp);verify_extract(a.bundle,data)
        records,summary=read_native(data,out)
        retrieval,ranks=components(data,out);tables(out,retrieval,ranks,summary)
        stats,matrix,disciplines=H.rb_supplement(out,records,{})
        if len(disciplines)!=12:raise ValueError('EXPECTED_12_DISCIPLINES')
        discipline_table(out,records,stats,matrix,disciplines)
        H.native_quality_cost(out,records)
        ratings=study_figures(data,out);cost_figures(data,out,ratings)
        production,alloc=throughput(data,out);allocation_and_gpu(data,out,alloc)
        for path in list(out.glob('*.csv')):shutil.move(str(path),out/'data'/path.name)
        documentation(out,data,a.bundle,production)
        if ONLY-set(FIGURES):raise ValueError('UNKNOWN_FIGURE_STEM: '+str(sorted(ONLY-set(FIGURES))))
        for source in ['paper_figures.py','figure_helpers.py','paper_style.py']:shutil.copy2(Path(__file__).with_name(source),out/source)
        manifest={'input_archive_sha256':sha(a.bundle),'base_manifest_sha256':sha(data/'manifest.json'),
            'serving_manifest_sha256':sha(data/'serving/manifest.json'),'python':sys.version,'numpy':np.__version__,
            'matplotlib':matplotlib.__version__,'bootstrap_seed':143,'bootstrap_replicates':2000,'bootstrap_unit':'target DOI; sample-ID fallback',
            'created_utc':datetime.now(timezone.utc).isoformat(),'figure_count':len(FIGURES),'layout':a.layout,'titles':False,'audit_notes':NOTES,
            'output_sha256':{str(f.relative_to(out)):sha(f) for f in sorted(out.rglob('*')) if f.is_file()}}
        write(out/'manifest.json',manifest)
    print('COMPLETE',out,'FIGURES',len(FIGURES),flush=True)

if __name__=='__main__':main()
