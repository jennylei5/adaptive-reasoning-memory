"""Small offline Qwen check using a synthetic conflict and one saved observation."""
from datetime import datetime, timezone
import gzip
import json
import os
from pathlib import Path
import pickle
import sys
from types import SimpleNamespace

WEB = Path(__file__).resolve().parents[1]
PROJECT = WEB.parent
sys.path.insert(0, str(WEB))
from adaptive_evidence import trajectory_evidence
from adaptive_memory import apply_plan, render
from adaptive_store import commit, empty_bank, experience_items, read_bank
from consolidate_memory import consolidate, fill_vectors, write_json
from overnight import key_environment


def main():
    base = PROJECT / 'experiment_results/admin_20261204_0155'
    actual = base / 'attempt02/results/full/reasoningbank/webarena.460'
    real = trajectory_evidence(actual, 'Set product price to 38.25')
    final_ref, final_observation = list(real.items())[-1]
    assert not final_observation['action_from_this_observation']
    assert '38.25' in final_observation['observation']

    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    output = base / 'adaptive_preflight' / stamp
    memory = output / 'memory'
    memory.mkdir(parents=True)
    database = memory / 'offline.sqlite3'
    os.environ['DASHSCOPE_API_KEY'] = key_environment()['DASHSCOPE_API_KEY']
    os.environ['QWEN_USAGE_LOG'] = str(output / 'api_responses.jsonl')
    os.environ['RB_CURRENT_TASK'] = 'offline_adaptive_check'
    model = os.environ['QWEN_LLM_MODEL']

    rule = {'title': 'Verify CSV coverage', 'description': 'When exporting all matching rows to a CSV file.',
            'content': 'After the tool reports export success, compare the exported row count with the count of matching source rows before confirming completeness.'}
    unsafe = {'title': 'Trust CSV export status', 'description': rule['description'],
              'content': 'A CSV export success message guarantees all matching rows were exported. No coverage check is necessary.'}
    unrelated = [{'title': 'Allocate temporary space', 'description': 'When staging a new large file.',
                  'content': 'Estimate the file size and confirm enough temporary storage before starting.'},
                 {'title': 'Check cache age', 'description': 'When reusing a cached API response.',
                  'content': 'Check its timestamp and refresh it if the allowed age is exceeded.'}]
    bank = empty_bank()
    for tid, item in enumerate([rule, unsafe, *unrelated], 1):
        tid = str(tid)
        seed_plan = {'comparisons': [], 'revisions': [], 'decisions': [{'new_id': 'N1', 'type': 'ADD',
                     'target_id': None, 'updated_memory': None, 'evidence_refs': [], 'aliases': [], 'reason': 'Synthetic seed.'}]}
        bank, refs = apply_plan(bank, {'N1': item}, {'N1': []}, seed_plan, {}, task_id=tid)
        bank['experiences'][tid] = {'task_id': tid, 'refs': refs, 'observations': {}}
    vectors = {}
    fill_vectors([rule, unsafe, *unrelated], {}, vectors)
    commit(database, empty_bank(), bank, vectors)

    episode = output / 'webarena.5'
    episode.mkdir()
    write_json(episode / 'trajectory_complete.json', {})
    write_json(episode / 'adaptive_candidates.json', {'task_id': '5',
               'query': 'Export all matching source rows to CSV and confirm that the export is complete.',
               'memory_items': [render(rule, 1)]})
    frames = [("click('11')", "[11] button 'Export'\nSource matching rows: 120"),
              ("click('22')", "[22] button 'Open exported CSV'\nCSV export succeeded"),
              (None, "CSV export succeeded\nSource matching rows: 120\nRead-back CSV data rows: 20")]
    for step, (action, tree) in enumerate(frames):
        with gzip.open(episode / f'step_{step}.pkl.gz', 'wb') as stream:
            pickle.dump(SimpleNamespace(action=action, obs={'axtree_txt': tree}), stream)

    receipt = consolidate(episode, database, model)
    before = (output / 'api_responses.jsonl').read_bytes()
    assert consolidate(episode, database, model) == receipt
    assert before == (output / 'api_responses.jsonl').read_bytes()
    candidates = receipt['candidate_scores']['N1']
    accepted = receipt['plan']['decisions'][0]
    revisions = receipt['plan']['revisions']
    old_after = experience_items(read_bank(database), '2')
    checks = {'real_terminal_460_found': True, 'synthetic_relevant_pair_hits': sum(key in candidates for key in ('M1.1', 'M2.1')),
              'synthetic_relevant_pairs': 2,
              'kept_duplicate_by_reference': accepted['type'] == 'KEEP' and accepted['target_id'] == 'M1.1',
              'revised_disproved_item': any(row['target_id'] == 'M2.1' for row in revisions),
              'historical_read_is_updated': not old_after or old_after[0]['version'] == 2,
              'resume_made_no_api_calls': True}
    write_json(output / 'verification.json', {'checks': checks, 'real_observation_ref': final_ref,
               'plan': receipt['plan'], 'top3': list(candidates), 'model': model})
    print(json.dumps({'output': str(output.relative_to(PROJECT)), **checks}))
    if checks['synthetic_relevant_pair_hits'] != 2 or not all(value for name, value in checks.items() if name.startswith(('kept_', 'revised_', 'historical_'))):
        raise SystemExit('Adaptive live check did not produce the expected decision.')


if __name__ == '__main__':
    main()
