"""Build bounded evidence from trusted, locally recorded BrowserGym steps."""
from collections import Counter
import gzip
import pickle
import re


def trajectory_evidence(episode, query):
    paths = sorted(((int(m[1]), path) for path in episode.glob('step_*.pkl.gz')
                    if (m := re.fullmatch(r'step_(\d+)\.pkl\.gz', path.name))))
    if not (episode / 'trajectory_complete.json').is_file() or not paths:
        raise ValueError('A complete local trajectory is required for consolidation.')
    frames = []
    for number, path in paths:
        with gzip.open(path, 'rb') as stream:
            step = pickle.load(stream)
        obs = step.obs or {}
        lines = [line.strip() for line in str(obs.get('axtree_txt') or '').splitlines() if line.strip()]
        frames.append((number, step.action or '', lines, str(obs.get('last_action_error') or '')))

    words = set(re.findall(r'\w{4,}', query.lower()))
    records = {}
    previous, previous_action = [], ''
    for index, (number, action, lines, error) in enumerate(frames):
        # Compare across frames without requiring a next action. The last frame is often
        # the only observation of the last Save. Ignore dynamic element numbers in diffs.
        normalized = [re.sub(r'^\[\S+\]\s+', '', line) for line in lines]
        prior = Counter(previous)
        bids = re.findall(r"\(\s*['\"]([\w-]+)['\"]", previous_action + '\n' + action)
        explicit = [line for line in lines if any(line.startswith(f'[{bid}] ') for bid in bids)]
        changed = []
        for line, plain in zip(lines, normalized):
            if prior[plain]:
                prior[plain] -= 1
            else:
                changed.append(line)
        related = [line for line in lines if words.intersection(re.findall(r'\w{4,}', line.lower()))]
        key_fields = [line for line in changed if re.search(r"value=|alert|success|error|records found|saved", line, re.I)]
        snippets = list(dict.fromkeys(explicit[:12] + key_fields[:12] + related[:10] + changed[:12]))
        budget = 2800 if index == len(frames) - 1 else 1150
        ref = f'{episode.name}:S{number}'
        records[ref] = {'action_from_this_observation': str(action)[:700],
                        'observation': '\n'.join(snippets)[:budget], 'previous_action_error': error[:400],
                        'last_saved_observation': index == len(frames) - 1}
        previous, previous_action = normalized, str(action)
    return records
