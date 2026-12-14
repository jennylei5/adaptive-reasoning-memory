"""Bounded console views of this project's post-hoc baseline analysis."""
import argparse
import json
from pathlib import Path
import re

BASE = Path(__file__).resolve().parents[2] / 'experiment_results/admin_20261204_0155'
ROOT = BASE / 'baseline_analysis'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


parser = argparse.ArgumentParser()
parser.add_argument('tasks', nargs='*', type=int)
parser.add_argument('--group')
parser.add_argument('--detail', action='store_true')
parser.add_argument('--bank', action='store_true')
parser.add_argument('--references', action='store_true')
parser.add_argument('--short', action='store_true')
parser.add_argument('--tree-pattern')
parser.add_argument('--compact', action='store_true')
args = parser.parse_args()
pairs = read(ROOT / 'paired_tasks.json')
selected = [p for p in pairs if (p['task_id'] in args.tasks if args.tasks else p['paired_outcome'] == args.group)]
bank = {int(r['task_id']): r for r in map(json.loads, (BASE / 'attempt02/results/full/reasoningbank/memory/shopping_admin.jsonl').read_text(encoding='utf-8').splitlines())}
for pair in selected:
    tid = pair['task_id']
    print('\nTASK', tid, 'TEMPLATE', pair['template_id'], pair['intent'])
    print('OUTCOME', pair['paired_outcome'], 'STEPS', pair['rb_steps'], pair['nm_steps'], 'SELFJUDGE', pair['rb_self_judge'])
    if not args.compact:
        print('SELFJUDGE_REASON', pair['rb_self_judge_thoughts'])
    if args.references:
        config = read(BASE / f'attempt02/configs/reasoningbank/{tid}.json')
        print('OFFLINE_REFERENCE_ONLY', json.dumps(config['eval'], ensure_ascii=False)[:350] if args.compact else json.dumps(config['eval'], ensure_ascii=False))
    for method in ('reasoningbank', 'no_memory'):
        target = ROOT / f'trajectories/{method}/webarena.{tid}.json'
        if target.exists():
            data = read(target)
            print(method, 'retrieved', data['retrieved_source_candidates'], 'FLAGS', data['flags'] if not args.compact else {'errors': data['flags']['action_error_observations']})
            for step in (data['steps'][-3:] if args.compact else data['steps'][-4:] if args.short else data['steps']):
                print(' S', step['step'], step['action'], '|', '; '.join(step['action_target_labels']))
                if step['last_action_error'] and not args.compact:
                    print(' ERROR', step['last_action_error'][:500])
                if args.detail:
                    print(' THINK', step['think'] or step['assistant_output'][:2000])
            if args.tree_pattern:
                print('FINAL_TREE_MATCHES', '\n'.join(line for line in data['final_axtree'].splitlines()
                      if re.search(args.tree_pattern, line, re.I))[:16000])
        elif method == 'reasoningbank':
            sequence = list(enumerate(zip(bank[tid]['think_list'], bank[tid]['action_list'])))
            for i, (think, action) in (sequence[-4:] if args.short else sequence):
                print(' S', i, action)
                if args.detail:
                    print(' THINK', think)
    if args.bank:
        print('NEW_MEMORY', '\n'.join(bank[tid]['memory_items']))
