"""Derive transparent diagnostic signals; these are not causal failure labels."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import ast
import csv
import hashlib
import json
from pathlib import Path
import re
from statistics import mean

PROJECT = Path(__file__).resolve().parents[2]
BASE = PROJECT / 'experiment_results/admin_20261204_0155'
ROOT = BASE / 'attempt02'
OUT = BASE / 'baseline_analysis'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')


def response(actions):
    for action in reversed(actions):
        try:
            tree = ast.parse(action)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'send_msg_to_user':
                    arg = node.args[0] if node.args else next(k.value for k in node.keywords if k.arg == 'text')
                    value = ast.literal_eval(arg)
                    if isinstance(value, str):
                        return value
        except (SyntaxError, ValueError, StopIteration):
            continue
    return ''


def clean_answer(text):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ('"', "'"):
        text = text[1:-1]
    return text.lower()


def signals(data):
    actions = [s for s in data['steps'] if s['action']]
    final = data['steps'][-1]
    texts = [s['action'] for s in actions]
    return {'terminal_step': final['step'], 'terminal_has_action': bool(final['action']),
        'terminal_omitted_from_self_judge_observations': not bool(final['action']),
        'terminal_tree_differs_from_last_action_observation': bool(actions and actions[-1]['tree_sha256'] != final['tree_sha256']),
        'last_action_step': actions[-1]['step'] if actions else None,
        'last_action': actions[-1]['action'] if actions else None,
        'has_final_message': any('send_msg_to_user(' in s for s in texts),
        'no_progress_one_step_message': len(actions) == 1 and 'send_msg_to_user(' in texts[0],
        'scroll_actions': sum(bool(re.search(r'^scroll\(', s, re.M)) for s in texts),
        'noop_actions': sum(bool(re.search(r'^noop\(', s, re.M)) for s in texts),
        'terminal_reward': final['reward'],
        'final_messages': data['final_messages_actions'],
        'action_error_observations': data['flags']['action_error_observations'],
        'consecutive_identical_action_pairs': data['flags']['consecutive_identical_action_pairs']}


def main():
    analysis = read(OUT / 'analysis.json')
    pairs = read(OUT / 'paired_tasks.json')
    bank = {int(row['task_id']): row for row in map(json.loads, (ROOT / 'results/full/reasoningbank/memory/shopping_admin.jsonl').read_text(encoding='utf-8').splitlines())}
    grouped = defaultdict(list)
    per_task = []
    exact_rows = []
    for pair in pairs:
        tid = pair['task_id']
        config = read(ROOT / f'configs/reasoningbank/{tid}.json')
        row = {**pair, 'eval_types': config['eval']['eval_types']}
        for method in ('reasoningbank', 'no_memory'):
            data = read(OUT / f'trajectories/{method}/webarena.{tid}.json')
            row[method] = signals(data)
            reference = (config['eval'].get('reference_answers') or {}).get('exact_match')
            if reference is not None:
                answer = response(data['final_messages_actions'])
                exact_rows.append({'task_id': tid, 'method': method, 'reference': reference, 'answer': answer,
                    'benchmark_success': pair['rb_success' if method == 'reasoningbank' else 'nm_success'],
                    'exact_equal': clean_answer(reference) == clean_answer(answer),
                    'reference_is_substring': clean_answer(reference) in clean_answer(answer),
                    'note': 'Substring containment does not establish full semantic correctness or scope.'})
            for success in (True, False):
                if pair['rb_success' if method == 'reasoningbank' else 'nm_success'] == success:
                    grouped[(method, 'success' if success else 'failure')].append(row[method])
        per_task.append(row)
    summary = {'generated_utc': datetime.now(timezone.utc).isoformat(),
               'note': 'Signals are direct saved-trajectory properties, not estimates of causal failure fractions.',
               'signals': {}, 'self_judge_by_eval_type': {}, 'retrieval_false_positive_sources': []}
    summary['exact_match_diagnostic'] = {m: {'n_tasks': sum(r['method'] == m for r in exact_rows),
        'failed_with_reference_inside_longer_answer': [r['task_id'] for r in exact_rows if r['method'] == m and not r['benchmark_success'] and not r['exact_equal'] and r['reference_is_substring']],
        'failures_without_reference_substring': [r['task_id'] for r in exact_rows if r['method'] == m and not r['benchmark_success'] and not r['reference_is_substring']]}
        for m in ('reasoningbank', 'no_memory')}
    dump(OUT / 'exact_match_diagnostic.json', exact_rows)
    for key, rows in grouped.items():
        summary['signals']['/'.join(key)] = {'n': len(rows),
            **{name: sum(bool(r[name]) for r in rows) for name in (
                'terminal_omitted_from_self_judge_observations', 'terminal_tree_differs_from_last_action_observation',
                'has_final_message', 'no_progress_one_step_message', 'action_error_observations')},
            'scroll_actions': sum(r['scroll_actions'] for r in rows), 'noop_actions': sum(r['noop_actions'] for r in rows)}
    for eval_type in ('string_match', 'program_html'):
        selected = [r for r in per_task if eval_type in r['eval_types']]
        summary['self_judge_by_eval_type'][eval_type] = {'n': len(selected),
            'tp': sum(r['rb_success'] and r['rb_self_judge'] for r in selected),
            'fp': sum(not r['rb_success'] and r['rb_self_judge'] for r in selected),
            'fn': sum(r['rb_success'] and not r['rb_self_judge'] for r in selected),
            'tn': sum(not r['rb_success'] and not r['rb_self_judge'] for r in selected)}
    for row in analysis['retrieval']['per_task']:
        if row.get('source_self_judge_success') and row.get('source_benchmark_success') is False:
            summary['retrieval_false_positive_sources'].append(row['task_id'])
    summary['used_sources'] = []
    for source, count in sorted(analysis['retrieval']['counts_by_source'].items(), key=lambda x: (-x[1], int(x[0]))):
        source = int(source)
        targets = [r['task_id'] for r in analysis['retrieval']['per_task'] if r.get('source_task_id') == source]
        source_pair = next(p for p in pairs if p['task_id'] == source)
        summary['used_sources'].append({'source_task_id': source, 'retrievals': count, 'target_task_ids': targets,
            'benchmark_success': source_pair['rb_success'], 'self_judge_success': source_pair['rb_self_judge'],
            'item_titles': [re.search(r'^##\s*Title\s*:?\s*(.*)$', text, re.M).group(1) for text in bank[source]['memory_items']]})
    costs = {}
    for method in ('reasoningbank', 'no_memory'):
        roles = defaultdict(lambda: Counter())
        path = ROOT / f'results/full/{method}/api_usage.jsonl'
        for line in path.read_text(encoding='utf-8').splitlines():
            row = json.loads(line)
            group = roles[row['role']]
            usage = row.get('usage') or {}
            group['responses'] += 1
            for field in ('prompt_tokens', 'completion_tokens', 'total_tokens'):
                group[field] += usage.get(field, 0) or 0
            group['reasoning_tokens'] += (usage.get('completion_tokens_details') or {}).get('reasoning_tokens', 0) or 0
        costs[method] = {key: dict(value) for key, value in roles.items()}
    summary['formal_directory_usage'] = costs
    summary['formal_usage_note'] = 'Received API responses in canonical full output directories, including extraction resamples and utility preflights; whole-episode archived retries are outside these directories. See parent summary.json for all-attempt totals.'
    summary['false_negative_no_final_message_ids'] = [r['task_id'] for r in per_task if r['rb_success'] and not r['rb_self_judge'] and not r['reasoningbank']['has_final_message']]
    summary['false_negative_changed_terminal_ids'] = [r['task_id'] for r in per_task if r['rb_success'] and not r['rb_self_judge'] and r['reasoningbank']['terminal_tree_differs_from_last_action_observation']]
    dump(OUT / 'diagnostic_signals.json', summary)
    dump(OUT / 'per_task_diagnostics.json', per_task)
    lines = ['# 逐题对照索引（182 题）', '',
        'RB=add-only ReasoningBank，NM=No Memory。结果均来自已冻结的 benchmark 评分。',
        '每题的动作、目标标签、逐步错误、显式思考及最终页面在相对链接的 JSON 中；这些是证据索引，不是自动生成的因果结论。',
        '参考答案仅用于本次事后诊断，不进入在线 memory/consolidation。', '']
    for template in sorted(analysis['templates'], key=lambda t: min(t['task_ids'])):
        lines += [f"## 模板 {template['template_id']}：{template['intent_template']}", '',
            '| Task | RB | NM | RB/NM 步数 | RB 自评 | 实际检索来源 |', '|---|---|---|---|---|---|']
        for tid in template['task_ids']:
            p = next(x for x in pairs if x['task_id'] == tid)
            rb = f"[{'成功' if p['rb_success'] else '失败'}](trajectories/reasoningbank/webarena.{tid}.json)"
            nm = f"[{'成功' if p['nm_success'] else '失败'}](trajectories/no_memory/webarena.{tid}.json)"
            lines.append(f"| {tid} | {rb} | {nm} | {p['rb_steps']}/{p['nm_steps']} | {'成功' if p['rb_self_judge'] else '失败'} | {p.get('retrieved_source_task_id', '无')} |")
        lines.append('')
        for tid in template['task_ids']:
            row = next(r for r in per_task if r['task_id'] == tid)
            lines += [f"### {tid}：{row['intent']}", '']
            for method, label in (('reasoningbank', 'RB'), ('no_memory', 'NM')):
                s = row[method]
                final = '\n'.join(s['final_messages']) if s['final_messages'] else '没有 send_msg_to_user 动作；可能已由网页判分提前终止，不能单凭此认定失败。'
                lines += [f"**{label}**：交互错误观察 {s['action_error_observations']} 次；连续相同动作对 {s['consecutive_identical_action_pairs']}；scroll {s['scroll_actions']} 次；noop {s['noop_actions']} 次。", '', '```text', final, '```', '']
            lines += ['RB 自评理由（模型生成，不能当作已证实事实）：', '', row['rb_self_judge_thoughts'], '']
    (OUT / 'task_index.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    # Bind the report to already frozen metrics and the unchanged analysis sources.
    paths = [ROOT / f'finalized_baselines/{m}/metrics.json' for m in ('reasoningbank', 'no_memory')]
    paths += [Path(__file__), Path(__file__).with_name('analyze_baselines.py')]
    dump(OUT / 'analysis_provenance.json', {'generated_utc': datetime.now(timezone.utc).isoformat(),
        'api_calls_for_analysis': 0, 'baseline_data_modified': False,
        'sha256': {p.relative_to(PROJECT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}})
    print(json.dumps({key: value for key, value in summary.items() if key not in ('used_sources',)}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
