"""Maintain a live report and finalize a paired comparison for a full Adaptive V1 run."""
import argparse
from collections import Counter
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import signal
from statistics import mean
import subprocess
import sys
import time

from adaptive_run_recovery import age_seconds, classify, launch_resume, process_alive, retry_delay
from report_progress import overview
from summarize_results import summarize

PROJECT = Path(__file__).resolve().parents[2]
RESULTS = PROJECT / 'experiment_results'
BASELINES = RESULTS / 'admin_20261204_0155/attempt02'
METHODS = {'reasoningbank': 18020, 'no_memory': 18021, 'adaptive': 18022}
SETUP_FIELDS = ('website', 'model', 'task_ids', 'base_url', 'thinking', 'embedding_model',
                'embedding_dimensions', 'embedding_provider', 'agent_temperature',
                'self_judge_temperature', 'memory_temperature', 'max_steps', 'max_input_tokens',
                'max_new_tokens', 'tokenizer_proxy', 'benchmark', 'package_versions', 'dependency_freeze')
SCORE_FIELDS = ('success_count', 'failure_count', 'success_rate_percent', 'successful_average_steps',
                'failed_average_steps')
SCORE_START = '<!-- benchmark-progress-start -->'
SCORE_END = '<!-- benchmark-progress-end -->'


def read(path, default=None):
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        return default


def write(path, text):
    temporary = path.with_suffix(path.suffix + '.report.tmp')
    temporary.write_text(text, encoding='utf-8')
    temporary.replace(path)


def write_json(path, data):
    write(path, json.dumps(data, ensure_ascii=False, indent=2) + '\n')


def stamp():
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds')


def write_process_scores(path, scores, progress):
    text = path.read_text(encoding='utf-8')
    fmt = lambda value: '—' if value is None else f'{value:.2f}'
    lines = [SCORE_START, '## Benchmark 成败进度', '',
             f'截至 {progress["updated"]}，正式计分 {scores["completed"]}/{progress["expected"]} 题。'
             '成功率以已计分任务数为分母，计分口径与最终结果一致。', '',
             '| 成功 | 失败 | 当前 SR (%) | 成功平均步数 | 失败平均步数 |',
             '|---:|---:|---:|---:|---:|',
             f'| {scores["success_count"]} | {scores["failure_count"]} | {fmt(scores["success_rate_percent"])} | '
             f'{fmt(scores["successful_average_steps"])} | {fmt(scores["failed_average_steps"])} |']
    if scores['tasks']:
        lines += ['', '<details>', '<summary>展开逐题 benchmark 成败与步数</summary>', '',
                  '| WebArena 任务 ID | 结果 | 步数 |', '|---:|---|---:|']
        lines += [f'| {row["task_id"]} | {"成功" if row["success"] else "失败"} | {row["steps"]} |'
                  for row in scores['tasks']]
        lines += ['', '</details>']
    lines += [SCORE_END]
    block = '\n'.join(lines)
    if SCORE_START in text and SCORE_END in text:
        before, _, rest = text.partition(SCORE_START)
        _, _, after = rest.partition(SCORE_END)
        write(path, before + block + after)
    else:
        heading, _, after = text.partition('\n\n')
        write(path, heading + '\n\n' + block + '\n\n' + after)


def pairing(root, output):
    manifest_paths = {m: BASELINES / 'finalized_baselines' / m / 'manifest.json'
                      for m in ('reasoningbank', 'no_memory')}
    manifest_paths['adaptive'] = output / 'manifest.json'
    settings = {m: read(p)['settings'] for m, p in manifest_paths.items()}
    adaptive = settings['adaptive']
    ids = adaptive['task_ids']
    configs, image_ids = {}, {}
    for method, port in METHODS.items():
        directory = (root if method == 'adaptive' else BASELINES) / 'configs' / method
        configs[method] = hashlib.sha256(json.dumps([read(directory / f'{tid}.json') for tid in ids],
            sort_keys=True).replace(f'http://localhost:{port}', '__ADMIN_HOST__').encode()).hexdigest()
        image_ids[method] = settings[method]['admin_snapshot']['image_id']
    differences = {m: [key for key in SETUP_FIELDS if settings[m].get(key) != adaptive.get(key)]
                   for m in ('reasoningbank', 'no_memory')}
    return {'task_count': len(ids), 'same_task_config_except_port': len(set(configs.values())) == 1,
            'normalized_task_hashes': configs, 'same_image': len(set(image_ids.values())) == 1,
            'image_ids': image_ids, 'settings_differences': differences,
            'reasoningbank_and_adaptive_both_use_top1':
                all(settings[m]['retrieved_experiences'] == 1 for m in ('reasoningbank', 'adaptive'))}


