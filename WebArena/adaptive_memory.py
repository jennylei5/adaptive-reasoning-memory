"""Validate and apply a whole task's consolidation plan to a copy of the bank."""
from copy import deepcopy
from itertools import combinations
import re

from adaptive_store import current, resolve

RELATIONS = {'UNRELATED', 'COMPATIBLE', 'CONFLICT', 'UNCERTAIN'}
KINDS = {'duplicate', 'subsumed', 'covers', 'complementary', 'separate'}
REVERSE_KIND = {'subsumed': 'covers', 'covers': 'subsumed'}
DIMENSIONS = ('goal', 'conditions', 'actions', 'unique', 'evidence')
FIELDS = ('title', 'description', 'content')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fields(text):
    matches = list(re.finditer(r'^##[ \t]+(Title|Description|Content)\b[ \t]*:?[ \t]*', text, re.M))
    result = {match[1].lower(): text[match.end():matches[i + 1].start() if i + 1 < len(matches) else len(text)].strip()
              for i, match in enumerate(matches)}
    require(len(matches) == 3 and set(result) == set(FIELDS) and all(result.values()),
            'Adaptive candidate needs three nonempty fields.')
    return result


def render(strategy, number=None):
    header = f'# Memory Item {number}\n' if number is not None else ''
    return header + '\n'.join(f'## {name.capitalize()} {strategy[name]}' for name in FIELDS)


def required_pairs(candidates):
    return [(new_id, old_id) for new_id, ids in candidates.items() for old_id in ids] + list(combinations(candidates, 2))


def validate_evidence(refs, observations, *, mandatory=False, task_prefix=None):
    require(isinstance(refs, list), 'evidence_refs must be an array')
    require(not mandatory or bool(refs), 'A modifying operation needs observation evidence')
    require(task_prefix is None or any(isinstance(entry, dict) and isinstance(entry.get('ref'), str)
                                      and entry['ref'].startswith(task_prefix) for entry in refs),
            'A revision needs evidence from the current task')
    for entry in refs:
        require(isinstance(entry, dict), 'Invalid evidence record')
        ref, quote = entry.get('ref'), entry.get('quote')
        require(isinstance(ref, str) and ref in observations and isinstance(quote, str)
                and len(quote.strip()) >= 4 and (quote in observations[ref]['observation']
                    or quote in observations[ref]['previous_action_error']),
                f'Unverifiable observation quote: {ref}')


def validate_strategy(value):
    require(isinstance(value, dict) and set(value) == set(FIELDS)
            and all(isinstance(x, str) and 0 < len(x.strip()) <= 2000 for x in value.values())
            and not any(re.search(r'^\s*#{1,3}\s+(?:Memory Item|Title|Description|Content)\b', x, re.M | re.I)
                        for x in value.values()), 'Invalid updated memory fields')


