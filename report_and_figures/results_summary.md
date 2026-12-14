# Experimental results

## Setup

The evaluation covers **197 original WebArena tasks**: the first 91 tasks in the Admin evaluation order and all 106 Reddit tasks. No Memory, append-only ReasoningBank, and Adaptive V1 use the same task IDs and order within each site. Each condition starts with an independently initialized website and, where applicable, an empty memory bank.

All methods use `qwen3.7-flash`; memory retrieval uses `qwen3.7-text-embedding` with 2,560 dimensions. Success is measured by WebArena benchmark reward, with Qwen replacing the evaluator model for LLM-based grading checks. Online self-judgment guides memory extraction rather than the reported score.

## Success rate and average steps

SR is the percentage of tasks completed successfully. AS is the mean browser steps across all evaluated tasks. Bold marks the highest SR or lowest AS in each column. Overall values pool tasks across the two sites.

| Method | Admin SR (%) | Admin AS | Reddit SR (%) | Reddit AS | Overall SR (%) | Overall AS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| No Memory | 58.24 | 7.24 | 44.34 | 8.69 | 50.76 | 8.02 |
| ReasoningBank | 53.85 | 8.18 | **52.83** | 8.92 | 53.30 | 8.58 |
| Adaptive V1 | **59.34** | **6.86** | 50.94 | **8.45** | **54.82** | **7.72** |

ReasoningBank solves 105 tasks versus No Memory's 100, with the gain coming from Reddit. Adaptive solves 108 tasks: five more than ReasoningBank on Admin and two fewer on Reddit. Its overall SR is **1.52 percentage points higher**, and AS is **0.86 steps lower**, than ReasoningBank.

### Steps by task outcome

| Method | Overall successful-task steps | Overall failed-task steps |
| --- | ---: | ---: |
| No Memory | **5.08** | 11.05 |
| ReasoningBank | 6.56 | 10.88 |
| Adaptive V1 | 5.56 | **10.34** |

These means use each method's own success/failure sets. On the 86 tasks both memory methods solve, Adaptive averages 5.41 steps versus ReasoningBank's 5.63. The paired comparison favors Adaptive on Admin but ReasoningBank on Reddit, so lower aggregate steps do not imply an improvement on every shared task set.

## Memory size and use

The two sites maintain separate banks; counts below sum the evaluated scopes. Stored items include IDs later deactivated. An injected item is a distinct strategy ID supplied to the agent at least once.

| Method | Stored items | Distinct injected items | Item coverage | Tasks receiving memory |
| --- | ---: | ---: | ---: | ---: |
| ReasoningBank | 545 | 297 | 54.50% | 195/197 |
| Adaptive V1 | 145 | 94 | 64.83% | 93/197 |

Adaptive stores **73.4% fewer strategies**. A larger share of its stored items is retrieved, but fewer tasks receive memory. The smaller bank therefore comes with reduced task coverage. Bank size alone also does not measure API cost: adaptive updates require additional embeddings, comparison calls, and sometimes repairs.

## Update behavior and interpretation

- The **551 extracted candidates** receive **145 ADD, 405 KEEP, and 1 MERGE** decisions. **11 REVISE** operations separately modify old items and are not part of the candidate total.
- **298 KEEP decisions have no item reference**. Most arise from validation failures: 102 batches containing 293 candidates are withheld after both the initial and repaired plans fail. Much of the compression therefore includes withheld updates, rather than established duplicate removal.
- Merged or revised versions reach the agent in only eight Admin tasks and six Reddit tasks, giving these operations limited opportunity to affect results.

The results support a substantially smaller bank with comparable observed performance. The success advantage is modest: Adaptive alone solves 22 tasks and ReasoningBank alone solves 19. Single runs, the nonrandom Admin prefix, and independently generated trajectories and strategies limit conclusions about reliability and the contribution of individual operations.

[Final report](<Final Report_Adaptive Consolidation.pdf>) · [Method overview](adaptive_consolidation_method.png) · [Task IDs](task_ids.json) · [Per-task results](task_metrics_197.csv)
