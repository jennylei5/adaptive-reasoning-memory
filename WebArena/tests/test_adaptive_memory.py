"""Offline regression checks for Adaptive V1's write and read paths."""
import gzip
import json
from pathlib import Path
import pickle
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import consolidate_memory
import pipeline_memory
from adaptive_evidence import trajectory_evidence
from adaptive_memory import apply_plan, render
from adaptive_store import commit, empty_bank, experience_items, read_bank, read_vectors


def strategy(title, content):
    return {'title': title, 'description': 'When exporting CSV', 'content': content}


def decision(operation, target=None, updated=None, evidence=None, aliases=None, new_id='N1'):
    return {'new_id': new_id, 'type': operation, 'target_id': target, 'reason': 'fixture',
            'updated_memory': updated, 'evidence_refs': evidence or [], 'aliases': aliases or []}


def comparison(other, relation, kind=None, new_id='N1', blocks=False):
    return {'new_id': new_id, 'other_id': other, 'relation': relation, 'kind': kind,
            'blocks_update': blocks, **{name: 'fixture' for name in ('goal', 'conditions', 'actions', 'unique', 'evidence')}}


def plan(decisions, comparisons=(), revisions=()):
    return {'decisions': decisions, 'comparisons': list(comparisons), 'revisions': list(revisions)}


def make_episode(directory, task, strategies):
    episode = directory / f'webarena.{task}'
    episode.mkdir()
    query = 'Export all matching rows'
    (episode / 'adaptive_candidates.json').write_text(json.dumps({
        'task_id': str(task), 'query': query,
        'memory_items': [render(item, i) for i, item in enumerate(strategies, 1)]}), encoding='utf-8')
    (episode / 'trajectory_complete.json').write_text('{}', encoding='utf-8')
    for index, action, tree in [(0, "click('7')", "[7] button 'Export'\n[8] textbox 'Rows' value='120'"),
                                (1, None, "[8] textbox 'Rows' value='20'\nExport succeeded")]:
        with gzip.open(episode / f'step_{index}.pkl.gz', 'wb') as stream:
            pickle.dump(SimpleNamespace(action=action, obs={'axtree_txt': tree}, reward=1), stream)
    return episode