def usage(path):
    groups = {}
    if path.exists():
        for line in path.read_text(encoding='utf-8').splitlines():
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue  # The writer may still be appending the last line.
            role = row.get('role', 'unknown')
            group = groups.setdefault(role, {'responses': 0, 'tokens': 0})
            group['responses'] += 1
            group['tokens'] += (row.get('usage') or {}).get('total_tokens', 0) or 0
    return groups


def paired(new, base):
    old = {row['task_id']: row for row in base}
    if set(old) != {row['task_id'] for row in new} or len(old) != len(new) or len(old) != len(base):
        raise ValueError('Complete methods must have the same unique task IDs.')
    counts = Counter()
    common_success_deltas = []
    for row in new:
        previous = old[row['task_id']]
        label = ('both_success' if previous['success'] else 'adaptive_only') if row['success'] else (
            'baseline_only' if previous['success'] else 'both_failure')
        counts[label] += 1
        if label == 'both_success':
            common_success_deltas.append(row['steps'] - previous['steps'])
    return {'counts': {key: counts[key] for key in ('both_success', 'adaptive_only', 'baseline_only', 'both_failure')},
            'common_success_step_delta_adaptive_minus_baseline': mean(common_success_deltas) if common_success_deltas else None}


def finalize(root, output, audit):
    adaptive = read(output / 'metrics.json')
    if not adaptive or not adaptive['complete'] or adaptive['completed'] != 182:
        raise ValueError('182 completed tasks are required for the final comparison.')
    metrics = {m: read(BASELINES / 'finalized_baselines' / m / 'metrics.json')
               for m in ('reasoningbank', 'no_memory')}
    metrics['adaptive'] = adaptive
    comparisons = {m: paired(adaptive['tasks'], metrics[m]['tasks']) for m in ('reasoningbank', 'no_memory')}
    cost = usage(output / 'api_usage.jsonl')
    checks_passed = (audit['same_task_config_except_port'] and audit['same_image']
                     and not any(audit['settings_differences'].values())
                     and audit['reasoningbank_and_adaptive_both_use_top1'])
    write_json(root / 'comparison.json', {'generated': stamp(), 'pairing': audit, 'matching_protocol': checks_passed,
               'metrics': {m: {k: v for k, v in values.items() if k != 'tasks'} for m, values in metrics.items()},
               'paired': comparisons, 'adaptive_api_usage_by_role': cost,
               'preflight_api_usage_by_role': usage(root / 'logs/full-adaptive-preflight-usage.jsonl')})
    indexed = {m: {r['task_id']: r for r in values['tasks']} for m, values in metrics.items()}
    csv_path = root / 'paired_tasks.csv'
    with csv_path.with_suffix('.tmp').open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(['task_id', *[f'{m}_{field}' for m in METHODS for field in ('success', 'steps')]])
        for task_id in indexed['adaptive']:
            writer.writerow([task_id, *[indexed[m][task_id][field] for m in METHODS for field in ('success', 'steps')]])
    csv_path.with_suffix('.tmp').replace(csv_path)
    fm = lambda value: '—' if value is None else f'{value:.2f}'
    lines = ['# Admin Adaptive V1 全量结果', '', f'完成核验于 {stamp()}。', '',
             '任务、镜像和可比配置核对通过。' if checks_passed else '协议存在差异，详见 [comparison.json](comparison.json)。', '',
             '| 方法 | 成功数 | SR (%) | 全体平均步数 | 成功平均步数 | 失败平均步数 |',
             '|---|---:|---:|---:|---:|---:|']
    for m, values in metrics.items():
        lines.append(f'| {m} | {values["success_count"]}/182 | {fm(values["success_rate_percent"])} | '
                     f'{fm(values["average_steps"])} | {fm(values["successful_average_steps"])} | {fm(values["failed_average_steps"])} |')
    lines += ['', '配对结果统计相同任务 ID。', '',
              '| 对照 | 共同成功 | 仅 Adaptive 成功 | 仅对照成功 | 共同失败 |', '|---|---:|---:|---:|---:|']
    for method, comparison in comparisons.items():
        counts = comparison['counts']
        lines.append(f'| {method} | {counts["both_success"]} | {counts["adaptive_only"]} | '
                     f'{counts["baseline_only"]} | {counts["both_failure"]} |')
    diagnostic = adaptive['adaptive']
    coverage = diagnostic['update_use_coverage']
    lines += ['', f'有效记忆 {diagnostic["active_items"]} 条。操作共 {diagnostic["operation_total"]} 次，'
              + '、'.join(f'{key} {value}' for key, value in diagnostic['operations'].items()) + '。',
              f'两次计划校验均失败后暂缓了 {diagnostic.get("deferred_invalid_plan_batches", 0)} 批'
              f'（{diagnostic.get("deferred_invalid_plan_candidates", 0)} 条候选），已计入 KEEP。',
              f'在 {coverage["denominator"]} 道收到记忆的任务里，有 {coverage["numerator"]} 道读到了合并或修订后的版本。',
              f'正式目录记录 {sum(v["tokens"] for v in cost.values()):,} tokens。各角色与准备阶段用量见 JSON。',
              '', '[逐题对照 CSV](paired_tasks.csv) · [完整比较 JSON](comparison.json) · [运行记录](process.md)']
    write(root / 'results.md', '\n'.join(lines) + '\n')


