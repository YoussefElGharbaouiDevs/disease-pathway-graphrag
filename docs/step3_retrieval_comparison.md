# Step 3 — Controlled retrieval comparison (development data only)

Run on 21 November 2026, Windows `.venv`, pinned MiniLM `c9745ed1`, CPU. Results: `.local/evaluation_runs/comparison_20261121T004339Z/`. **No configuration has been selected.** The reserved split was not loaded.

## Preparation (step 0)

A confirmed defect was fixed before comparing: publication backmatter under headings the builder missed (curly-apostrophe author contributions, CRediT statements, declarations, disclosures, author details, licence notices and editorial blocks) was searchable. 89 reviewed element-level role corrections, each pinned to the original element text hash, remove it. S012's abstract and S015's results table, found under the same headings, were deliberately left unchanged. The baseline index was rebuilt as revision 2 (`paper_index_structure240_r2.sqlite`, 746 chunks); claim mapping (27/27) and all 29 evaluation anchors are unchanged. Evaluation metadata moved to [v1.2](../evaluation/v1_2/README.md); v1 and v1.1 still validate from their snapshots.

## Design

Same corpus (16 papers, local profile), same hybrid retriever (BM25 + MiniLM, RRF k = 60, top 50 per ranker), same budget (5 passages, 4,096 reference tokens). One factor varied at a time:

- **Chunking**: A structure-240 (baseline); B semantic p90 (the benchmarked `semantic_chunks` code, boundaries from the pinned model); C semantic p90 + neighbour expansion (each hit may add its adjacent passages from the same source and section when the budget allows; the hit itself is never dropped for its neighbours).
- **Query policy**: baseline stop list vs keeping causal and disease terms (`cause`, `disease`, `diagnosis`, `chronic`…).

Scored on evaluation v1.2 development (16 supported cases) and on the paper-evidence groups of the 11 answer-type product development questions. Graph facts are excluded from these scores.

## Results

| Config | Dev strict /16 | Dev collective /16 | Product /11 | Quote integrity | Dev median tokens | Chunks |
|---|---:|---:|---:|---:|---:|---:|
| A structure-240, baseline query | 7 | 7 | 2 | 23/24 | 1,350.5 | 746 |
| A structure-240, causal terms kept | 7 | 7 | 2 | 23/24 | 1,350.5 | 746 |
| B semantic p90, baseline query | 5 | 5 | 3 | 21/24 | 1,484 | 764 |
| B semantic p90, causal terms kept | 5 | 5 | 3 | 21/24 | 1,484 | 764 |
| C semantic p90 + neighbours, baseline query | 10 | 10 | 4 | 21/24 | 2,366.5 | 764 |
| C semantic p90 + neighbours, causal terms kept | 10 | 10 | 4 | 21/24 | 2,366.5 | 764 |
| D structure-240 + neighbours (control, 24 Nov), either query | 8 | 8 | 2 | 23/24 | 2,687.5 | 746 |

Query latency was 2–11 ms in every configuration. Building the semantic index encoded 3,485 sentence contexts on CPU.

## Findings

1. **Neighbour expansion, not semantic boundaries, produces the gain.** Semantic chunking alone scored below the baseline (5 vs 7 development cases) and split three required quotations across chunks. Adding neighbours won DEV01, DEV06, DEV07, DEV09 and DEV16 over B; against A it won DEV01, DEV05, DEV06 and DEV09 and lost DEV10. This does not reproduce the earlier benchmark's semantic-p90 lead, which used other questions and scoring.
2. **Expansion costs context.** Median delivered tokens rose about 1.75× (some answers near the budget), and larger passages leave room for fewer distinct hits (DEV10).
3. **The query policy is neutral here.** It changed the query for 8 development questions and the returned passages for 5, but no pass or fail in any configuration.
4. **Small sample.** Differences of three cases out of 16 assistant-authored development questions are suggestive, not conclusive.

## Control run D (24 November 2026)

Structure-240 with neighbour expansion (`.local/evaluation_runs/comparison_20261124T144939Z/`) separates expansion from semantic boundaries. Expansion helps on either chunking (A 7 → D 8), and semantic boundaries add to it only when combined with expansion: C beats D on DEV01, DEV06 and DEV09, loses DEV10, scores 4 vs 2 product cases, and delivers fewer tokens (median 2,366.5 vs 2,687.5) because its passages are tighter. D keeps better quote integrity (23/24 vs 21/24), which the strict scores already reflect.

## Selection (24 November 2026)

**Configuration C is selected and locked**: semantic p90 index (`paper_index_semantic_p90_r2.sqlite`) with neighbour expansion, hybrid BM25 + pinned MiniLM, RRF k = 60, baseline query, 5 passages / 4,096 reference tokens. It is now the retriever's default, so the explorer and the runners use it. [`evaluation/v1_2/final_configuration.json`](../evaluation/v1_2/final_configuration.json) records the index and code hashes, the selection data and the rationale.

**Rationale.** C leads on both development question sets (10/16 and 4/11) and delivers fewer tokens than D. Expansion helps on either chunking; semantic boundaries add to it only in combination. Accepted trade-off: 21/24 development quotes intact in single passages versus 23/24 for structure-240. The margin over D is two of 16 assistant-authored cases, so this is the best configuration on our development data, not a general result.

**Reserved run.** `src/evaluation/run_reserved.py` runs the 20 reserved questions once: it refuses unless the index, code and settings match the lock, refuses a second run, and reads the gold answers only after every question has been retrieved. Any later change informed by its results needs a new reserved set for a fresh claim.

## Reserved result (24 November 2026, run once)

| Split | Retrieved strict | Retrieved collective | Quote integrity | Median tokens |
|---|---:|---:|---:|---:|
| Development (selection data) | 10/16 | 10/16 | 21/24 | 2,366.5 |
| **Reserved final** | **13/16** | **13/16** | 20/21 | 2,140 |

Recorded in `evaluation/v1_2/reserved_result.json`; full run in `.local/evaluation_runs/`. The reserved score is higher than the development score, which suggests the selection did not overfit the development questions. It does not show the reserved questions are representative: 16 cases is a small sample, the splits use partly different papers (several reserved sources appear in no development question), and all questions were written by the assistant. This is a retrieval score only — whether the passages are turned into a correct, safe answer is assessed later. No further retrieval tuning may be claimed against this reserved set.
