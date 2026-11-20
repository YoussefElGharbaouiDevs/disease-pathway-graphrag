# Step 1 — Corpus reconciliation and the shared paper retriever

Implemented on 20 November 2026 for the revised plan that followed the [panel review](panel_review_1.md). Status: **integrated, provisional**. Nothing here selects a final retrieval configuration.

## What changed

**One eligibility policy.** Both the page-text pipeline (Neo4j) and the structured pipeline now decide which papers to read through the same function and an explicit deployment profile:

| Profile | Eligible register statuses | Use |
|---|---|---|
| `local` | `available`, `local_research` | This research machine (16 papers, including S016 and S018) |
| `public` | `available` only | Anything published, shared or deployed (14 papers) |

A file existing on disk never makes a source eligible, and an unknown status is rejected. The extraction scripts and the index builder require `--profile`; they no longer pick a corpus implicitly.

**Truthful processing state.** The register's single `processing_status` field was stale: S016 and S018 claimed to await structured extraction, and the Jensen supplements claimed not to be imported. Each source now has a `processing` object with one entry per stage (page extraction, structured extraction, structured indexes, Neo4j import, claim review), derived from on-disk manifests by `src/extraction/corpus_inventory.py`. Extraction scripts no longer write to the register. The versioned [corpus inventory](../ressources/corpus_inventory.json) lists exactly which papers and pages each index contains. Neo4j contents are taken from the saved verified import report, not a live query.

| Store | Papers | Pages | Notes |
|---|---:|---:|---|
| Neo4j page passages | 14 | 165 | Imported 9 Nov; `available` papers only |
| Structured extraction | 16 | 200 | Adds S016 and S018 |
| `paper_index.sqlite` | 16 | 200 | 320-word windows, built before the S016 correction — **superseded** |
| `paper_index_structure240.sqlite` | 16 | 200 | 240-word structure windows, corrections applied — **provisional baseline** |

**Provisional baseline index.** Structure-240 (780 chunks, the same count as the benchmarked `structure_240`) was built with the current corrections next to the old index; the old one was not modified. The repaired S016 trial-table heading reads `Canakinumab` in the new index and remains split in the old one. All 28 evaluation `prepared_element` anchors resolve in both.

**Claim-to-element mapping.** The 27 reviewed claims are anchored to whole-page offsets, which cannot be reused in the structured index. `src/retrieval/claim_mapping.py` locates each quote among the index's elements, ignoring whitespace only: 24 exact, 2 whitespace-normalized (C013, C014) and 1 spanning two elements (C004). All 27 land on their own PDF page in returnable elements. Claim quotes and page offsets were not edited.

**Shared retriever.** `src/retrieval/paper_retriever.py` is the only passage retriever used by the explorer and by the evaluation runner:

- `hybrid` (default): BM25 plus MiniLM `all-MiniLM-L6-v2@c9745ed1`, reciprocal-rank fusion with k = 60 over the top 50 of each ranker — the parameters of the saved comparison. The pinned snapshot is loaded once at startup; if it is unavailable the program stops. It never falls back silently.
- `bm25_diagnostic`: lexical only, labelled in every result.
- Budget: at most 5 whole passages and 4,096 tokens, counted by an independently loaded reference tokenizer pinned in the rubric, so a different embedding model cannot change the budget.
- Query: the existing stop-list baseline, plus the complete diagnosis name kept as one phrase.

**Explorer and answer path.** Neo4j still supplies backward paths and reviewed claims. Text search is no longer restricted to pages that back the selected claims; it covers every eligible indexed paper. Retrieved passages appear in a separate disease-level section, **Unreviewed candidate passages**, with source, PDF page, element IDs, citation link and the retrieval mode. They are never shown in the arrow panels and are never presented as explanations. A passage that contains a reviewed claim already shown is labelled as such and not repeated. The same separation applies to the Markdown export and `/evidence.json`. Gap wording now says the search covered the indexed corpus, not the scientific literature.

**Development runner.** `src/evaluation/run_development.py` loads gold-free development questions, calls the same retriever (through the explorer's own answer path when a diagnosis resolves) and reports separately: (a) evidence retrieved, (b) reviewed claims supplied deterministically by claim selection, (c) their combination. Supplied claims never count as retrieval. Quote integrity, strict coverage and collective (adjacent-passage) coverage are reported separately. It never loads the reserved split.

**Evaluation versions.** `evaluation/v1/` is unchanged. Its pinned inputs were copied byte-for-byte to `evaluation/v1/pinned_inputs/` before any edit, and v1 now validates from that snapshot. [`evaluation/v1_1/`](../evaluation/v1_1/README.md) re-pins the corrected inputs; its questions, evidence and rubric are identical to v1 and it is not a fresh holdout.

## Live acceptance (Windows, project `.venv`)

63/63 tests passed. Neo4j started cleanly; a read-only check confirmed 681 diagnoses, 4,014 associations and 1,171 trajectories. The explorer ran in hybrid mode on the pinned MiniLM and showed COPD candidate passages from pages outside the claim-backed set, labelled and kept out of the arrow panel.

Provisional development baseline (structure-240, hybrid, development split only):

| Measure | Result |
|---|---:|
| Corpus quote integrity | 23/24 |
| (a) Retrieved, strict | 7/16 |
| (a) Retrieved, collective | 7/16 |
| (b) Supplied by claim selection | 3/16 |
| (c) Combined | 11/16 |

The non-intact quote (DEV09) is longer than one 240-word window. These results are the baseline for step 3 and are not comparable with the historical 17/23, which used other questions and scoring.

## Not done in this step

No retrieval tuning or configuration selection, no reserved-split use, no Neo4j schema or data changes, no new claims, no LLM. The page-text pipeline was not rerun, so Neo4j still holds the 14-paper corpus.

## Known issues found, not fixed

- The explorer's question template contributes the word *contributed*, which matches an "Author's contributions" section. Query policy is to be compared later on development questions only.
- Backmatter detection matches "Author contributions" but not the curly-apostrophe form "Author’s contributions", so some backmatter remains searchable. This needs an extraction correction and an index rebuild in a later step.
- `src/retrieval/search_papers.py` still reads the superseded index; it is a legacy diagnostic CLI and is not used by the explorer.

## Commands (Windows, project `.venv`)

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
.\.venv\Scripts\python.exe src/evaluation/validate_suite.py --version v1
.\.venv\Scripts\python.exe src/evaluation/validate_suite.py --version v1.1
.\.venv\Scripts\python.exe src/extraction/corpus_inventory.py            # report; --write updates register + inventory
.\.venv\Scripts\python.exe src/retrieval/build_paper_index.py --size 240 --profile local --output data/extracted/paper_index_structure240.sqlite
.\.venv\Scripts\python.exe src/retrieval/claim_mapping.py --index data/extracted/paper_index_structure240.sqlite
.\.venv\Scripts\python.exe app/explorer.py                               # --profile public / --mode bm25_diagnostic
.\.venv\Scripts\python.exe src/evaluation/run_development.py             # needs Neo4j running
```

The project `.venv` uses Python 3.14.5 with the pinned base and experiment requirements (`torch 2.12.1+cpu`, `sentence-transformers 5.5.0`); `pip check` reports no broken requirements. Recreate it with `py -3.14 -m venv .venv` and `.\.venv\Scripts\python.exe -m pip install -r requirements-experiments.txt`.
