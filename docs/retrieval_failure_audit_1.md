# Step 1 — Shared retrieval failure audit

Investigated on 19 November and finalized on 20 November 2026. This implements the investigation in [Elias's plan](what_to_do_1.md). The original [chunking comparison](chunking_methods_comparison.md) remains the historical result, before the correction described here.

## Scope and evidence

Four questions failed the strict, budgeted **hybrid retrieval** check in all 11 configurations. This is not a claim that every individual retriever failed, or that every returned passage was irrelevant. The audit reproduced the saved returned chunk IDs and pass/fail outcomes for all 132 combinations of these four questions, 11 configurations and three retrievers.

For each question, the expected quotation or table anchors exist in at least one returnable unit in every configuration. The shared failures therefore cannot be attributed simply to evidence disappearing during chunking. The audit checked extraction, chunk coverage, lexical/vector ranking, RRF candidate selection, context budget and the meaning of the scoring rule.

Five targeted PDF pages were rendered with Poppler and visually inspected: S006 pages 1 and 7, S013 page 9, S001 page 5 and S016 page 4. This was not a full visual audit of the 200-page corpus. Source PDF hashes remain unchanged. Original extraction caches and benchmark snapshots were retained.

## Findings

| Question | Primary finding | Original structure-240 BM25 / dense / hybrid rank | Status |
|---|---|---|---|
| Why does an earlier registry diagnosis not establish a cause? | Intact evidence, but weak query-to-passage matching and exclusion from the hybrid candidate pool | absent / 125 / absent | Diagnosed; retrieval improvement remains open |
| Which shared conditions could explain cardiovascular disease in fatty liver patients? | Evidence ranks below the top-five cutoff; whole-page retrieval additionally loses it to the budget | 16 / 15 / 10 | Diagnosed; retrieval/budget trade-off remains open |
| Which study used 6.2 million Danish patients? | Fixed-table target missed while an alternative primary-paper answer is retrieved | 396 / 22 / 37 for the required table | Evaluation interpretation clarified; original strict metric retained |
| What were the trial's placebo and canakinumab group sizes? | A spanning table heading is split across cells, plus a remaining ranking limitation | 32 / 16 / 22 | Header repaired; ranks improved to 25 / 15 / 19, still outside top five |

Ranks count indexed candidates before parent deduplication and budget filtering. Hybrid fusion considers the top 50 candidates from each of BM25 and dense search. “Absent” means the relevant unit was not in that ranker's candidate list, not that the corpus lacks the evidence.

### 1. Causality limitation — C001, S006 physical page 7

The [Jensen paper](../ressources/01_Jensen_2014_Temporal_Disease_Trajectories.pdf) and its extracted Discussion text retain the checked limitation. The structure-240 chunk is 298 embedding tokens; semantic p90 retains the complete expected quote in a 108-token chunk. Neither missing content nor an oversized chunk explains this miss.

The lexical query becomes:

```text
"appearing" OR "earlier" OR "registry" OR "insufficient" OR "infer"
```

The query builder removes `cause` and `diagnosis` as stop words. None of the remaining query terms occurs in the structure-240 gold passage, so BM25 cannot retrieve that chunk. Dense search places it at rank 125. Consequently it is also absent from the fused top-50-per-ranker pool.

A diagnostic ablation retained the word `cause` without changing the question or adding answer-derived synonyms. This made the passage lexically retrievable at rank **76**, still far from the top five. Removing one stop word is therefore insufficient. The production query policy was not changed based on this single development case.

There is also a fusion effect: the whole-page candidate ranks **6th in dense search**, but **24th in hybrid search**. It only receives a dense contribution because BM25 does not retrieve it. Smaller chunks do not automatically improve this query.

**Existing application protection:** `answer.select_claims` already includes the Jensen study limitation C001 independently of full-text ranking. A new regression test confirms that behavior for four diagnosis codes. The standalone retrieval benchmark miss does not mean that the existing graph answer omits this limitation. This was a code-level verification, not a new live Neo4j demonstration.

### 2. Shared conditions — C021, S013 physical page 9

The expected passage in the [MAFLD paper](../ressources/08_Jia_2023_MAFLD_Multisystem_Trajectories.pdf) survives extraction, including its qualified wording. The structure-240 gold chunk has 368 embedding tokens and ranks **10th** in hybrid search. Several returned passages are from the correct paper but do not contain the designated explanation. This is a passage-selection failure, not simply a wrong-document failure.

Whole-page retrieval supplies a useful control. The relevant page has 1,160 tokens and ranks **5th** in hybrid retrieval without the context budget. It passes the uncapped check but fails under the shared 4,096-token budget because preceding selected pages leave insufficient room. The page fits the budget on its own; the failure is caused by context packing across results.

The evidence is already in the corpus. Adding more PDFs or changing an arbitrary chunk size is not an established fix. Candidate ranking and budget-aware evidence selection need controlled evaluation.

### 3. Jensen study identification — fixed-table target versus answer support

The benchmark's layout target is S001:p5.b4 in [Table 1 of the review](../ressources/annurev-biodatasci-110123-041001.pdf), with anchors `Jensen`, `6,200,000` and `2014`. The reconstructed table keeps these values and its linked continuation pages. The structure-240 table is 2,427 tokens, below the full 4,096-token budget, but ranks 37th in hybrid retrieval.

However, the same structure-240 result returns **the original Jensen article's first-page title and authors at rank 3**. The PDF title explicitly identifies the 6.2-million-patient study. This supplies an alternative answer to the question as worded while failing the deliberately fixed table-location test. It is an evaluation-target mismatch when interpreting the score as answer correctness; it is not an error in the fixed-target matcher itself.

The lexical query also drops the numerical components of `6.2` and does not normalize `6.2 million` to `6,200,000`. That contributes to query/representation mismatch for this particular table; no universal ranking improvement is inferred from it.

**Resolution:** keep historical target-location scores intact and describe them accurately. During the next evaluation-set stage, distinguish “retrieve this table” from “answer this question using any reviewed supporting passage.” The historical score is not retroactively increased after inspecting results.

### 4. Trial group sizes — S016 physical page 4

Visual inspection of the [trial table](../ressources/11_Ridker_2017_Canakinumab_Atherosclerotic_Disease.pdf) confirmed that **Canakinumab** is one spanning heading over the dose columns. The parser represented it as separate `Canakin` and `umab` cells, leaving the dose headings without their shared label. This is a confirmed extraction defect. The sample-size values survived, which explains why anchor-presence tests did not detect the damaged heading.

A source-hash-pinned correction now flattens the shared label into the corresponding dose headers. It preserves the original placebo/dose counts, all data rows and footnotes. The raw PDF and raw parser output remain unchanged. The correction is stored in `ressources/evidence/structure_corrections.json` and is applied by the structured builder on its next build.

The controlled experiment changed exactly **one structure-240 chunk**, belonging to S016. All original-control outcomes across 23 questions and all three retrievers reproduced the saved benchmark.

| Trial-table metric | Original | Repaired heading |
|---|---:|---:|
| BM25 rank | 32 | 25 |
| Dense rank | 16 | 15 |
| Hybrid rank | 22 | 19 |
| Full benchmark BM25 success | 15/23 | 15/23 |
| Full benchmark dense success | 14/23 | 14/23 |
| Full benchmark hybrid success | 17/23 | 17/23 |

The repair improves heading fidelity and ranking but **does not solve the top-five retrieval failure**. No stronger model, extra context generation or source-aware query filter was added in this experiment.

## Verification and artifacts

- **36 tests passed**, including new checks for trial dose-header mapping/data preservation and independent selection of the Jensen causality limitation.
- All four shared misses have a documented failure stage, with exact ranks and source locations.
- The controlled correction alters only the trial table chunk; original benchmark result/config/candidate checksums are unchanged.
- The live paper index and Neo4j were not rebuilt or modified during the audit. The extraction correction is ready for the next structured-index build.
- The detailed visual corpus audit and independent question set remain separate work.

The reproducible audit command, from the project root, is:

```powershell
python src/retrieval/audit_retrieval_failures.py --check-repair
python -m unittest discover -s tests -v
```

It uses the saved experiment in `.local/chunking_comparison/` and its model cache. Install `requirements-experiments.txt` if the benchmark dependencies are absent. It writes into `.local/chunking_comparison/failure_audit/`:

- `diagnostics.json` and `ranks.md`: full ranks, returned passages and reproduced outcomes for the four shared misses.
- `cause_term_ablation.json`: the original versus retained-cause lexical query.
- `original_structure_corrections.json`: the pre-repair correction-file snapshot.
- `repair_manifest.json`: original/current source fingerprints and the single changed chunk.
- `results.json`, `evaluation_manifest.json` and `repair_ranks.json`: controlled before/after results and ranks.
- `pages/`: the five inspected PDF-page renders.

The original benchmark's correction fingerprint now differs from the current correction file. Its guard should reject an ordinary rerun against changed inputs. Use a fresh experiment directory for the next full comparison; this audit deliberately reads the frozen original candidate snapshot for its historical control.

## Handoff to the next stage

Step 1 is complete as a failure investigation, with one confirmed extraction repair. The remaining ranking failures are explicit, not resolved. The next planned task is to define the independent development/test questions and evidence criteria before selecting further retrieval changes. In particular, that evaluation should distinguish fixed-location retrieval, answer-supporting alternatives, evidence spanning multiple returned chunks, required limitations and context-budget losses.
