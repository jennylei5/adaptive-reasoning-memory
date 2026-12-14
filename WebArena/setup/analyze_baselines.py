"""Post-hoc, read-only analysis of the two completed Admin baselines.

Writes derived artifacts in baseline_analysis, never edits recorded episodes or banks.
--trajectories needs the project's WSL venv to deserialize trusted BrowserGym records.
No LLM/embedding calls and no benchmark reruns are made by this script.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path
import re
from statistics import mean, median

PROJECT = Path(__file__).resolve().parents[2]
METHODS = ('reasoningbank', 'no_memory')


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def avg(values):
    return mean(values) if values else None


def describe(values):
    return {'n': len(values), 'mean': avg(values), 'median': median(values) if values else None,
            'min': min(values) if values else None, 'max': max(values) if values else None}


def stats(rows):
    n = len(rows)
    return {'n': n, 'successes': sum(row['success'] for row in rows),
            'sr_percent': 100 * sum(row['success'] for row in rows) / n if n else None,
            'steps': describe([row['steps'] for row in rows]),
            'success_steps': describe([row['steps'] for row in rows if row['success']]),
            'failure_steps': describe([row['steps'] for row in rows if not row['success']])}


def trajectory(folder, bank, tid):
    import pickle
    steps = []
    system = ''
    final_tree = ''
    for path in sorted(folder.glob('step_*.pkl.gz'), key=lambda p: int(p.name.split('_')[1].split('.')[0])):
        with gzip.open(path, 'rb') as handle:
            step = pickle.load(handle)
        obs = step.obs or {}
        ai = step.agent_info or {}
        messages = ai.get('chat_messages', [])
        if not system and messages:
            system = str(messages[0])
        action = step.action
        tree = str(obs.get('axtree_txt', ''))
        bids = re.findall(r"(?:click|fill|select_option|check|uncheck|focus)\(['\"]([^'\"]+)", action or '')
        labels = [line.strip() for line in tree.splitlines()
                  if any(re.search(r'\[' + re.escape(bid) + r'\]', line) for bid in bids)]
        output = str(messages[2]) if len(messages) > 2 else ''
        steps.append({'step': step.step, 'action': action, 'think': ai.get('think', ''),
            'assistant_output': output, 'url': obs.get('url'),
            'action_target_labels': labels, 'last_action_error': obs.get('last_action_error', ''),
            'reward': step.reward, 'terminated': step.terminated, 'truncated': step.truncated,
            'n_retry': ai.get('n_retry'), 'tree_sha256': hashlib.sha256(tree.encode()).hexdigest(),
            'tree_characters': len(tree), 'stats': step.stats})
        final_tree = tree
    candidates = []
    if '# Memory Item' in system:
        for source in bank:
            block = '\n\n'.join(source['memory_items']).strip()
            if block and block in system and int(source['task_id']) < tid:
                candidates.append(int(source['task_id']))
    actions = [s['action'] for s in steps if s['action']]
    errors = [s for s in steps if s['last_action_error']]
    final_actions = [a for a in actions if 'send_msg_to_user(' in a]
    repeated = sum(a == b for a, b in zip(actions, actions[1:]))
    payload = system[system.find('# Memory Item'):].strip() if '# Memory Item' in system else ''
    return {'task_id': tid, 'retrieved_source_candidates': candidates,
            'memory_present': bool(payload), 'memory_characters': len(payload),
            'first_system_prompt': system, 'steps': steps, 'final_axtree': final_tree,
            'final_messages_actions': final_actions,
            'flags': {'saved_steps': len(steps), 'recorded_actions': len(actions),
                'action_error_observations': len(errors), 'consecutive_identical_action_pairs': repeated,
                'error_types': dict(Counter((s['last_action_error'].splitlines() or [''])[0] for s in errors)),
                'memory_mentions': sum(bool(re.search(r'\bmemory\b', s['assistant_output'], re.I)) for s in steps)}}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=PROJECT / 'experiment_results/admin_20261204_0155/attempt02')
    parser.add_argument('--trajectories', action='store_true')
    args = parser.parse_args()
    root = args.root.resolve()
    if not root.is_relative_to(PROJECT / 'experiment_results'):
        raise ValueError('Only this project experiment can be analyzed')
    output = root.parent / 'baseline_analysis'
    output.mkdir(exist_ok=True)
    metrics = {m: read(root / f'finalized_baselines/{m}/metrics.json') for m in METHODS}
    if not all(x['complete'] and x['completed'] == 182 for x in metrics.values()):
        raise ValueError('Both full baselines must have been finalized first')
    by_id = {m: {r['task_id']: r for r in metrics[m]['tasks']} for m in METHODS}
    ids = sorted(by_id[METHODS[0]])
    assert ids == sorted(by_id[METHODS[1]])
    configs = {tid: read(root / f'configs/reasoningbank/{tid}.json') for tid in ids}
    bank = [json.loads(line) for line in (root / 'results/full/reasoningbank/memory/shopping_admin.jsonl').read_text(encoding='utf-8').splitlines() if line]
    bank_by_id = {int(r['task_id']): r for r in bank}
    groups = defaultdict(list)
    pairs = []
    for index, tid in enumerate(ids):
        rb, nm = by_id['reasoningbank'][tid], by_id['no_memory'][tid]
        outcome = ('both_success' if rb['success'] and nm['success'] else 'rb_only_success' if rb['success']
                   else 'nm_only_success' if nm['success'] else 'both_failure')
        groups[outcome].append(tid)
        judge = read(root / f'results/full/reasoningbank/webarena.{tid}/qwen3.7-flash_autoeval.json')[0]
        pairs.append({'task_id': tid, 'order_index': index + 1,
            'template_id': configs[tid]['intent_template_id'], 'intent': configs[tid]['intent'],
            'rb_success': rb['success'], 'nm_success': nm['success'], 'paired_outcome': outcome,
            'rb_steps': rb['steps'], 'nm_steps': nm['steps'], 'step_delta_rb_minus_nm': rb['steps'] - nm['steps'],
            'rb_self_judge': bool(judge['rm']), 'rb_self_judge_thoughts': judge.get('thoughts', ''),
            'new_items': len(bank_by_id[tid]['memory_items'])})
    out = {'generated_utc': datetime.now(timezone.utc).isoformat(), 'scope': '182 original WebArena Admin tasks, one online run per method; post-hoc analysis',
           'read_only_analysis': True, 'api_calls': 0, 'methods': {m: stats(metrics[m]['tasks']) for m in METHODS},
           'paired_groups': {}, 'self_judge': {}, 'templates': [], 'technical_sensitivity': {}}
    for name, taskids in groups.items():
        out['paired_groups'][name] = {'task_ids': taskids, 'n': len(taskids),
            **{m: stats([by_id[m][tid] for tid in taskids]) for m in METHODS}}
    for truth in (True, False):
        for pred in (True, False):
            name = ('true_' if truth == pred else 'false_') + ('positive' if pred else 'negative')
            selected = [p['task_id'] for p in pairs if p['rb_success'] == truth and p['rb_self_judge'] == pred]
            out['self_judge'][name] = {'n': len(selected), 'task_ids': selected,
                'items': sum(len(bank_by_id[tid]['memory_items']) for tid in selected)}
    template_ids = sorted({p['template_id'] for p in pairs})
    for template in template_ids:
        tids = [p['task_id'] for p in pairs if p['template_id'] == template]
        out['templates'].append({'template_id': template, 'intent_template': configs[tids[0]]['intent_template'],
            'task_ids': tids, **{m: stats([by_id[m][tid] for tid in tids]) for m in METHODS}})
    interventions = [209, 491, 541, 543, 547, 548, 782]
    out['technical_sensitivity'] = {'excluded_ids': interventions,
        'note': 'Descriptive sensitivity only. Excluding tasks does not undo downstream site/bank effects.',
        **{m: stats([row for row in metrics[m]['tasks'] if row['task_id'] not in interventions]) for m in METHODS}}
    out['chronological_bins'] = [{'start_index': start + 1, 'end_index': min(start + 30, 182),
        **{m: stats([by_id[m][tid] for tid in ids[start:start + 30]]) for m in METHODS}} for start in range(0, 182, 30)]
    item_rows = []
    for experience in bank:
        tid = int(experience['task_id'])
        for i, text in enumerate(experience['memory_items']):
            title = re.search(r'^##\s*Title\s*:?\s*(.*)$', text, re.M)
            item_rows.append({'source_task_id': tid, 'item_index': i + 1,
                'source_benchmark_success': by_id['reasoningbank'][tid]['success'],
                'source_self_judge_success': experience['status'] == 'success',
                'title': title.group(1) if title else '', 'text': text,
                'normalized_body': re.sub(r'\s+', ' ', re.sub(r'^# Memory Item[^\n]*\n', '', text).lower()).strip()})
    duplicates = defaultdict(list)
    for row in item_rows:
        duplicates[row['normalized_body']].append([row['source_task_id'], row['item_index']])
    out['bank'] = {'experiences': len(bank), 'items': len(item_rows),
        'items_per_experience': dict(Counter(len(r['memory_items']) for r in bank)),
        'characters_per_item': describe([len(r['text']) for r in item_rows]),
        'exact_normalized_duplicate_groups': [g for g in duplicates.values() if len(g) > 1],
        'explicit_thoughts': {'trajectory_entries': sum(len(r['think_list']) for r in bank),
            'nonempty': sum(bool(t.strip()) for r in bank for t in r['think_list'])},
        'self_judged_success_experiences': sum(r['status'] == 'success' for r in bank)}
    dump(output / 'memory_items.json', item_rows)
    for row in item_rows:
        row.pop('normalized_body')
    retrieval_rows = []
    trajectory_stats = {}
    if args.trajectories:
        for method in METHODS:
            method_data = []
            for index, tid in enumerate(ids):
                target = output / f'trajectories/{method}/webarena.{tid}.json'
                if target.exists():
                    data = read(target)
                else:
                    data = trajectory(root / f'results/full/{method}/webarena.{tid}', bank, tid)
                    dump(target, data)
                flags = data['flags']
                result = {**by_id[method][tid], **flags,
                          'memory_present': data['memory_present'], 'memory_characters': data['memory_characters']}
                method_data.append(result)
                if method == 'reasoningbank':
                    sources = data['retrieved_source_candidates']
                    record = {'task_id': tid, 'memory_present': data['memory_present'], 'source_candidates': sources,
                              'memory_characters': data['memory_characters'], 'success': result['success']}
                    if len(sources) == 1:
                        source = sources[0]
                        record.update(source_task_id=source,
                            same_template=configs[tid]['intent_template_id'] == configs[source]['intent_template_id'],
                            source_benchmark_success=by_id[method][source]['success'],
                            source_self_judge_success=bank_by_id[source]['status'] == 'success')
                        pair = next(p for p in pairs if p['task_id'] == tid)
                        pair.update(retrieved_source_task_id=source, same_template_source=record['same_template'],
                                    retrieved_source_benchmark_success=record['source_benchmark_success'])
                    retrieval_rows.append(record)
                if (index + 1) % 10 == 0 or index == len(ids) - 1:
                    print(json.dumps({'method': method, 'trajectories': index + 1, 'of': len(ids)}, ensure_ascii=False), flush=True)
            trajectory_stats[method] = {
                'at_30_steps': [r['task_id'] for r in method_data if r['steps'] == 30],
                'failures_at_30_steps': [r['task_id'] for r in method_data if not r['success'] and r['steps'] == 30],
                'successes_with_action_error': [r['task_id'] for r in method_data if r['success'] and r['action_error_observations']],
                'failures_with_action_error': [r['task_id'] for r in method_data if not r['success'] and r['action_error_observations']],
                'all_error_observations': sum(r['action_error_observations'] for r in method_data),
                'consecutive_identical_action_pairs': sum(r['consecutive_identical_action_pairs'] for r in method_data),
                'per_task': method_data}
        out['trajectory_stats'] = trajectory_stats
        out['retrieval'] = {'per_task': retrieval_rows,
            'unmatched_or_ambiguous': [r for r in retrieval_rows if r['memory_present'] and len(r['source_candidates']) != 1],
            'no_memory_tasks': [r['task_id'] for r in retrieval_rows if not r['memory_present']],
            'counts_by_source': dict(Counter(r['source_task_id'] for r in retrieval_rows if 'source_task_id' in r)),
            'by_source_type': {}}
        for field in ('same_template', 'source_benchmark_success', 'source_self_judge_success'):
            out['retrieval']['by_source_type'][field] = {}
            for value in (True, False):
                selected = [r for r in retrieval_rows if r.get(field) is value]
                out['retrieval']['by_source_type'][field][str(value)] = {'n': len(selected),
                    'successes': sum(r['success'] for r in selected),
                    'sr_percent': 100 * sum(r['success'] for r in selected) / len(selected) if selected else None}
        dump(output / 'retrieval.json', retrieval_rows)
    dump(output / 'analysis.json', out)
    dump(output / 'paired_tasks.json', pairs)
    with (output / 'paired_tasks.csv').open('w', encoding='utf-8-sig', newline='') as handle:
        fields = list(dict.fromkeys(key for pair in pairs for key in pair))
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(pairs)
    print(json.dumps({'analysis': str(output), 'paired_counts': {k: len(v) for k, v in groups.items()},
        'self_judge_counts': {k: v['n'] for k, v in out['self_judge'].items()},
        'memory_items': len(item_rows), 'trajectories_included': args.trajectories}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
