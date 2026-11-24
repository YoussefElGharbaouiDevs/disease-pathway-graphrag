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

Query latency was 2–11 ms in every configuration. Building the semantic index encoded 3,485 sentence contexts on CPU.

## Findings

1. **Neighbour expansion, not semantic boundaries, produces the gain.** Semantic chunking alone scored below the baseline (5 vs 7 development cases) and split three required quotations across chunks. Adding neighbours won DEV01, DEV06, DEV07, DEV09 and DEV16 over B; against A it won DEV01, DEV05, DEV06 and DEV09 and lost DEV10. This does not reproduce the earlier benchmark's semantic-p90 lead, which used other questions and scoring.
2. **Expansion costs context.** Median delivered tokens rose about 1.75× (some answers near the budget), and larger passages leave room for fewer distinct hits (DEV10).
3. **The query policy is neutral here.** It changed the query for 8 development questions and the returned passages for 5, but no pass or fail in any configuration.
4. **Small sample.** Differences of three cases out of 16 assistant-authored development questions are suggestive, not conclusive.

## Open before selection

Structure-240 with neighbour expansion was not tested. Because the gain comes from expansion, that control is needed to decide whether semantic chunking (model-dependent build, lower quote integrity) adds anything. Selection, a written rationale and the single reserved-split run remain to be done, the last only with the author's explicit approval.
