# Paper evidence and cited retrieval

The local prototype combines the existing disease graph with paper passages and explicitly scoped explanations. It returns bounded temporal paths, checked paraphrases, exact paper/page citations, limitations and evidence gaps. Answers are assembled locally; no language-model API or embedding model is called.

## What is available

| Material | Count |
|---|---:|
| Full-text papers processed | 14 |
| Physical PDF pages indexed | 165 |
| Assistant-checked evidence statements | 27 |
| Papers supplying checked statements | 8 |
| Paper topics/concepts | 56 |
| Existing pair relationships with direct annotations | 2 |

The checked statements include ten proposed mechanisms, three contributing-factor statements, three association-context statements, two discussions of conflicting evidence, eight study limitations and one randomized-intervention result.

Coverage includes metabolic/obesity pathways, lung disease and smoking/environmental exposures, hormonal and biomarker associations, liver disease and infection hypotheses, cardiovascular intervention evidence, and kidney-disease temporal context. These are selected starting examples. Most of the 4,014 pair relationships still lack a direct checked explanatory passage.

Sources marked `pending_access` or `link_only` in the register are not processed. This includes two pending full texts and the locally retained personal-use-only paper represented by a link in the public repository. The original PDFs are not modified. Acquisition metadata, licenses, titles and DOI identifiers remain in `ressources/sources.json`; processing status and selected-claim counts are updated there by the new scripts.

## How to run

From the project folder, install the pinned dependencies and start the existing local Neo4j instance:

```powershell
python -m pip install -r requirements.txt
python src/graph/local_neo4j.py start
```

The Jensen graph must already be imported. Then run these in order:

```powershell
python src/extraction/extract_papers.py --profile public
python src/extraction/prepare_evidence.py
python src/graph/import_evidence.py
```

Ask a question using a known diagnosis name or an explicit code:

```powershell
python src/retrieval/answer.py "What could contribute to COPD?" --profile local
python src/retrieval/answer.py "What mechanisms are discussed for breast cancer?" --code C50 --direction backward --profile local
python src/retrieval/answer.py "What could contribute to obesity?" --code E66 --direction backward --profile local
python src/retrieval/answer.py "What might explain chronic kidney disease?" --code N18 --direction backward --profile local
```

Since step 1, `extract_papers.py` requires an explicit eligibility profile; `--profile public` reproduces the 14-paper Neo4j page corpus, while `--profile local` would add S016 and S018 and change the Neo4j import. Answers search the structured index through the shared paper retriever (`--mode hybrid` by default, `--mode bm25_diagnostic` for lexical only); retrieved passages are reported as unreviewed candidates. See [step 1](step1_shared_retriever.md).

Use `--depth 1`, `2` or `3` and `--limit 1` through `10` to bound graph results. `--json` returns the complete evidence packet, including exact supporting quotations and unreviewed candidate passages. An ambiguous diagnosis produces a request to select `--code`; the prototype does not guess a clinical diagnosis.

The question parser recognizes a small set of aliases and stored diagnosis names. This is not general-purpose language understanding or patient-specific prediction. A model provider remains to be selected/configured if free-form LLM synthesis is added.

## Evidence structure

```mermaid
flowchart LR
    D[Diagnosis] <-->|Temporal associations| D2[Diagnosis]
    C[EvidenceClaim] -->|CONTEXT_FOR_DIAGNOSIS| D
    C -->|SUPPORTED_BY| P[Passage: physical PDF page]
    P -->|FROM_SOURCE| S[Study]
    C -->|MENTIONS_CONCEPT| T[EvidenceConcept: paper topic]
```

The context link connects a statement to a diagnosis without asserting causation. Existing temporal disease connections are unchanged. Topic links do not create new causal factor-to-disease edges.

Every statement retains its paper ID, DOI, source PDF/hash, physical PDF page, exact quotation, normalized-text start/end offsets, claim type, scope note and review state. The supporting page's text/hash remains available for verification. A source-to-text review is not clinical approval.