def watch(root):
    output = root / 'results/full/adaptive'
    status_path = root / 'logs/full-adaptive.status.json'
    process_path = root / 'process.md'
    history_path = root / 'logs/recovery_history.json'
    last_bucket = None
    last_scores = None

    def record(message):
        with process_path.open('a', encoding='utf-8') as handle:
            handle.write(f'\n- {stamp()}，{message}\n')

    while True:
        worker = read(status_path, {})
        state = worker.get('state', 'launching')
        checkpoints = {p.stem.split('.')[1]: read(p, {}) for p in output.glob('webarena.*.stages.json')}
        done = {int(tid) for tid, flags in checkpoints.items() if flags.get('complete')}
        manifest = read(output / 'manifest.json', {})
        ids = manifest.get('settings', {}).get('task_ids', [])
        active = overview(root, 'full')['runs'].get('full/adaptive', {})
        scores = summarize(output, include_adaptive=False) if manifest else None
        last_response = active.get('last_api_response') or {}
        progress = {'updated': stamp(), 'state': state, 'completed': len(done), 'expected': len(ids) or 182,
                    'last_completed_task_id': max(done) if done else None,
                    'next_incomplete_task_id': next((tid for tid in ids if tid not in done), None),
                    'api_responses': active.get('recorded_api_responses', 0), 'tokens': active.get('total_tokens', 0),
                    'last_api_response': last_response, 'worker_started_utc': worker.get('started_utc'),
                    'saved_browser_progress': active.get('unfinalized_episodes', [])}
        if scores is not None:
            progress['scored'] = scores['completed']
            progress.update({key: scores[key] for key in SCORE_FIELDS})
            if scores != last_scores:
                write_process_scores(process_path, scores, progress)
                last_scores = scores
        alive = process_alive(worker.get('pid'))
        if state in {'preparing', 'running'}:
            if not alive and age_seconds(worker.get('started_utc')) >= 60:
                state = progress['state'] = 'needs_review'
                progress['attention'] = '工作进程已退出，未写入最终状态。'
            elif age_seconds(max(last_response.get('utc') or '', worker.get('started_utc') or '')) >= 900:
                progress['attention'] = '工作进程仍在运行，最近 15 分钟没有记录到 API 响应。'
        if state == 'error' and not alive:
            history = read(history_path, [])
            key = classify(root, output, worker, done, checkpoints, manifest)
            delay = retry_delay(history, key) if key else None
            if delay is not None:
                task, stage, reason = key
                progress['state'] = 'retry_wait'
                progress['recovery'] = {'task_id': task, 'stage': stage, 'reason': reason, 'delay_seconds': delay}
                if age_seconds(worker.get('finished_utc')) >= delay and read(status_path) == worker:
                    event = {'time': stamp(), 'task_id': task, 'stage': stage, 'reason': reason,
                             'previous_worker_pid': worker['pid']}
                    history.append(event)
                    write_json(history_path, history)
                    try:
                        event['launcher'] = launch_resume(root)
                    except (OSError, ValueError, subprocess.SubprocessError) as error:
                        event['launch_error'] = type(error).__name__
                        state = progress['state'] = 'needs_review'
                        progress['attention'] = '未能确认续跑进程是否已启动。'
                    finally:
                        write_json(history_path, history)
                        record(f'任务 {task} 的 {stage} 遇到 {reason} 故障，续跑启动记录见 logs/recovery_history.json。')
            else:
                state = progress['state'] = 'needs_review'
                progress['attention'] = ('已达到自动续跑次数上限。' if key else '需要核对已保存的轨迹和日志。')
        write_json(root / 'progress.json', progress)
        bucket = (progress['state'], len(done) // 10, progress.get('attention'))
        if bucket != last_bucket:
            record(f'{progress["state"]}，任务 {len(done)}/{progress["expected"]}，记录 {progress["tokens"]:,} tokens。'
                   + (f' {progress["attention"]}' if progress.get('attention') else ''))
            last_bucket = bucket
        audit_path = root / 'pairing_audit.json'
        if not audit_path.exists() and manifest:
            write_json(audit_path, pairing(root, output))
        if state in {'complete', 'needs_review'}:
            try:
                if state == 'complete':
                    finalize(root, output, read(audit_path))
                else:
                    write_json(root / 'interruption.json', {'progress': progress,
                               'worker_error': worker.get('error'),
                               'pending_checkpoints': {tid: flags for tid, flags in checkpoints.items() if not flags.get('complete')}})
            finally:
                (root / 'logs/release_awake.flag').touch()
            return
        time.sleep(30)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('start', 'watch'))
    parser.add_argument('root', type=Path)
    parser.add_argument('--replace-reporter', action='store_true')
    args = parser.parse_args()
    root = args.root.resolve()
    if root.parent != RESULTS or not root.name.startswith('admin_adaptive_v1_full_') or not root.is_dir():
        raise ValueError('Expected a full Adaptive V1 Admin results directory in this project.')
    if args.action == 'watch':
        watch(root)
    else:
        reporter_path = root / 'logs/reporter.json'
        previous_pid = read(reporter_path, {}).get('pid')
        if process_alive(previous_pid):
            arguments = Path(f'/proc/{previous_pid}/cmdline').read_bytes().decode().rstrip('\0').split('\0')
            if arguments[-3:] != [__file__, 'watch', str(root)]:
                raise RuntimeError('The recorded reporter PID does not match this run.')
            if not args.replace_reporter:
                raise RuntimeError('A reporter is already running for this run.')
            os.kill(previous_pid, signal.SIGTERM)
            for _ in range(20):
                if not process_alive(previous_pid):
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError('The previous reporter has not exited.')
        destination = root / 'logs' / 'reporter.log'
        with destination.open('a', encoding='utf-8') as log:
            process = subprocess.Popen([sys.executable, '-u', __file__, 'watch', str(root)],
                                       stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                       start_new_session=True)
        record = {'pid': process.pid, 'started': stamp(), 'log': str(destination)}
        write_json(reporter_path, record)
        print(json.dumps(record))


if __name__ == '__main__':
    main()