def apply_plan(bank, new_items, candidates, plan, observations, *, task_id):
    require(isinstance(plan, dict) and set(plan) == {'comparisons', 'decisions', 'revisions'}
            and all(isinstance(value, list) and all(isinstance(row, dict) for row in value)
                    for value in plan.values()), 'Invalid consolidation plan shape')
    comparisons = {}
    expected = set(required_pairs(candidates))
    for row in plan['comparisons']:
        pair = row['new_id'], row['other_id']
        relation, kind = row['relation'], row['kind']
        require(pair in expected and pair not in comparisons, f'Unexpected comparison {pair}')
        require(relation in RELATIONS and (kind in KINDS if relation == 'COMPATIBLE' else kind is None)
                and isinstance(row['blocks_update'], bool)
                and all(isinstance(row.get(field), str) and row[field].strip() for field in DIMENSIONS),
                f'Invalid comparison for {pair}')
        comparisons[pair] = row
    require(set(comparisons) == expected, 'A required pair was not compared')

    def relation_to(new_id, target):
        pair = comparisons.get((new_id, target))
        if pair is not None:
            return pair
        reverse = comparisons.get((target, new_id))
        if reverse and reverse['kind'] in REVERSE_KIND:
            return {**reverse, 'kind': REVERSE_KIND[reverse['kind']]}
        return reverse

    decisions, revisions, modified = {}, {}, set()
    for row in plan['revisions']:
        new_id, target = row['new_id'], row['target_id']
        require(new_id in candidates and target in candidates[new_id] and target not in modified,
                'Invalid or repeated revision target')
        require(relation_to(new_id, target)['relation'] != 'UNRELATED', 'Cannot revise an unrelated item')
        require(row['type'] == 'REVISE' and row['mode'] in {'rewrite', 'deactivate'}
                and isinstance(row['reason'], str) and row['reason'].strip(), 'Invalid revision')
        if row['mode'] == 'rewrite':
            validate_strategy(row['updated_memory'])
            require(row['updated_memory'] != current(bank, target)['strategy'], 'An unchanged rule is not a revision')
        else:
            require(row['updated_memory'] is None, 'Deactivation must preserve the last text')
        validate_evidence(row['evidence_refs'], observations, mandatory=True, task_prefix=f'webarena.{task_id}:')
        modified.add(target)
        revisions[target] = row

    for row in plan['decisions']:
        new_id, target, operation = row['new_id'], row['target_id'], row['type']
        require(new_id in new_items and new_id not in decisions, 'Missing or repeated new item decision')
        require(operation in {'ADD', 'KEEP', 'MERGE'} and isinstance(row['reason'], str)
                and row['reason'].strip(), 'Invalid new item decision')
        pair = relation_to(new_id, target)
        aliases = row['aliases']
        require(isinstance(aliases, list) and all(isinstance(x, str) for x in aliases), 'Invalid aliases')
        if operation == 'MERGE':
            validate_evidence(row['evidence_refs'], observations, mandatory=True)
            require(target in candidates[new_id] and target not in modified and pair['kind'] == 'complementary',
                    'MERGE requires an unmodified, complementary old candidate')
            validate_strategy(row['updated_memory'])
            require(row['updated_memory'] != current(bank, target)['strategy'], 'A merge must add useful content')
            modified.add(target)
            for alias in aliases:
                require(alias in candidates[new_id] and alias not in modified
                        and relation_to(new_id, alias)['kind'] == 'duplicate', 'Invalid merge redirect')
                modified.add(alias)
        else:
            unchanged_echo = operation == 'ADD' and row['updated_memory'] == new_items[new_id]
            require((row['updated_memory'] is None or unchanged_echo) and not aliases,
                    'Only MERGE may change text or redirect IDs')
            if operation == 'ADD':
                require(target is None, 'ADD cannot point at an existing item')
                for old_id in candidates[new_id]:
                    old_pair = relation_to(new_id, old_id)
                    if old_id not in revisions:
                        require(old_pair['kind'] not in {'duplicate', 'subsumed'},
                                'ADD would duplicate a covering old strategy')
            elif target is not None:
                revised_here = target in revisions and revisions[target]['new_id'] == new_id and revisions[target]['mode'] == 'rewrite'
                require(revised_here or (pair and pair['kind'] in {'duplicate', 'subsumed'}),
                        'KEEP reference requires a duplicate, covering or rewritten item')
        if operation != 'KEEP' or target is not None:
            for (left, right), pair in comparisons.items():
                if new_id not in (left, right):
                    continue
                other = right if left == new_id else left
                if pair['relation'] == 'UNCERTAIN' and pair['blocks_update'] and other not in revisions:
                    require(False, 'Update would ignore a relevant unknown')
                if pair['relation'] == 'CONFLICT' and other in candidates[new_id] and other not in revisions:
                    require(False, 'Update would ignore an unresolved old-item conflict')
        decisions[new_id] = row
    require(set(decisions) == set(new_items), 'Every candidate needs a decision')
    for (left, right), pair in comparisons.items():
        if right not in decisions:
            continue
        live = [decisions[key]['type'] != 'KEEP' or decisions[key]['target_id'] for key in (left, right)]
        require(not all(live) or (pair['relation'] != 'CONFLICT' and not pair['blocks_update']),
                'Do not accept both sides of a conflicting or unresolved sibling pair')
        require(pair['kind'] != 'duplicate' or not all(decisions[k]['type'] == 'ADD' for k in (left, right)),
                'Equivalent siblings cannot both be added')

    result = deepcopy(bank)

    def write_item(item_id, strategy, operation, row, *, active=True, redirect=None):
        history = result['items'].setdefault(item_id, [])
        history.append({'id': item_id, 'version': len(history) + 1, 'strategy': strategy,
                        'active': active, 'redirect': redirect, 'operation': operation,
                        'source_task': task_id, 'evidence_refs': [] if operation == 'ADD' else row['evidence_refs']})

    for target, row in revisions.items():
        rewritten = row['mode'] == 'rewrite'
        write_item(target, row['updated_memory'] if rewritten else current(result, target)['strategy'],
                   'REVISE', row, active=rewritten)
    for new_id, row in decisions.items():
        if row['type'] == 'ADD':
            write_item(f'M{task_id}.{new_id[1:]}', new_items[new_id], 'ADD', row)
        elif row['type'] == 'MERGE':
            target = row['target_id']
            write_item(target, row['updated_memory'], 'MERGE', row)
            for alias in row['aliases']:
                write_item(alias, current(result, alias)['strategy'], 'MERGE', row, active=False, redirect=target)

    def reference(new_id, seen):
        require(new_id not in seen, 'Cyclic sibling references')
        row = decisions[new_id]
        if row['type'] == 'ADD':
            return f'M{task_id}.{new_id[1:]}'
        target = row['target_id']
        if target in decisions:
            target = reference(target, seen | {new_id})
            require(target is not None, 'Cannot reuse a rejected sibling')
        if target is not None:
            require(resolve(result, target) is not None, 'Cannot reference a deactivated item')
        return target

    refs = list(dict.fromkeys(ref for new_id in new_items if (ref := reference(new_id, set())) is not None))
    return result, refs
