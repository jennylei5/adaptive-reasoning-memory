"""Classify retryable failures in an already-started full Admin Adaptive run."""
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys


TRANSPORT = re.compile(r'^openai\.(?:APIConnectionError|APITimeoutError|InternalServerError|RateLimitError):', re.M)
EXTRACT_FORMAT = re.compile(
    r'^ValueError: (?:Memory item is missing (?:Title|Description|Content)\.|Expected 1\.\.3 complete )', re.M)


def age_seconds(utc):
    return (datetime.now(timezone.utc) - datetime.fromisoformat(utc)).total_seconds() if utc else 0


def process_alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        return Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].strip()[0] != 'Z'
    except FileNotFoundError:
        return False


def worker_tail(root, pid):
    for path in sorted((root / 'logs').glob('full-adaptive-resume-*.launcher.json'), reverse=True):
        record = json.loads(path.read_text(encoding='utf-8'))
        if record['pid'] != pid:
            continue
        log = path.with_suffix('').with_suffix('.log')
        with log.open('rb') as handle:
            handle.seek(max(0, log.stat().st_size - 262144))
            return handle.read().decode('utf-8', errors='replace')
    return ''


def rejected_plan(episode, started_utc):
    logs = sorted((episode / 'consolidation').glob('*-error.json'))
    if not logs or logs[-1].stat().st_mtime < datetime.fromisoformat(started_utc).timestamp():
        return False
    error_path = logs[-1]
    final_validation = error_path.with_name(error_path.name.replace('-error.json', '-validation-2.json'))
    if not final_validation.is_file():
        return False
    error = json.loads(error_path.read_text(encoding='utf-8'))
    validation = json.loads(final_validation.read_text(encoding='utf-8'))
    return error.get('error_type') in {'ValueError', 'KeyError', 'TypeError', 'JSONDecodeError'} and (
        error.get('detail') == validation.get('detail'))


def classify(root, output, worker, done, checkpoints, manifest):
    """A browser episode must already be finalized before automatic retry."""
    task = next((tid for tid in manifest.get('settings', {}).get('task_ids', []) if tid not in done), None)
    if task is None:
        return None
    name = f'webarena.{task}'
    flags = checkpoints.get(str(task), {})
    episode = output / name
    if not flags.get('inference') or not (episode / 'trajectory_complete.json').is_file():
        return None
    summary = episode / 'summary_info.json'
    if not summary.is_file() or json.loads(summary.read_text(encoding='utf-8')).get('err_msg'):
        return None
    log = re.split(r'(?m)^Completed webarena\.\d+\s*$', worker_tail(root, worker['pid']))[-1]
    transport = TRANSPORT.search(log) and not re.search(r'insufficient_quota|AccessDenied|Arrearage', log, re.I)
    if not worker.get('pipeline_started_utc'):
        if worker.get('resume') and transport and 'Admin login: OK' in log:
            return task, 'preflight', 'transport'
        return None
    failed_commands = [line for line in log.splitlines()
                       if line.startswith('subprocess.CalledProcessError: Command ')]
    if not flags.get('self_judge'):
        if f'\nRuntimeError: Invalid self-judgment for {name};' in log:
            if transport:
                return task, 'self_judge', 'transport'
            if '\nValueError: Invalid self-judge status:' in log:
                return task, 'self_judge', 'format'
        if transport and any('capture_utility.py' in line and name in line for line in failed_commands):
            return task, 'self_judge', 'transport'
    elif not flags.get('extraction') and not (episode / 'adaptive_candidates.json').exists():
        if any('capture_induce.py' in line and name in line for line in failed_commands):
            if transport:
                return task, 'extraction', 'transport'
            if EXTRACT_FORMAT.search(log):
                return task, 'extraction', 'format'
    elif flags.get('extraction') and not flags.get('memory'):
        if any("'consolidate_memory.py'" in line and name in line for line in failed_commands):
            if transport:
                return task, 'consolidation', 'transport'
            if rejected_plan(episode, worker['started_utc']):
                return task, 'consolidation', 'plan_validation'
    return None


def retry_delay(history, key):
    reason = key[2]
    previous = sum((row['task_id'], row['stage'], row['reason']) == key for row in history)
    delays = (120, 300) if reason == 'transport' else (60,)
    return delays[previous] if previous < len(delays) else None


def launch_resume(root):
    command = [sys.executable, '-u', str(Path(__file__).with_name('overnight.py')), 'launch-worker',
               '--root', str(root), '--stage', 'full', '--method', 'adaptive', '--resume']
    return json.loads(subprocess.check_output(command, text=True, timeout=45))
