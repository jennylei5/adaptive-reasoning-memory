"""Inspect only field names and a bounded prompt sample in recorded project data."""
import gzip
import json
from pathlib import Path
import pickle

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'experiment_results/admin_20261204_0155/attempt02'
for method in ('reasoningbank', 'no_memory'):
    folder = BASE / f'results/full/{method}/webarena.65'
    with gzip.open(folder / 'step_0.pkl.gz', 'rb') as handle:
        step = pickle.load(handle)
    print(method, 'step_fields', list(vars(step)))
    print('obs_fields', list((step.obs or {}).keys()))
    print('agent_info_fields', list((step.agent_info or {}).keys()))
    for n, message in enumerate((step.agent_info or {}).get('chat_messages', [])):
        print('message', n, type(message).__name__, str(message)[:2500])
    print('other_fields', json.dumps({key: str(value)[:1000] for key, value in vars(step).items()
         if key not in ('obs', 'agent_info')}, ensure_ascii=False))
bank = BASE / 'results/full/reasoningbank/memory/shopping_admin.jsonl'
row = json.loads(bank.read_text(encoding='utf-8').splitlines()[0])
print('bank_schema', {key: type(value).__name__ for key, value in row.items()})
print('item_sample', row['memory_items'][0])
