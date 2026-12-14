"""Post-extraction stage for Adaptive Consolidation V1."""
import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
from time import perf_counter

import qwen_backend
from adaptive_evidence import trajectory_evidence
from adaptive_memory import DIMENSIONS, FIELDS, apply_plan, current, fields, required_pairs
from adaptive_store import commit, item_key, read_bank, read_vectors
from prompts.adaptive_consolidation import SYSTEM_PROMPT


def strategy_text(strategy):
    return '\n'.join(strategy[field] for field in FIELDS)


def unit_vector(vector):
    length = math.sqrt(sum(value * value for value in vector))
    if not length or not math.isfinite(length):
        raise ValueError('Expected a finite nonzero embedding')
    return [value / length for value in vector]


def fill_vectors(strategies, vectors, new_vectors):
    missing = {}
    for strategy in strategies:
        text = strategy_text(strategy)
        key = item_key(text)
        if key not in vectors and key not in new_vectors:
            missing[key] = text
    keys = list(missing)
    for start in range(0, len(keys), 3):
        batch = keys[start:start + 3]
        raw = qwen_backend.embed([missing[key] for key in batch], role='consolidation_embedding')
        new_vectors.update({key: unit_vector(vector) for key, vector in zip(batch, raw, strict=True)})


def select_candidates(new_items, active_items, vectors):
    result = {}
    for new_id, strategy in new_items.items():
        query = vectors[item_key(strategy_text(strategy))]
        scores = {}
        for old_id, item in active_items.items():
            key = item_key(strategy_text(item['strategy']))
            scores[old_id] = sum(x * y for x, y in zip(query, vectors[key], strict=True))
        ranked = sorted(scores, key=lambda key: (-scores[key], key))[:3]
        result[new_id] = {key: scores[key] for key in ranked}
    return result


def candidate_observations(bank, old_items):
    selected = {}
    for item in old_items.values():
        receipt = bank['experiences'][item['source_task']]
        # Keep the original observations used in prior updates plus the source's last two.
        for ref in item['evidence_refs']:
            source_id = ref['ref'].split(':', 1)[0].split('.', 1)[1]
            source = bank['experiences'][source_id]['observations']
            selected[ref['ref']] = source[ref['ref']]
        for ref, evidence in list(receipt['observations'].items())[-2:]:
            selected[ref] = evidence
    return selected


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def unresolved_plan(new_items, pairs):
    reason = 'No consolidation plan passed validation after repair.'
    return {'comparisons': [{'new_id': new_id, 'other_id': other_id, 'relation': 'UNCERTAIN',
                             'kind': None, 'blocks_update': True, **dict.fromkeys(DIMENSIONS, reason)}
                            for new_id, other_id in pairs],
            'decisions': [{'new_id': new_id, 'type': 'KEEP', 'target_id': None, 'updated_memory': None,
                           'aliases': [], 'evidence_refs': [], 'reason': reason} for new_id in new_items],
            'revisions': []}


