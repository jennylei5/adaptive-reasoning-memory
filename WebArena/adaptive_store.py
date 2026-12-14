"""Versioned adaptive memory and its per-task receipts in one transaction."""
from contextlib import closing
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sqlite3


def item_key(text):
    return sha256(text.encode('utf-8')).hexdigest()


def empty_bank():
    return {'items': {}, 'experiences': {}}


def read_bank(path):
    path = Path(path)
    if not path.is_file():
        return empty_bank()
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='bank'").fetchone() is None:
            return empty_bank()
        row = db.execute('SELECT body FROM bank WHERE id = 1').fetchone()
    return json.loads(row[0]) if row else empty_bank()


def read_vectors(path):
    if not Path(path).is_file():
        return {}
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='vectors'").fetchone() is None:
            return {}
        return {key: json.loads(value) for key, value in db.execute('SELECT key, body FROM vectors')}


def commit(path, expected, updated, vectors):
    with closing(sqlite3.connect(path)) as db:
        with db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS bank (id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, body TEXT NOT NULL)')
            row = db.execute('SELECT body FROM bank WHERE id = 1').fetchone()
            actual = json.loads(row[0]) if row else empty_bank()
            if actual != expected:
                raise RuntimeError('Adaptive bank changed while planning; resume from the latest bank.')
            db.executemany('INSERT OR IGNORE INTO vectors VALUES (?, ?)',
                           [(key, json.dumps(vec)) for key, vec in vectors.items()])
            db.execute('INSERT OR REPLACE INTO bank VALUES (1, ?)',
                       (json.dumps(updated, ensure_ascii=False),))


def current(bank, item_id):
    return bank['items'][item_id][-1]


def resolve(bank, item_id):
    seen = set()
    while item_id:
        if item_id in seen:
            raise ValueError('Cyclic memory redirect')
        seen.add(item_id)
        item = current(bank, item_id)
        if item['active']:
            return item
        item_id = item.get('redirect')
    return None


def experience_items(bank, experience_id):
    if experience_id is None:
        return []
    result = {}
    for item_id in bank['experiences'][str(experience_id)]['refs']:
        item = resolve(bank, item_id)
        if item is not None:
            result.setdefault(item['id'], item)
    return list(result.values())


def diagnostics(output, website, completed_ids):
    bank = read_bank(output / 'memory' / f'{website}.sqlite3')
    receipts = bank['experiences']
    if any(str(task) not in receipts for task in completed_ids):
        raise ValueError('A completed adaptive episode has no committed memory receipt')
    counts = Counter(row['type'] for task_id in completed_ids if str(task_id) in receipts
                     for key in ('decisions', 'revisions') for row in receipts[str(task_id)]['plan'][key])
    injected, updated = 0, 0
    characters = []
    for task in completed_ids:
        path = output / 'memory' / 'retrieval' / f'webarena.{task}.json'
        if not path.is_file():
            raise ValueError('A completed adaptive episode has no retrieval record')
        usage = json.loads(path.read_text(encoding='utf-8'))
        if usage['items']:
            injected += 1
            characters.append(usage['characters'])
            updated += any(row['operation'] in {'MERGE', 'REVISE'} for row in usage['items'])
    elapsed = [receipts[str(task)]['elapsed_seconds'] for task in completed_ids if str(task) in receipts]
    deferred = [receipts[str(task)] for task in completed_ids
                if receipts[str(task)].get('plan_status') == 'deferred_invalid_plan']
    counts = {key: counts[key] for key in ('ADD', 'KEEP', 'MERGE', 'REVISE')}
    return {'committed_experiences': len(receipts),
            'active_items': sum(current(bank, key)['active'] for key in bank['items']),
            'operations': counts, 'operation_total': sum(counts.values()),
            'deferred_invalid_plan_batches': len(deferred),
            'deferred_invalid_plan_candidates': sum(len(row['plan']['decisions']) for row in deferred),
            'update_use_coverage': {'numerator': updated, 'denominator': injected,
                                    'ratio': updated / injected if injected else None},
            'mean_injected_characters': sum(characters) / len(characters) if characters else None,
            'completed_consolidation_seconds': sum(elapsed),
            'consolidation_attempt_errors': sum(1 for _ in output.glob('webarena.*/consolidation/*-error.json'))}
