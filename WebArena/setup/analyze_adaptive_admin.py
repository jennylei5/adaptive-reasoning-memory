"""Summarize a completed Admin Adaptive run using its frozen paired baselines."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
import time

from plot_cumulative_sr import BASELINES, RESULTS, read
from adaptive_store import experience_items, read_bank
from report_adaptive_experiment import paired, stamp, write


METHODS = {'adaptive': 'Adaptive', 'reasoningbank': 'ReasoningBank', 'no_memory': 'No Memory'}


def rate(numerator, denominator):
    return f'{numerator / denominator:.2%}' if denominator else '—'


def memory_diagnostics(root, rows, model):
    bank = read_bank(root / 'memory/shopping_admin.sqlite3')
    history = {'items': {}, 'experiences': {}}
    versions = defaultdict(list)
    for item_id, entries in bank['items'].items():
        for version in entries:
            versions[str(version['source_task'])].append((item_id, version))

    states, operations, proposals, revisions, validation, judges = (Counter() for _ in range(6))
    per_task = {}
    for row in rows:
        tid = str(row['task_id'])
        episode = root / f'webarena.{tid}'
        receipt = bank['experiences'][tid]
        plan = receipt['plan']
        deferred = receipt.get('plan_status') == 'deferred_invalid_plan'
        retrieval = read(root / 'memory/retrieval' / f'webarena.{tid}.json')
        source = retrieval['retrieved_experience']
        items = retrieval['items']
        updated = any(item['operation'] in {'MERGE', 'REVISE'} for item in items)
        states['injected'] += bool(items)
        states['updated'] += updated
        states['deferred'] += deferred
        states['empty_source_after_defer'] += not items and source is not None and (
            bank['experiences'][source].get('plan_status') == 'deferred_invalid_plan')
        states['other_history_available'] += not items and any(
            experience_items(history, earlier) for earlier in history['experiences'])
        for item_id, version in versions[tid]:
            history['items'].setdefault(item_id, []).append(version)
        history['experiences'][tid] = receipt

        for entry in plan['decisions']:
            operation = entry['type']
            if operation == 'KEEP':
                operation = ('deferred' if deferred else
                             'keep_reference' if entry['target_id'] is not None else 'keep_no_reference')
            operations[operation] += 1
        revisions.update(entry['mode'] for entry in plan['revisions'])

        logs = episode / 'consolidation'
        attempts = sorted(logs.glob('*-model-1.txt'))
        if attempts:
            last = attempts[-1].with_name(attempts[-1].name.replace('-model-1.txt', '-model-2.txt'))
            try:
                raw = read(last if last.exists() else attempts[-1])
                suggestions = [entry['type'] for key in ('decisions', 'revisions') for entry in raw[key]]
            except (TypeError, KeyError, ValueError):
                proposals['unreadable_plans'] += 1
            else:
                proposals.update(suggestions)
        if deferred:
            failures = sorted(logs.glob('*-validation-2.json'))
            if failures:
                detail = read(failures[-1])['detail']
                validation[detail.split(':', 1)[0]] += 1

        judge = read(episode / f'{model}_autoeval.json')[0]['rm']
        if type(judge) is not bool:
            raise ValueError(f'No scored self-judgment for task {tid}.')
        judges[judge, row['success']] += 1
        per_task[tid] = {'deferred': deferred, 'injected': bool(items), 'updated': updated}

    return states, operations, proposals, revisions, validation, judges, per_task


def task_types(root, ids, by_method):
    groups, labels = defaultdict(list), {}
    for tid in ids:
        task = read(root / 'configs/adaptive' / f'{tid}.json')
        template = task['intent_template_id']
        groups[template].append(tid)
        labels[template] = task['intent_template'].replace('|', '\\|').replace('\n', ' ')
    rows = []
    for template, members in groups.items():
        successes = tuple(sum(by_method[method][tid]['success'] for tid in members) for method in METHODS)
        rows.append((template, labels[template], len(members), successes))
    return sorted(rows, key=lambda row: (-max(row[3]) + min(row[3]), -row[2], row[0]))


def build_report(root, metrics):
    output = root / 'results/full/adaptive'
    manifest = read(output / 'manifest.json')['settings']
    rows = metrics['adaptive']['tasks']
    ids = [row['task_id'] for row in rows]
    if any([row['task_id'] for row in data['tasks']] != ids for data in metrics.values()):
        raise ValueError('Paired analysis requires identical task IDs in the same order.')
    by_method = {method: {row['task_id']: row for row in data['tasks']} for method, data in metrics.items()}
    a = metrics['adaptive']
    count = len(ids)
    states, ops, proposals, revisions, validation, judges, per_task = memory_diagnostics(output, rows, manifest['model'])
    all_failed = sum(not any(by_method[method][tid]['success'] for method in METHODS) for tid in ids)
    ranking = '、'.join(f'{name} {metrics[method]["success_count"]}/{count}' for method, name in METHODS.items())
    lines = ['# Admin Adaptive V1 全量分析', '', f'核验时间为 {stamp()}（北京时间）。', '',
             f'**{ranking}。** 以下各组用同一题序和官方 benchmark reward 计算 SR。', '',
             '[累计 SR 全量图](figures/cumulative_sr.png) · [完整指标](results.md) · [逐题对照](paired_tasks.csv)', '',
             '## 成功率与交互步数', '',
             '| 方法 | 成功数 | SR | 全体平均步数 | 成功平均步数 | 失败平均步数 |',
             '|---|---:|---:|---:|---:|---:|']
    for method, name in METHODS.items():
        data = metrics[method]
        lines.append(f'| {name} | {data["success_count"]}/{count} | {data["success_rate_percent"]:.2f}% | '
                     f'{data["average_steps"]:.2f} | {data["successful_average_steps"]:.2f} | '
                     f'{data["failed_average_steps"]:.2f} |')
    lines += ['', '| Adaptive 与对照 | 共同成功 | 仅 Adaptive 成功 | 仅对照成功 | 共同失败 | SR 差 | 共同成功题平均步数差 |',
              '|---|---:|---:|---:|---:|---:|---:|']
    for method in ('reasoningbank', 'no_memory'):
        baseline = metrics[method]
        pair = paired(rows, baseline['tasks'])
        c = pair['counts']
        delta = a['success_rate_percent'] - baseline['success_rate_percent']
        step_delta = pair['common_success_step_delta_adaptive_minus_baseline']
        step_text = '—' if step_delta is None else f'{step_delta:+.2f}'
        lines.append(f'| {METHODS[method]} | {c["both_success"]} | {c["adaptive_only"]} | '
                     f'{c["baseline_only"]} | {c["both_failure"]} | {delta:+.2f} pp | {step_text} |')
    lines += ['', '差值为 Adaptive 减对照。成功和失败的条件平均步数各自使用本组结果，共同成功题的步数差使用同一道题配对。',
              '', '## 不同题段和题型', '',
              '| 题段 | Adaptive | ReasoningBank | No Memory | Adaptive 收到策略 | Adaptive 收到更新版本 |',
              '|---|---:|---:|---:|---:|---:|']
    half = len(manifest['task_ids']) // 2
    for start, end in ((0, min(half, count)), (half, count)):
        part = ids[start:end]
        if not part:
            continue
        successes = [sum(by_method[m][tid]['success'] for tid in part) for m in METHODS]
        exposure = [sum(per_task[str(tid)][key] for tid in part) for key in ('injected', 'updated')]
        lines.append(f'| 第 {start + 1}–{end} 题 | ' + ' | '.join(f'{v}/{len(part)}' for v in successes + exposure) + ' |')
    lines += ['', f'三组共同失败 **{all_failed}/{count} 题**。半程拆分用于描述这次固定任务序列中的变化。',
              '', '下表列出三组成功数差距较大的题型。相同模板的多题对同一操作或评分要求重复测试。', '',
              '| WebArena 模板 | 题数 | Adaptive 成功 | ReasoningBank 成功 | No Memory 成功 |',
              '|---|---:|---:|---:|---:|']
    for template, label, size, (adaptive, rb, nm) in task_types(root, ids, by_method)[:8]:
        lines.append(f'| {template} · {label} | {size} | {adaptive} | {rb} | {nm} |')

    lines += ['', '## Adaptive 的写入和实际使用', '',
              f'- **{states["deferred"]}/{count} 题（{rate(states["deferred"], count)}）**的整批候选因两次计划校验失败而暂缓，共 {ops["deferred"]} 条。',
              f'- 通过的计划新增 {ops["ADD"]} 条，复用 {ops["keep_reference"]} 条，单独暂缓 {ops["keep_no_reference"]} 条，合并 {ops["MERGE"]} 次。'
              f'另有 {sum(revisions.values())} 次修订，其中改写 {revisions["rewrite"]} 次、停用 {revisions["deactivate"]} 次。',
              f'- 按每题最后一份可解析计划统计，模型提出 {proposals["MERGE"]} 次合并、{proposals["REVISE"]} 次修订。'
              f'实际提交 {ops["MERGE"]} 次合并、{sum(revisions.values())} 次修订。'
              f'另有 {proposals["unreadable_plans"]} 份最终计划无法按操作字段统计。',
              f'- **{states["injected"]}/{count} 题实际收到策略**。其中 {states["updated"]} 题收到合并或改写后的有效版本，'
              f'占收到策略任务的 {rate(states["updated"], states["injected"])}。',
              f'- {states["empty_source_after_defer"]} 题的 Top-1 命中暂缓经验，实际注入为空。'
              f'按每题当时的记忆状态回放，{states["other_history_available"]} 道空注入题已有其他可读取的历史策略。'
              '这是候选可用性核验，策略相关性和任务成败仍要在线验证。',
              '', '整批暂缓中，修复后首次被校验器拦下的常见错误如下。', '',
              '| 校验错误 | 次数 |', '|---|---:|']
    for error, times in validation.most_common(6):
        lines.append(f'| `{error.replace("|", "/")}` | {times} |')
    lines += ['', '## 在线自评与官方成败', '',
              '| Adaptive 自评 | 官方成功 | 官方失败 |', '|---|---:|---:|',
              f'| 自评成功 | {judges[True, True]} | {judges[True, False]} |',
              f'| 自评失败 | {judges[False, True]} | {judges[False, False]} |', '',
              '在线自评用于选择提取提示。两者分歧提示应回看轨迹和终稿，尤其是自评成功、官方评分为 0 的经验。',
              '', '## 这轮能回答的问题', '',
              '全量比较衡量的是这套 Adaptive 实现的整体表现。合并提案通过率、暂缓后的空引用、'
              '新版实际注入率分别对应计划生成、记忆提交和下游使用三个环节。记录可以定位其中的瓶颈。'
              '要估计单独修复一个环节对 SR 的影响，应在新版本中一次改动一处，并对齐任务和评分。',
              '', '[配对设置核验](pairing_audit.json) · [运行与恢复记录](process.md)']
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('root', type=Path)
    parser.add_argument('--wait-for-final', action='store_true')
    args = parser.parse_args()
    root = args.root.resolve()
    if root.parent != RESULTS or not root.name.startswith('admin_adaptive_v1_full_') or not root.is_dir():
        raise ValueError('Expected an Admin Adaptive experiment directory.')
    if args.wait_for_final:
        while read(root / 'logs/full-adaptive.status.json')['state'] != 'complete':
            time.sleep(30)
    metrics = {m: read(BASELINES / m / 'metrics.json') for m in ('reasoningbank', 'no_memory')}
    metrics['adaptive'] = read(root / 'results/full/adaptive/metrics.json')
    if any(not v['complete'] or v['completed'] != v['expected'] for v in metrics.values()):
        raise ValueError('Full scored curves and final analysis require a complete run.')
    destination = root / 'analysis.md'
    write(destination, build_report(root, metrics))
    print(destination, flush=True)


if __name__ == '__main__':
    main()
