# Adaptive Consolidation for Reasoning Memory in Web Agents

This project extends [ReasoningBank](https://github.com/google-research/reasoning-bank) with adaptive consolidation for web-agent memory. It reproduces the baseline with Qwen models and compares newly extracted strategies with existing advice before deciding which items to add, reuse, merge, or revise.

[Final report](<report_and_figures/Final Report_Adaptive Consolidation.pdf>) · [Results summary](report_and_figures/results_summary.md) · [Task IDs](report_and_figures/task_ids.json) · [Per-task results](report_and_figures/task_metrics_197.csv)

## Method

![Adaptive consolidation workflow](report_and_figures/adaptive_consolidation_method.png)

After each task:

1. The baseline self-judge estimates success or failure, and the extractor produces up to three strategies.
2. Each new strategy's title, description, and content are embedded. Cosine similarity selects up to three active old items as comparison candidates.
3. An LLM (Qwen) compares goals, conditions, actions, unique details, and recorded evidence, then proposes an update plan.
4. The program validates the plan and commits accepted updates with version history and experience references.

The operations are:

- **ADD:** store a distinct strategy.
- **KEEP:** reuse an existing strategy, or withhold a candidate when the comparison remains unresolved.
- **MERGE:** combine compatible, complementary details.
- **REVISE:** correct or deactivate an old rule using supporting observations from the current task.

Failed plans receive one repair attempt. If repair also fails, the batch is withheld and the existing bank stays unchanged. Future agents retain the baseline's Top-1 retrieval over historical task queries and read the strategies referenced by the selected experience.

## Results

Single-run evaluation covers **197 original WebArena tasks**: an ordered, nonrandom prefix of 91 Admin tasks and all 106 Reddit tasks. Each method uses the same task IDs and order within each site, with independent environments and memory banks.

SR is benchmark success rate; AS is average browser steps over all tasks. Bold marks the highest SR or lowest AS in each column.

| Method | Admin SR (%) | Admin AS | Reddit SR (%) | Reddit AS | Overall SR (%) | Overall AS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| No Memory | 58.24 | 7.24 | 44.34 | 8.69 | 50.76 | 8.02 |
| ReasoningBank | 53.85 | 8.18 | **52.83** | 8.92 | 53.30 | 8.58 |
| Adaptive V1 | **59.34** | **6.86** | 50.94 | **8.45** | **54.82** | **7.72** |

## Experimental settings

| Setting | Value |
| --- | --- |
| Agent, self-judge, extractor, consolidation | `qwen3.7-flash`; thinking enabled |
| Embedding | `qwen3.7-text-embedding`; 2,560 dimensions |
| Temperatures | Agent 0.7; judge 0; extraction 1.0; consolidation 0 |
| Browser step limit | 30 per task |
| Retrieval for the agent | Top-1 historical task query |
| Candidate retrieval for consolidation | Top-3 active strategy items |
| Scoring | Original WebArena workflow via `libwebarena==0.0.4` |
| Runtime | Python 3.13; BrowserGym 0.14.1; Playwright 1.44.0 |

Some benchmark grading checks use an LLM; those calls also use Qwen while retaining the grading prompts and configured limits. Online self-judgment supplies memory-construction labels, while benchmark reward determines the reported SR.

## Code layout

| Location | Purpose |
| --- | --- |
| `WebArena/run.py`, `agents/` | Browser agent |
| `WebArena/autoeval/`, `induce_memory.py` | Self-judgment and strategy extraction |
| `WebArena/memory_management.py` | Historical-query retrieval |
| `WebArena/consolidate_memory.py` | Item search and LLM update planning |
| `WebArena/adaptive_memory.py`, `adaptive_store.py` | Validation, versions, references, and commits |
| `WebArena/adaptive_evidence.py` | Observation excerpts for update evidence |
| `WebArena/prompts/` | Memory and consolidation prompts |
| `WebArena/setup/` | Installation, website setup, and experiment helpers |
| `WebArena/tests/` | Offline regression checks |
| `report_and_figures/` | Report, method diagram, final results, and task scope |
| `readme_RB.md` | Preserved upstream project documentation |

The inherited `SWE-Bench/` and `third_party/` directories are retained. The reported experiments concern WebArena Admin and Reddit.

## Setup

The setup uses **Windows, Ubuntu under WSL 2, and Docker Desktop**, with `uv` installed in WSL (default: `~/.local/bin/uv`) and access to the Qwen chat and embedding APIs. Obtain the original Admin and Reddit images using the [WebArena environment instructions](https://github.com/web-arena-x/webarena/blob/main/environment_docker/README.md). The website helpers default to archives in `D:\rb-images`; use `-ArchivePath` for another location.

In Ubuntu, from the repository root:

```bash
bash WebArena/setup/install_qwen.sh
source WebArena/setup/admin_env.sh
read -r -s -p "Qwen API key: " DASHSCOPE_API_KEY
echo
export DASHSCOPE_API_KEY
```

The installer uses `WebArena/requirements-qwen.txt` and `WebArena/setup/compat-qwen.txt`. Model names and API settings are defined in `admin_env.sh`. Keep its evaluator configuration when reproducing the reported results.

## Run experiments

Run from the repository root with a fresh website and new output directory for each condition. Use `--end_index 2` for an initial smoke test in a separate output directory.

### Admin: first 91 tasks

Reset Admin in PowerShell:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\WebArena\setup\setup_admin.ps1 -Action Reset
```

Then run in Ubuntu:

```bash
source WebArena/setup/admin_env.sh
python WebArena/setup/prepare_data.py --website shopping_admin
python WebArena/setup/preflight.py --website shopping_admin --api

rb_method=adaptive  # or no_memory / reasoningbank
rb_output="$RB_ROOT/WebArena/runs/public/admin91/$rb_method"
python WebArena/pipeline_memory.py \
  --website shopping_admin --memory_mode "$rb_method" \
  --end_index 91 --output_dir "$rb_output"
python WebArena/summarize_results.py "$rb_output"
```

### Reddit: 106 tasks

Reset Reddit in PowerShell:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\WebArena\setup\setup_reddit.ps1 -Action Reset -Method adaptive
```

Then run in Ubuntu with the same method:

```bash
rb_method=adaptive  # must match -Method above
source WebArena/setup/reddit_env.sh "$rb_method"
python WebArena/setup/prepare_data.py --website reddit
python WebArena/setup/preflight.py --website reddit --api

rb_output="$RB_ROOT/WebArena/runs/public/reddit106/$rb_method"
python WebArena/pipeline_memory.py \
  --website reddit --memory_mode "$rb_method" \
  --output_dir "$rb_output"
python WebArena/summarize_results.py "$rb_output"
```

Repeat with `no_memory` or `reasoningbank`, resetting the site for each condition. Check each run's `manifest.json` against [task_ids.json](report_and_figures/task_ids.json). Use `--resume` only when the original website and memory state are preserved. Detailed setup notes are in [WebArena/setup/README.md](WebArena/setup/README.md).

### Offline checks

```bash
source WebArena/setup/admin_env.sh
python -m unittest discover -s WebArena/tests -v
```

These checks do not execute benchmark tasks or make model API calls.

## Attribution and license

The baseline implementation is adapted from [Google Research's ReasoningBank repository](https://github.com/google-research/reasoning-bank) and the paper [ReasoningBank: Scaling Agent Self-Evolving with Reasoning Memory](https://arxiv.org/abs/2509.25140). The original README is preserved as [readme_RB.md](readme_RB.md).

This project's additions are the Qwen reproduction setup, adaptive consolidation implementation, and the reported experimental analysis. Original attribution and license notices are retained; see [LICENSE](LICENSE).