def consolidate(episode, database, model):
    started = perf_counter()
    if not episode.is_dir() or not re.fullmatch(r'webarena\.\d+', episode.name):
        raise ValueError('Expected a local WebArena episode directory')
    candidate_path = episode / 'adaptive_candidates.json'
    candidate = json.loads(candidate_path.read_text(encoding='utf-8'))
    task_id = episode.name.split('.', 1)[1]
    if str(candidate['task_id']) != task_id or not 1 <= len(candidate['memory_items']) <= 3:
        raise ValueError('Unexpected task or count in adaptive extraction')
    bank = read_bank(database)
    if task_id in bank['experiences']:
        if bank['experiences'][task_id]['input_key'] != item_key(candidate_path.read_text(encoding='utf-8')):
            raise ValueError('Adaptive extraction changed after commit')
        return bank['experiences'][task_id]

    new_items = {f'N{i}': fields(raw) for i, raw in enumerate(candidate['memory_items'], 1)}
    active_items = {key: current(bank, key) for key in bank['items'] if current(bank, key)['active']}
    vectors, new_vectors = read_vectors(database), {}
    fill_vectors(new_items.values(), vectors, new_vectors)
    scores = select_candidates(new_items, active_items, {**vectors, **new_vectors})
    candidates = {key: list(ranked) for key, ranked in scores.items()}
    selected = {key: active_items[key] for ids in candidates.values() for key in ids}
    observed = trajectory_evidence(episode, candidate['query'])
    observations = {**candidate_observations(bank, selected), **observed}
    pairs = required_pairs(candidates)
    request = {'task': candidate['query'], 'new_items': new_items, 'old_items': selected,
               'pairs': pairs, 'observations': observations}
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    log = episode / 'consolidation'
    log.mkdir(exist_ok=True)
    write_json(log / f'{stamp}-input.json', request)
    plan_status = 'validated'
    try:
        if pairs:
            messages = [{'role': 'system', 'content': SYSTEM_PROMPT},
                        {'role': 'user', 'content': json.dumps(request, ensure_ascii=False)}]
            for attempt in range(2):
                response, _ = qwen_backend.chat(messages, model=model, temperature=0.0, json_mode=True,
                                                role='consolidation' if not attempt else 'consolidation_repair')
                (log / f'{stamp}-model-{attempt + 1}.txt').write_text(response, encoding='utf-8')
                try:
                    plan = json.loads(response)
                    updated, refs = apply_plan(bank, new_items, candidates, plan, observations, task_id=task_id)
                except (ValueError, KeyError, TypeError) as validation_error:
                    write_json(log / f'{stamp}-validation-{attempt + 1}.json', {'detail': str(validation_error)})
                    if not attempt:
                        messages += [{'role': 'assistant', 'content': response}, {'role': 'user', 'content':
                            'Return the complete corrected plan using the original evidence and field names. '
                            f'Validation failed: {validation_error}. Apply all other schema and decision rules as well. '
                            'Omit revisions without supporting observation text. For any candidate blocked by an '
                            'unresolved conflict or missing merge evidence, use KEEP with a null target.'}]
                else:
                    break
            else:
                plan_status = 'deferred_invalid_plan'
                plan = unresolved_plan(new_items, pairs)
                updated, refs = apply_plan(bank, new_items, candidates, plan, observations, task_id=task_id)
                write_json(log / f'{stamp}-deferred.json', {'reason': plan_status})
            model_calls = attempt + 1
        else:
            plan = {'comparisons': [], 'revisions': [], 'decisions': [
                {'new_id': new_id, 'type': 'ADD', 'target_id': None, 'updated_memory': None,
                 'aliases': [], 'evidence_refs': [], 'reason': 'No old or sibling candidates.'}
                for new_id in new_items]}
            updated, refs = apply_plan(bank, new_items, candidates, plan, observations, task_id=task_id)
            model_calls = 0
        changed = [item_versions[-1]['strategy'] for item_versions in updated['items'].values()
                   if item_versions[-1]['active'] and item_versions[-1]['source_task'] == task_id]
        fill_vectors(changed, vectors, new_vectors)
        query_vector = qwen_backend.embed([candidate['query']])[0]
        unit_vector(query_vector)
        receipt = {'task_id': task_id, 'refs': refs, 'observations': observed, 'plan': plan, 'plan_status': plan_status,
                   'candidate_scores': scores, 'model_calls': model_calls,
                   'elapsed_seconds': perf_counter() - started,
                   'input_key': item_key(candidate_path.read_text(encoding='utf-8')),
                   'query_record': {'id': task_id, 'text': candidate['query'],
                                    'model': qwen_backend.embedding_model(), 'embedding': query_vector}}
        updated['experiences'][task_id] = receipt
        commit(database, bank, updated, new_vectors)
        return receipt
    except Exception as exc:
        # API exception bodies may contain request data. Log only their type here.
        description = str(exc) if type(exc) in (ValueError, KeyError, TypeError, json.JSONDecodeError) else type(exc).__name__
        write_json(log / f'{stamp}-error.json', {'error_type': type(exc).__name__, 'detail': description})
        raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--episode', type=Path, required=True)
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--model', required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    while not (root / 'README.md').is_file() and root != root.parent:
        root = root.parent
    episode, database = args.episode.resolve(), args.database.resolve()
    if not episode.is_relative_to(root) or database.parent != episode.parent / 'memory':
        raise ValueError('Adaptive inputs and DB must be in the same project run')
    from setup.dns_retry import install_dns_retry
    install_dns_retry(qwen_backend)
    receipt = consolidate(episode, database, args.model)
    print(json.dumps({'task_id': receipt['task_id'], 'memory_refs': receipt['refs'],
                      'operations': [row['type'] for row in receipt['plan']['decisions'] + receipt['plan']['revisions']]}))


if __name__ == '__main__':
    main()
