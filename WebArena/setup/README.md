# Original WebArena Admin + Qwen baselines (Windows / WSL)

This preset runs **No Memory** and **add-only ReasoningBank**, initially on the
182 single-site `shopping_admin` tasks. Adaptive consolidation is not enabled.
It uses the original Admin image, not a WebArena-Verified image.
Report these results as the **Admin subset with Qwen replacements**, rather than
the paper's aggregate scores across all websites/models.

## Settings and limits of the comparison

| Setting | Value |
| --- | --- |
| Chat API | `https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1` |
| Agent / online self-judge / extraction | `qwen3.7-flash`; thinking enabled |
| Embedding API | `qwen3.7-text-embedding`, explicitly **2560 dimensions** |
| Agent / self-judge / extraction temperature | 0.7 / 0 / 1 |
| Task interaction limit | 30 steps |
| Retrieval | Top **1 prior experience**, containing all its extracted items |
| Extraction and consolidation | Up to 3 complete items per trajectory; append all |
| Order | Numeric task ID, one sequential pass; independent empty banks |
| Runtime | BrowserGym 0.14.1; Python 3.13; CPU-only Torch |
| Benchmark | Installed `libwebarena==0.0.4` task catalog and evaluator |

The repository's vendored `third_party/webarena` contains modified annotations
and evaluator behavior. This preset deliberately selects the original installed
catalog/evaluator, checks for accidental shadowing, and generates local metadata
from that same package. Do not combine it with the vendored catalog. Existing
agent, extraction, and self-judge prompts in this checkout are retained.

This is a **Qwen replacement experiment**, not a numerical replication of the
paper's GPT/Gemini results. Gemini embedding dimension 3072 is replaced by Qwen's
maximum 2560. The public `Qwen/Qwen3-0.6B` tokenizer is a **proxy** for prompt
budgeting; an exact Qwen3.7 tokenizer is not assumed. Only tokenizer files are
downloaded, not model weights. The existing agent limits of 126000 input tokens
and 65536 output tokens are retained as code settings.

Some original WebArena benchmark checks use GPT as an LLM judge. Those calls are
also routed to Qwen because GPT is unavailable, preserving the original grading
prompts, temperature, top-p and 768-token cap. This is a further judge-model
substitution that must be disclosed in a report. The preflight checks the small
cap with thinking enabled; if a real grading call truncates, execution stops.
Do not silently raise limits or change thinking for only one method.

Model aliases can change on the provider side. Keep the same model configuration
for both methods; the run manifest and API usage log record the requested and
returned model information where available. `installed-qwen.txt` records actual
resolved dependencies after installation.

For Python 3.13 compatibility, `compat-qwen.txt` replaces Playwright 1.44's old
`greenlet==3.0.3` dependency with `greenlet==3.2.4`. Playwright itself and its
Chromium revision remain fixed. This is a runtime compatibility adjustment, not
an agent/benchmark parameter change; browser operation is checked by preflight.

## First installation

Start Docker Desktop and enable WSL integration for Ubuntu. In **PowerShell**, at
the project root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\WebArena\setup\setup_admin.ps1 -Action Create
```

The script loads `D:\rb-images\shopping_admin_final_0719.tar` if the original
image is missing, creates `rb-wa-admin`, and configures
`http://localhost:18020/admin`. Keep the original image for later resets and
adaptive experiments. Only this project's labeled container is reset by scripts.

Open **Ubuntu / WSL**, then run:

```bash
cd '/mnt/c/Users/13056/Desktop/Fall2026/data mining/project/final project_reasoningbank/reasoning-bank-main'
bash WebArena/setup/install_qwen.sh
```

This uses the existing WSL `~/.local/bin/uv` and creates a dedicated Linux runtime
under `~/.local/share/reasoning-bank-main-qwen/` (Python, dependencies, browser,
tokenizer and NLTK data). Source code, configs and results remain in this project.
Keeping runtime files on WSL's native disk avoids slow `/mnt/c` library loading.
The earlier `.venv-qwen` and `.cache` downloads in the project are not used as the
active Python environment. It does not run the root `uv sync`, which
would install extra benchmarks and GPU dependencies. If Playwright reports
missing Linux system libraries, in WSL run:

```bash
source WebArena/setup/admin_env.sh
python -m playwright install-deps chromium
```

That last command may ask for the Ubuntu sudo password. It installs browser
system libraries, not model weights.

## Validate, then run

In WSL, at the project root:

```bash
bash WebArena/setup/run_admin.sh both smoke
```

Paste your API Key at the hidden terminal prompt and press Enter. Do not paste
it into chat or a source file. The preflight checks package versions, task
catalog consistency, agent construction, tokenizer, browser login, two small
chat calls and one embedding request. Then each method runs the first two Admin
tasks. These are only pipeline checks, not reported benchmark results.

After **both smoke runs complete**, run the full experiment:

```bash
bash WebArena/setup/run_admin.sh both full
```

That is 182 tasks per method (364 total), plus online judging/extraction for
ReasoningBank. Every new method starts by recreating the labeled Admin container
from the original image. Smoke memory is never reused in a full run. Website
state evolves within each pass; do not manually use the Admin UI during a run.
No Memory skips online self-judging and extraction; its benchmark evaluation
still runs normally.

You can run one method using `no_memory` or `reasoningbank` instead of `both`.
For a fresh repeated experiment, add a new tag, for example:

```bash
bash WebArena/setup/run_admin.sh both smoke retry-02
```

An existing result directory is never overwritten. Failures stop the pipeline;
they are not silently skipped or converted into ordinary task failures. API
errors, browser errors and model outputs rejected by the scaffold are retained
for diagnosis. Do not reset the container and then resume a partial online run:
its website state would no longer match the checkpoint. A scientifically clean
restart uses a new tag, fresh website and empty memory for both methods.

## Results

Results live under:

```text
WebArena/runs/admin_qwen37/baseline-v1/
  smoke/{no_memory,reasoningbank}/
  full/{no_memory,reasoningbank}/
```

Each method contains task trajectories, `manifest.json`, `api_usage.jsonl`, stage
checkpoints and `metrics.json`; ReasoningBank also contains its own memory bank
and embedding cache. The manifest records task/config/source hashes and the
Admin image identity. API keys are not written to these logs.

`metrics.json` includes Table 1 success rate and Table 4 average steps among
successful tasks and among failed tasks. These use BrowserGym `cum_reward` and
`n_steps`, **not** the online self-judge's labels. If a group has zero tasks its
conditional average is null. Partial runs are labeled incomplete and are not
full benchmark results. Recalculate using:

```bash
source WebArena/setup/admin_env.sh
python WebArena/summarize_results.py WebArena/runs/admin_qwen37/baseline-v1/full/reasoningbank
```

Offline regression checks (no API charges):

```bash
source WebArena/setup/admin_env.sh
python -m unittest discover -s WebArena/tests -v
```

References: [official ReasoningBank code](https://github.com/google-research/reasoning-bank),
[original WebArena environment instructions](https://github.com/web-arena-x/webarena/blob/main/environment_docker/README.md),
[Qwen embedding API dimensions](https://help.aliyun.com/en/model-studio/text-embedding-synchronous-api).