The curated input is `ressources/evidence/claims.json`. It identifies the start/end of each quotation and separates:

- `diagnosis_codes`: all relevant diagnosis context.
- `explanation_target_codes`: conditions the passage may help explain in a backward query.
- `explanation_source_codes`: conditions/exposures for which the passage discusses later outcomes in the source record. This field does not qualify a passage for the final-disease answer.
- `target_pairs`: a specific directed pair qualified by the passage, if it actually exists in the Jensen pair table.
- `study_scope`: study-wide limitations.
- `source_basis`: an observational result, author hypothesis, discussion of earlier studies, preclinical hypothesis, or randomized-trial meta-analysis.

The compiler rejects missing or ambiguous quotation anchors, unknown codes, nonexistent pairs and missing companion evidence. Broad diagnostic categories are not silently equated to narrower subtypes; the applicable restriction is recorded in `scope_note`.

Two pairs currently have direct annotations: the shared-smoking discussion for `I70 -> J44`, and conflicting literature qualifying `K30 -> K80`. The latter is a limitation on interpretation, not a proven biological mechanism. No explanatory annotation is inferred for an edge merely because both diagnoses occur in a paragraph.

## Retrieval and answer behaviour

1. Resolve a known diagnosis or require an explicit choice.
2. Retrieve incoming paths ending at the selected diagnosis.
3. Retrieve statements whose declared direction/scope matches the diagnosis or an exact path relationship ID.
4. Include required conflicting statements and the selected source studies' limitations.
5. Search all paper pages through Neo4j's Lucene full-text index, retaining unreviewed hits as research leads.
6. Produce a cited answer using checked paraphrases only, with an explicit list of unannotated connections.

Paths prioritize available checked annotations, then shorter paths and patient counts. This is an evidence-exploration order, not a ranking of individual risk. Lucene scores represent lexical relevance, not scientific certainty. No score or relative risk is converted into an individual probability, and risks are not multiplied across paths.

Multi-step paths assembled from pair records are labelled as composed paths. Separately observed complete trajectories are retrieved from the existing trajectory records and remain distinct from those composed paths.

For example, the current kidney-disease answer can report temporal context and study limitations, but explicitly says that no targeted biological mechanism has been checked for that diagnosis in the selected direction. An absent checked explanation is a coverage gap, not a scientific conclusion that no explanation exists.

## Local artifacts and verification

Generated text and reports remain under the existing Git ignore rules:

- `data/extracted/paper_passages.jsonl` and `paper_extraction_manifest.json`.
- `data/reviewed/paper_claims.jsonl` and `paper_claims_manifest.json`.
- `data/reviewed/paper_evidence_import_report.json` and `paper_evidence_evaluation.json`.

All 27 supporting quotations were checked against their page text. The twelve distinct supporting pages were also rendered and inspected, including column order and printed-versus-PDF page numbering. Neo4j read-back verifies every imported page/claim property and supporting citation. Re-importing the same evidence creates no duplicate nodes or links. Removing existing record IDs requires an explicit migration; edits retire only stale managed evidence links.

Seven live scenarios were checked: COPD, breast cancer, kidney disease, obesity forward, type 2 diabetes, gallstones, and hypertension forward. They exercise direction, citation resolution, conflicts, source specificity and evidence gaps. The original Jensen graph is also reverified after evidence import.

Run the implemented tests after preparing the generated inputs:

```powershell
python -m unittest discover -s tests -v
```

The full-text implementation follows [Neo4j 5's full-text index documentation](https://neo4j.com/docs/cypher-manual/5/indexes/semantic-indexes/full-text-indexes/). The current deliverable is the GraphRAG retrieval foundation and a local extractive answerer. A web application and LLM-generated explanations are not yet implemented.

The explorer and answer CLI now return incoming paths only. The depth controls the maximum number of earlier steps. Four-diagnosis trajectory records are included at depth three only when the selected disease is last. The response distinguishes observed complete trajectories from paths composed of pairs. Lexical search leads in the JSON packet are limited to source pages supporting the selected claims or limitations.
