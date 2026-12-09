"""Shared paper style: title-free vector figures at single/two-column widths."""
import math
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.text import Text

LAYOUT = 'wide'
_subplots = plt.subplots


def configure(layout='wide'):
    global LAYOUT
    if layout not in ('wide', 'column'):
        raise ValueError('layout must be wide or column')
    LAYOUT = layout
    plt.rcParams.update({
        'font.family': 'DejaVu Sans', 'font.size': 10.5,
        'axes.labelsize': 11, 'xtick.labelsize': 9.5,
        'ytick.labelsize': 9.5, 'legend.fontsize': 9.5,
        'axes.spines.top': False, 'axes.spines.right': False,
        'pdf.fonttype': 42, 'ps.fonttype': 42,
        'lines.linewidth': 1.4,
    })


def subplots(nrows=1, ncols=1, **kwargs):
    """Keep panel order, stacking crowded panels for a single-column export."""
    size = kwargs.pop('figsize', (7.15, 3.2))
    n = nrows * ncols
    if kwargs.get('subplot_kw', {}).get('projection') == 'polar':
        return _subplots(nrows, ncols, figsize=(7.15, 6.7) if LAYOUT == 'wide' else (3.45, 3.8), **kwargs)
    if LAYOUT == 'column':
        rows, cols = ((math.ceil(n / 2), 2) if n >= 5 else (n, 1))
        height = max(size[1] if n == 1 else 0, 2.6, rows * (2.2 if cols == 2 else 2.6))
        fig, axes = _subplots(rows, cols, figsize=(3.45, height), **kwargs)
        flat = np.asarray(axes).reshape(-1)
        for ax in flat[n:]:
            ax.set_visible(False)
        for ax in flat[:n]:
            ax.tick_params(labelleft=True)
        return fig, (flat[0] if n == 1 else flat[:n])
    return _subplots(nrows, ncols, figsize=(7.15, max(size[1], 3.1 if ncols >= 3 else 3.2)), **kwargs)


def finish(fig, name=''):
    """Apply explicit larger text sizes without changing numbers or missingness."""
    fig.suptitle('')
    for ax in fig.axes:
        ax.set_title('')
        ax.set_title('', loc='left')
        ax.set_title('', loc='right')
        ax.xaxis.label.set_fontsize(11 if LAYOUT == 'wide' else 10)
        ax.yaxis.label.set_fontsize(11 if LAYOUT == 'wide' else 10)
    if LAYOUT == 'column':
        if name in ('rb-native-disciplines-heatmap', 'rb-native-disciplines-vs-direct'):
            ax = fig.axes[0]
            labels = [t.get_text().split(' (n=')[0] for t in ax.get_yticklabels()]
            short = {'Environmental Science': 'Environment', 'Material Science': 'Materials'}
            ax.set_yticks(range(len(labels)), [f'{i+1}: '+short.get(t,t) for i,t in enumerate(labels)])
            ax.tick_params(axis='x', labelrotation=40)
        if name == 'rb-observed-concurrency':
            for ax in fig.axes:
                handles, labels = ax.get_legend_handles_labels()
                ax.legend(handles, labels, ncol=1, loc='lower left', frameon=False, fontsize=9)
        if name == 'rb-allocation-cost':
            ax = fig.axes[0]
            ax.set_yticks(range(3), ['Shared retrieval +\nnative generation', 'Native recovery', 'Generation judging'])
            ax.set_xlabel('Allocated GPU-hours')
        if name == 'rb-throughput-production':
            fig.axes[0].set_xlabel('Mean requests in flight / node')
        if name == 'rb-native-disciplines-radar':
            ax = fig.axes[0]
            handles, labels = ax.get_legend_handles_labels()
            if ax.get_legend(): ax.get_legend().remove()
            fig.legend(handles, labels, ncol=2, loc='lower center', frameon=False, fontsize=9)
    for item in fig.findobj(match=Text):
        if item.get_text():
            item.set_text(item.get_text().replace('ROBIN', 'Robin').replace('Experts', 'Human').replace('experts', 'human reviewers'))
            item.set_fontsize(max(item.get_fontsize(), 9.5 if LAYOUT == 'wide' else 9))
    rect=(0,.16,1,1) if LAYOUT=='column' and name=='rb-native-disciplines-radar' else (0,0,1,1)
    fig.tight_layout(pad=.85, w_pad=1.4, h_pad=1.7, rect=rect)
