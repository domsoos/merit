import csv,io,math,collections,textwrap
from pathlib import Path
from statistics import mean,median,stdev
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import paper_style as STYLE
SYSTEMS=["direct","cosci","robin","sakana"]
NAMES=["Direct","CoSci","Robin","Sakana"]
COLORS=["#426886","#458e8a","#9c8268","#887ca3"]
MARKERS=["o","s","p","^"]

def csvread(path):
    with open(path,newline="") as f:return list(csv.DictReader(f))

def csvwrite(path,records):
    records=list(records);fields=list(dict.fromkeys(k for r in records for k in r))
    with Path(path).open('w',newline='') as f:
        w=csv.DictWriter(f,fields);w.writeheader();w.writerows(records)

def number(x):return None if x in ('',None) else float(x)

def figsave(out,name,fig):
    fig.tight_layout()
    for ext in ('pdf','png'):fig.savefig(out/(name+'.'+ext),dpi=300,bbox_inches='tight',facecolor='white')
    plt.close(fig);print('FIGURE:',name,flush=True)

def rb_supplement(out,records,components):
    by={(r['sample_id'],r['system']):r for r in records};groups=collections.defaultdict(set)
    for r in records:groups[r['discipline']].add(r['sample_id'])
    disciplines=sorted(groups,key=str.casefold);stats=[];matrix=[]
    for d in disciplines:
        line=[]
        for s in SYSTEMS:
            values=[by[i,s]['score'] for i in sorted(groups[d])]
            line.append(mean(values));stats.append(dict(discipline=d,system=s,n_questions=len(values),
                mean_score=mean(values),median_score=median(values),sd_score=stdev(values) if len(values)>1 else None))
        matrix.append(line)
    matrix=np.array(matrix);csvwrite(out/'rb-native-by-discipline.csv',stats)
    theta=np.linspace(0,2*np.pi,len(disciplines),endpoint=False);closed=np.r_[theta,theta[0]]
    fig,ax=plt.subplots(figsize=(8.2,7.6),subplot_kw={'projection':'polar'})
    ax.set_theta_offset(np.pi/2);ax.set_theta_direction(-1);ax.set_ylim(0,5)
    ax.set_yticks([1,2,3,4,5]);ax.set_yticklabels(['1','2','3','4','5'],fontsize=8,color='#606060')
    ax.set_rlabel_position(15);ax.grid(color='#d9dfe3',lw=.65);ax.spines['polar'].set_color('#aab3b9')
    labels=[str(i+1) for i in range(len(disciplines))] if STYLE.LAYOUT=='column' else [textwrap.fill(d.replace('_',' '),18)+f'\n(n={len(groups[d])})' for d in disciplines]
    ax.set_xticks(theta);ax.set_xticklabels(labels,fontsize=9.5)
    csvwrite(out/'radar-spokes.csv',[dict(spoke=i+1,discipline=d,n_questions=len(groups[d])) for i,d in enumerate(disciplines)])
    for label,angle in zip(ax.get_xticklabels(),theta):
        label.set_ha('left' if np.sin(angle)>.3 else 'right' if np.sin(angle)<-.3 else 'center')
    ax.tick_params(axis='x',pad=17)
    for j,(name,color,marker) in enumerate(zip(NAMES,COLORS,MARKERS)):
        ax.plot(closed,np.r_[matrix[:,j],matrix[0,j]],color=color,marker=marker,ms=5,lw=1.3,label=name)
    ax.legend(loc='lower center',bbox_to_anchor=(.5,-.23),ncol=4,frameon=False)
    ax.set_title('Generation reference-match score by discipline',pad=35,fontsize=12)
    figsave(out,'rb-native-disciplines-radar',fig)
    for values,names,name,delta in [(matrix,NAMES,'rb-native-disciplines-heatmap',False),
                                   (matrix[:,1:]-matrix[:,[0]],NAMES[1:],'rb-native-disciplines-vs-direct',True)]:
        bound=max(.1,float(abs(values).max()))
        fig,ax=plt.subplots(figsize=(6.7,.34*len(disciplines)+1.4))
        im=ax.imshow(values,aspect='auto',cmap='RdBu' if delta else 'viridis',vmin=-bound if delta else 0,vmax=bound if delta else 5)
        ax.set(xticks=range(len(names)),xticklabels=names,yticks=range(len(disciplines)),
               yticklabels=[d+f' (n={len(groups[d])})' for d in disciplines])
        for i,j in np.ndindex(values.shape):
            v=values[i,j];white=abs(v)>bound*.55 if delta else v<2.7
            ax.text(j,i,f'{v:+.2f}' if delta else f'{v:.2f}',ha='center',va='center',fontsize=8,color='white' if white else '#17202a')
        fig.colorbar(im,ax=ax,label='Mean difference from Direct' if delta else 'Mean reference-match score (0–5)')
        figsave(out,name,fig)
    return stats,matrix,disciplines


