"""Plot benchmark success rate against the number of identically ordered tasks."""
import argparse
from itertools import accumulate
import json
from pathlib import Path
import sys
import time


PROJECT = Path(__file__).resolve().parents[2]
RESULTS = PROJECT / 'experiment_results'
BASELINES = RESULTS / 'admin_20261204_0155/attempt02/finalized_baselines'
sys.path.insert(0, str(PROJECT / 'WebArena'))
from summarize_results import summarize


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def plot(root, *, final, first=None):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator, PercentFormatter

    output = root / 'results/full/adaptive'
    scores = read(output / 'metrics.json') if final or first is not None else summarize(output, include_adaptive=False)
    order = read(output / 'manifest.json')['settings']['task_ids']
    tasks = scores['tasks']
    ids = [row['task_id'] for row in tasks]
    if not ids or ids != order[:len(ids)] or (final and (ids != order or not scores['complete'])):
        raise ValueError('Adaptive results must contain a consecutive, scored task prefix.')
    if first is not None:
        if not 1 <= first <= len(ids) or not scores['complete']:
            raise ValueError('A prefix figure needs a valid task count from completed results.')
        tasks, ids = tasks[:first], ids[:first]

    series = [('Adaptive', [row['success'] for row in tasks], '#00786d', '-')]
    for method, name, color, style in [('reasoningbank', 'ReasoningBank', '#2460a9', '--'),
                                       ('no_memory', 'No Memory', '#a24d19', ':')]:
        archive = read(BASELINES / method / 'metrics.json')
        if not archive['complete'] or [row['task_id'] for row in archive['tasks']] != order:
            raise ValueError(f'Unexpected scored task order for {method}.')
        series.append((name, [row['success'] for row in archive['tasks'][:len(ids)]], color, style))

    fig, ax = plt.subplots(figsize=(9, 4.9), layout='constrained')
    count = list(range(1, len(ids) + 1))
    for name, wins, color, style in series:
        curve = [total / k for k, total in zip(count, accumulate(wins), strict=True)]
        ax.plot(count, curve, color=color, linestyle=style, linewidth=2.1,
                label=f'{name}  ({curve[-1]:.2%})')
        ax.scatter(count[-1], curve[-1], color=color, s=23, zorder=3)
    title = (f'First {first} of {len(order)} tasks' if first is not None else
             f'{len(ids)}/{len(order)} tasks scored')
    ax.set_title(f'WebArena Admin | {title}', loc='left', weight='bold')
    ax.set_xlabel('Number of scored tasks in benchmark order')
    ax.set_ylabel('Cumulative benchmark success rate')
    ax.set_ylim(0, 1.03)
    ax.set_xlim(0.5, max(2, count[-1] + 0.5))
    ax.yaxis.set_major_formatter(PercentFormatter(1))
    ax.xaxis.set_major_locator(MaxNLocator(integer=True, nbins=8))
    ax.grid(axis='y', color='#dce2e8', linewidth=0.8)
    ax.spines[['top', 'right']].set_visible(False)
    ax.legend(loc='lower right', frameon=False)

    filename = (f'cumulative_sr_first_{first}.png' if first is not None else
                'cumulative_sr.png' if final else 'cumulative_sr_in_progress.png')
    destination = root / 'figures' / filename
    destination.parent.mkdir(exist_ok=True)
    fig.savefig(destination, dpi=220)
    plt.close(fig)
    print(destination, flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('root', type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--final', action='store_true')
    mode.add_argument('--wait-for-final', action='store_true')
    mode.add_argument('--first', type=int)
    args = parser.parse_args()
    root = args.root.resolve()
    if root.parent != RESULTS or not root.name.startswith('admin_adaptive_v1_full_'):
        raise ValueError('Expected an Admin Adaptive experiment directory.')
    if args.wait_for_final:
        status_path = root / 'logs/full-adaptive.status.json'
        while read(status_path)['state'] != 'complete':
            time.sleep(30)
    plot(root, final=args.final or args.wait_for_final, first=args.first)


if __name__ == '__main__':
    main()