class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.good = strategy('Check scope', 'After export verify CSV coverage.')
        self.bad = strategy('Trust status', 'A success message always guarantees full coverage.')
        self.evidence = [{'ref': 'webarena.3:S1', 'quote': "value='20'"}]
        self.observed = {'webarena.3:S1': {'observation': "Rows value='20'", 'previous_action_error': ''}}

    def seed(self):
        bank = empty_bank()
        for tid, item in [('1', self.good), ('2', self.bad)]:
            bank, refs = apply_plan(bank, {'N1': item}, {'N1': []}, plan([decision('ADD')]), {}, task_id=tid)
            bank['experiences'][tid] = {'refs': refs}
        return bank

    def test_terminal_observation_included_without_ground_truth(self):
        episode = make_episode(self.root, 3, [self.good])
        evidence = trajectory_evidence(episode, 'Export all matching rows')
        self.assertIn("value='120'", evidence['webarena.3:S0']['observation'])
        self.assertIn("value='20'", evidence['webarena.3:S1']['observation'])
        self.assertEqual(evidence['webarena.3:S1']['action_from_this_observation'], '')
        self.assertNotIn('reward', json.dumps(evidence))

    def test_compound_keep_and_revision_change_historical_reads(self):
        old = self.seed()
        revise = {'new_id': 'N1', 'target_id': 'M2.1', 'type': 'REVISE', 'mode': 'rewrite',
                  'reason': 'A success message coexisted with an incomplete file.', 'updated_memory': self.good,
                  'evidence_refs': self.evidence}
        batch = plan([decision('KEEP', 'M1.1')], [comparison('M1.1', 'COMPATIBLE', 'duplicate'),
                     comparison('M2.1', 'CONFLICT')], [revise])
        updated, refs = apply_plan(old, {'N1': self.good}, {'N1': ['M1.1', 'M2.1']}, batch, self.observed, task_id='3')
        self.assertEqual(refs, ['M1.1'])
        self.assertEqual(experience_items(updated, '2')[0]['version'], 2)
        self.assertEqual(experience_items(updated, '2')[0]['strategy'], self.good)
        self.assertEqual(experience_items(old, '2')[0]['strategy'], self.bad)
        self.assertEqual(len(updated['items']), 2)
        revise['evidence_refs'] = [{'ref': 'webarena.3:S1', 'quote': 'fabricated quote'}]
        with self.assertRaisesRegex(ValueError, 'Unverifiable observation quote'):
            apply_plan(old, {'N1': self.good}, {'N1': ['M1.1', 'M2.1']}, batch, self.observed, task_id='3')

    def test_rejected_new_candidate_does_not_prevent_deactivation(self):
        old = self.seed()
        revise = {'new_id': 'N1', 'target_id': 'M2.1', 'type': 'REVISE', 'mode': 'deactivate',
                  'reason': 'Overbroad rule had a counterexample.', 'updated_memory': None,
                  'evidence_refs': self.evidence}
        updated, refs = apply_plan(old, {'N1': self.good}, {'N1': ['M2.1']},
                                   plan([decision('KEEP')], [comparison('M2.1', 'CONFLICT')], [revise]),
                                   self.observed, task_id='3')
        self.assertEqual(refs, [])
        self.assertEqual(experience_items(updated, '2'), [])
        self.assertEqual(updated['items']['M2.1'][0]['strategy'], self.bad)

    def test_merge_redirects_alias_and_deduplicates_experience(self):
        old = self.seed()
        old['experiences']['1']['refs'].append('M2.1')
        merged = strategy('Verify CSV', 'Verify CSV coverage against the source row count.')
        updated, refs = apply_plan(old, {'N1': self.good}, {'N1': ['M1.1', 'M2.1']},
            plan([decision('MERGE', 'M1.1', merged, self.evidence, ['M2.1'])],
                 [comparison('M1.1', 'COMPATIBLE', 'complementary'), comparison('M2.1', 'COMPATIBLE', 'duplicate')]),
            self.observed, task_id='3')
        self.assertEqual(refs, ['M1.1'])
        self.assertEqual([x['id'] for x in experience_items(updated, '1')], ['M1.1'])
        self.assertEqual(experience_items(updated, '2')[0]['strategy'], merged)

    def test_sibling_duplicates_can_reference_one_item(self):
        updated, refs = apply_plan(empty_bank(), {'N1': self.good, 'N2': self.good},
            {'N1': [], 'N2': []}, plan([decision('ADD'), decision('KEEP', 'N1', new_id='N2')],
            [comparison('N2', 'COMPATIBLE', 'duplicate')]), {}, task_id='3')
        self.assertEqual(refs, ['M3.1'])
        self.assertEqual(list(updated['items']), ['M3.1'])

    def test_sibling_coverage_allows_keep_only_toward_the_covering_item(self):
        narrow = strategy('Check CSV scope', 'For date exports verify that the CSV covers the requested dates.')
        broad = strategy('Check export scope', 'Verify the requested scope of any export, including dates in a CSV.')
        candidates = {'N1': [], 'N2': []}
        for broad_id, narrow_id, kind in [('N1', 'N2', 'covers'), ('N2', 'N1', 'subsumed')]:
            with self.subTest(broad_id=broad_id):
                items = {key: broad if key == broad_id else narrow for key in candidates}
                comparisons = [comparison('N2', 'COMPATIBLE', kind)]
                decisions = [decision('ADD', new_id=broad_id), decision('KEEP', broad_id, new_id=narrow_id)]
                bank, refs = apply_plan(empty_bank(), items, candidates, plan(decisions, comparisons), {}, task_id='3')
                self.assertEqual(len(refs), 1)
                self.assertEqual(bank['items'][refs[0]][0]['strategy'], broad)
                reversed_decisions = [decision('ADD', new_id=narrow_id), decision('KEEP', narrow_id, new_id=broad_id)]
                with self.assertRaisesRegex(ValueError, 'KEEP reference requires'):
                    apply_plan(empty_bank(), items, candidates, plan(reversed_decisions, comparisons), {}, task_id='3')

    def test_add_accepts_an_exact_echo_but_never_rewrites_the_extraction(self):
        batch = plan([decision('ADD', updated=self.good, evidence=[{'ref': 'wrong', 'quote': 'ignored'}])])
        updated, refs = apply_plan(empty_bank(), {'N1': self.good}, {'N1': []}, batch, {}, task_id='3')
        self.assertEqual(updated['items'][refs[0]][0]['strategy'], self.good)
        self.assertEqual(updated['items'][refs[0]][0]['evidence_refs'], [])
        batch['decisions'][0]['updated_memory'] = self.bad
        with self.assertRaisesRegex(ValueError, 'Only MERGE may change text'):
            apply_plan(empty_bank(), {'N1': self.good}, {'N1': []}, batch, {}, task_id='3')

    def test_uncertain_conflict_and_missing_comparison_cannot_sneak_into_active_bank(self):
        for comparisons, message in [([], 'required pair'), ([comparison('M2.1', 'CONFLICT')], 'unresolved'),
                                     ([comparison('M2.1', 'UNCERTAIN', blocks=True)], 'unknown')]:
            with self.subTest(comparisons=comparisons), self.assertRaisesRegex(ValueError, message):
                apply_plan(self.seed(), {'N1': self.good}, {'N1': ['M2.1']}, plan([decision('ADD')], comparisons),
                           self.observed, task_id='3')

    def test_consolidation_commit_and_resume_do_not_repeat_calls(self):
        episode = make_episode(self.root, 1, [self.good])
        database = self.root / 'memory.sqlite3'
        with patch.object(consolidate_memory.qwen_backend, 'embed', side_effect=lambda texts, **kw: [[1, 0] for _ in texts]) as embed:
            receipt = consolidate_memory.consolidate(episode, database, 'fixture')
            self.assertEqual(consolidate_memory.consolidate(episode, database, 'fixture'), receipt)
            self.assertEqual(embed.call_count, 2)
        self.assertEqual(experience_items(read_bank(database), '1')[0]['version'], 1)
        self.assertEqual(len(read_vectors(database)), 1)
        with self.assertRaisesRegex(RuntimeError, 'bank changed'):
            commit(database, empty_bank(), empty_bank(), {'fake': [0, 1]})
        self.assertNotIn('fake', read_vectors(database))

    def test_invalid_model_plan_is_repaired_once_before_any_commit(self):
        episode = make_episode(self.root, 1, [self.good, self.good])
        database = self.root / 'memory.sqlite3'
        valid = plan([decision('ADD'), decision('KEEP', 'N1', new_id='N2')],
                     [comparison('N2', 'COMPATIBLE', 'duplicate')])

        def reply(*args, **kwargs):
            self.assertEqual(read_bank(database), empty_bank())
            return (json.dumps(valid) if kwargs['role'] == 'consolidation_repair' else '{}', None)

        with patch.object(consolidate_memory.qwen_backend, 'embed', side_effect=lambda texts, **kw: [[1, 0] for _ in texts]), \
                patch.object(consolidate_memory.qwen_backend, 'chat', side_effect=reply) as chat:
            receipt = consolidate_memory.consolidate(episode, database, 'fixture')
        self.assertEqual(chat.call_count, 2)
        self.assertEqual(receipt['model_calls'], 2)
        self.assertEqual(receipt['refs'], ['M1.1'])

    def test_two_invalid_plans_commit_a_receipt_without_changing_strategies(self):
        episode = make_episode(self.root, 3, [self.good, self.bad])
        database = self.root / 'memory.sqlite3'
        previous = self.seed()
        for experience in previous['experiences'].values():
            experience['observations'] = {}
        commit(database, empty_bank(), previous, {})
        with patch.object(consolidate_memory.qwen_backend, 'embed', side_effect=lambda texts, **kw: [[1, 0] for _ in texts]), \
                patch.object(consolidate_memory.qwen_backend, 'chat', return_value=('{}', None)) as chat:
            receipt = consolidate_memory.consolidate(episode, database, 'fixture')
            self.assertEqual(consolidate_memory.consolidate(episode, database, 'fixture'), receipt)
        self.assertEqual(chat.call_count, 2)
        self.assertEqual(receipt['plan_status'], 'deferred_invalid_plan')
        self.assertEqual(receipt['refs'], [])
        self.assertEqual(receipt['plan']['revisions'], [])
        self.assertEqual(read_bank(database)['items'], previous['items'])
        self.assertEqual(len(list((episode / 'consolidation').glob('*-validation-*.json'))), 2)

    def test_top_three_is_selected_separately_per_candidate(self):
        from adaptive_store import item_key
        from consolidate_memory import strategy_text
        inputs = {'N1': self.good, 'N2': self.bad}
        old = {f'M1.{i}': {'strategy': strategy(f'Title {i}', f'Content {i}')} for i in range(1, 5)}
        vectors = dict(zip([item_key(strategy_text(s)) for s in list(inputs.values()) + [r['strategy'] for r in old.values()]],
                           [[1, 0], [0, 1], [1, 0], [.8, .6], [.6, .8], [0, 1]], strict=True))
        scores = consolidate_memory.select_candidates(inputs, old, vectors)
        self.assertEqual(list(scores['N1']), ['M1.1', 'M1.2', 'M1.3'])
        self.assertEqual(list(scores['N2']), ['M1.4', 'M1.3', 'M1.2'])

    def test_pipeline_retries_only_uncommitted_consolidation(self):
        output = self.root / 'full'
        calls = []

        def stages(arguments, environment):
            calls.append(arguments[0])
            if arguments[0] == 'run.py':
                self.assertIn('--adaptive-store', arguments)
                (output / 'webarena.0').mkdir()
            if arguments[0] == '-m':
                (output / 'webarena.0' / 'qwen3.7-flash_autoeval.json').write_text('[{"rm":true}]')
            if arguments[0] == 'induce_memory.py':
                self.assertIn('--candidates-only', arguments)
            if arguments[0] == 'consolidate_memory.py' and calls.count('consolidate_memory.py') == 1:
                raise ValueError('Invalid fixture plan')

        argv = ['pipeline_memory.py', '--website', 'shopping_admin', '--output_dir', str(output),
                '--memory_mode', 'adaptive', '--model', 'qwen3.7-flash']
        with patch.object(pipeline_memory, 'selected_tasks', return_value=[{'task_id': 0}]), \
                patch.object(pipeline_memory.metadata, 'version', return_value='fixture'), \
                patch.object(pipeline_memory, 'run_stage', side_effect=stages):
            with patch.object(sys, 'argv', argv), self.assertRaisesRegex(ValueError, 'fixture plan'):
                pipeline_memory.main()
            state = json.loads((output / 'webarena.0.stages.json').read_text())
            self.assertTrue(state['extraction'])
            self.assertNotIn('complete', state)
            with patch.object(sys, 'argv', argv + ['--resume']):
                pipeline_memory.main()
        self.assertEqual(calls, ['run.py', '-m', 'induce_memory.py', 'consolidate_memory.py', 'consolidate_memory.py'])
        self.assertTrue(json.loads((output / 'webarena.0.stages.json').read_text())['complete'])