def native_quality_cost(out,records):
    """Full-cohort quality with recorded campaign costs; retries stay charged."""
    grouped=collections.defaultdict(list)
    for r in records:
        if r['system']=='direct':grouped[r['cluster_id']].append(r['sample_id'])
    by={(r['sample_id'],r['system']):r for r in records}
    groups=[grouped[k] for k in sorted(grouped)]
    sums=np.array([[sum(by[i,s]['score'] for i in ids) for s in SYSTEMS] for ids in groups])
    counts=np.array([len(ids) for ids in groups]);rng=np.random.default_rng(143)
    boot=np.array([sums[ix].sum(axis=0)/counts[ix].sum() for ix in rng.integers(0,len(groups),size=(2000,len(groups)))])
    fig,axes=plt.subplots(1,2,figsize=(8.4,3.4));summaries=[]
    for j,(s,name,color,marker) in enumerate(zip(SYSTEMS,NAMES,COLORS,MARKERS)):
        selected=[r for r in records if r['system']==s];y=mean(r['score'] for r in selected)
        lo,hi=np.quantile(boot[:,j],[.025,.975]);error=[[max(0,y-lo)],[max(0,hi-y)]]
        for ax,key in zip(axes,['known_campaign_tokens','wall_minutes']):
            values=[number(r[key]) for r in selected if number(r[key]) is not None]
            if len(values)!=len(selected):continue
            lower=key=='known_campaign_tokens' and any(str(r['tokens_complete']).lower()!='true' for r in selected)
            x=mean(values);ax.errorbar(x,y,yerr=error,fmt=marker,color=color,mfc='white' if lower else color,ms=7,capsize=3)
            ax.annotate(name+(' ≥' if lower else ''),(x,y),xytext=(5,6),textcoords='offset points',fontsize=8)
        summaries.append(dict(system=s,n_questions=len(selected),mean_score=y,
            mean_known_campaign_tokens=mean(r['known_campaign_tokens'] for r in selected) if all(r['known_campaign_tokens'] is not None for r in selected) else None,
            questions_with_incomplete_usage=sum(str(r['tokens_complete']).lower()!='true' for r in selected),
            mean_selected_native_wall_minutes=mean(r['wall_minutes'] for r in selected)))
    axes[0].set_xlabel('Campaign tokens / question\n(including retries)')
    axes[1].set_xlabel('Accepted native runtime (min)')
    for ax in axes:ax.set(ylim=(0,5),ylabel='Mean matched score (0–5)');ax.grid(alpha=.18)
    axes[0].set_xscale('log');figsave(out,'rb-generation-quality-cost',fig)
    fig,axes=plt.subplots(1,2,figsize=(8.4,3.3))
    for ax,key in zip(axes,['total_tokens','wall_minutes']):
        values=[[r[key] for r in records if r['system']==s and r[key] is not None] for s in SYSTEMS]
        ax.boxplot(values,tick_labels=[n+f'\nn={len(v)}' for n,v in zip(NAMES,values)],showfliers=False,whis=(5,95))
        ax.grid(axis='y',alpha=.18)
        if all(v and min(v)>0 for v in values):ax.set_yscale('log')
    axes[0].set_ylabel('Tokens / question\n(complete campaign usage)')
    axes[1].set_ylabel('Accepted native runtime (min)')
    figsave(out,'rb-generation-resources',fig);csvwrite(out/'rb-campaign-quality-cost-summary.csv',summaries)
    (out/'rb-resource-caption.txt').write_text(
        'RB campaign token totals count every provider attempt for a native sample, including failed '
        'attempts and recovery; transport-cache replays are not charged again. The quality-cost plot '
        'uses all questions and marks a mean recorded token lower bound with an open marker and ≥ '
        'when any question has incomplete usage. Its quality bars are 95% DOI-cluster bootstrap '
        'intervals (2,000 replicates, seed 143), with sample-ID fallback. Runtime is the selected accepted '
        'native attempt wall time, including queuing. Token boxplots use only complete totals and '
        'disclose n; runtime boxplots use recorded successful native runtimes. Whiskers show the '
        '5th and 95th percentiles. Native logical usage is retained separately in the data export. '
        'Shared allocation GPU-hours include idle time/startup and are not attributed to methods '
        'by multiplying concurrent request latencies by GPU count.\n')

