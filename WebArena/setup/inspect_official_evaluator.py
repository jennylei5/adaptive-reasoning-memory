"""Read only the installed evaluator used by this project's experiment."""
import inspect
from importlib import metadata
import hashlib
import json
from pathlib import Path
from webarena.evaluation_harness.evaluators import StringEvaluator

source = inspect.getsource(StringEvaluator)
path = Path(inspect.getfile(StringEvaluator))
output = Path(__file__).resolve().parents[2] / 'experiment_results/admin_20261204_0155/baseline_analysis'
(output / 'official_string_evaluator.py.txt').write_text(source, encoding='utf-8')
record = {'libwebarena_version': metadata.version('libwebarena'), 'installed_file': str(path),
          'installed_file_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
          'class_source_sha256': hashlib.sha256(source.encode()).hexdigest(),
          'read_only_inspection': True, 'benchmark_re_evaluated': False}
(output / 'official_evaluator_audit.json').write_text(json.dumps(record, indent=2), encoding='utf-8')
print(json.dumps(record, indent=2))