def study_overall(out,A):
    ratings=csvread(out/'item-ratings.csv');lookup={}
    for r in ratings:
        if r['dimension']=='overall' and number(r['rating']) is not None:
            lookup[r['source'],r['problem'],r['condition']]=number(r['rating'])
    sources=['Human','Gemini','Qwen'];problems=sorted({r['problem'] for r in ratings});conditions=A.CONDITIONS
    rows=[];fig,axes=plt.subplots(1,2,figsize=(9.3,3.4))
    for j,(source,color,marker) in enumerate(zip(sources,COLORS,['o','s','^'])):
        xs=[];ys=[];errors=[]
        for k,c in enumerate(conditions):
            matched=[p for p in problems if all((s,p,c) in lookup for s in sources)]
            values=[lookup[source,p,c] for p in matched]
            avg=mean(values) if values else None;sd=stdev(values) if len(values)>1 else None
            rows.append(dict(source=source,condition=c,n_matched_problems=len(values),mean=avg,sd=sd))
            xs.append(k+(j-1)*.13);ys.append(avg if avg is not None else np.nan);errors.append(sd if sd is not None else 0)
        axes[0].errorbar(xs,ys,yerr=errors,fmt=marker+'-',color=color,ms=5,capsize=3,label=source)
        effects=[]
        for c in conditions[1:]:
            matched=[p for p in problems if all((s,p,k) in lookup for s in sources for k in ['C0',c])]
            values=[lookup[source,p,c]-lookup[source,p,'C0'] for p in matched]
            effects.append((mean(values) if values else np.nan,stdev(values) if len(values)>1 else 0,len(values)))
        axes[1].errorbar(np.arange(4)+(j-1)*.13,[r[0] for r in effects],yerr=[r[1] for r in effects],
                         fmt=marker+'-',color=color,ms=5,capsize=3)
    coverage={r['condition']:r['n_matched_problems'] for r in rows if r['source']=='Human'}
    axes[0].set(xticks=range(5),xticklabels=[c+f'\n(n={coverage[c]})' for c in conditions],ylim=(.7,5.3),ylabel='Overall rating (1–5)',title='Same hypotheses across evaluator sources')
    axes[0].legend(frameon=False,fontsize=8)
    paired_n={c:sum(all((s,p,k) in lookup for s in sources for k in ['C0',c]) for p in problems) for c in conditions[1:]}
    axes[1].set(xticks=range(4),xticklabels=[c+f'\n(n={paired_n[c]})' for c in conditions[1:]],ylim=(-4.2,4.2),ylabel='Paired rating difference from C0',title='Within-problem comparisons')
    axes[1].axhline(0,color='#8c969e',lw=.8)
    for ax in axes:ax.grid(axis='y',alpha=.18)
    csvwrite(out/'study-overall-matched.csv',rows);figsave(out,'study-overall-ratings',fig)

    # V156_SEPARATE_OVERALL_PANELS
    paired_rows=[]
    for kind,name in [('ratings','study-overall-ratings-only'),
                      ('differences','study-overall-differences-only')]:
        separate,ax=plt.subplots(figsize=(4.7,3.2))
        for j,(source,color,marker) in enumerate(zip(sources,COLORS,['o','s','^'])):
            if kind=='ratings':
                selected=[r for r in rows if r['source']==source]
                xs=np.arange(5)+(j-1)*.13
                ys=[r['mean'] if r['mean'] is not None else np.nan for r in selected]
                errors=[r['sd'] if r['sd'] is not None else 0 for r in selected]
            else:
                xs=np.arange(4)+(j-1)*.13;ys=[];errors=[]
                for condition in conditions[1:]:
                    matched=[p for p in problems if all((s,p,c) in lookup
                             for s in sources for c in ['C0',condition])]
                    values=[lookup[source,p,condition]-lookup[source,p,'C0'] for p in matched]
                    avg=mean(values) if values else np.nan
                    sd=stdev(values) if len(values)>1 else 0
                    ys.append(avg);errors.append(sd)
                    paired_rows.append(dict(source=source,condition=condition,
                        n_matched_problems=len(matched),mean_difference=avg,
                        sd=stdev(values) if len(values)>1 else None))
            ax.errorbar(xs,ys,yerr=errors,fmt=marker+'-',color=color,ms=5,capsize=3,label=source)
        if kind=='ratings':
            ax.set(xticks=range(5),xticklabels=[c+f'\n(n={coverage[c]})' for c in conditions],
                   ylim=(.7,5.3),ylabel='Overall rating (1–5)')
        else:
            ax.set(xticks=range(4),xticklabels=[c+f'\n(n={paired_n[c]})' for c in conditions[1:]],
                   ylim=(-4.2,4.2),ylabel='Paired rating difference from C0')
            ax.axhline(0,color='#8c969e',lw=.8)
        ax.legend(frameon=False,fontsize=9,ncol=3,loc='upper center',bbox_to_anchor=(.5,1.14))
        ax.grid(axis='y',alpha=.18)
        figsave(out,name,separate)
    csvwrite(out/'study-overall-paired-effects.csv',paired_rows)

