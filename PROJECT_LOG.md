# Project log

**Project:** Disease Pathway GraphRAG

**Last updated:** 10 November 2026

This log records completed work and confirmed project decisions. Entries are added as work is completed.

## 1 Project scope established

- Established scientific papers and their supporting materials as the starting sources for the knowledge base.
- Defined broad coverage of diseases, symptoms, biomarkers and contributing factors. Biological, genetic, environmental, behavioral, psychological and medical factors were included in the agreed scope when supported by evidence.
- Confirmed that stress and depression were illustrative examples rather than a required focus.
- Defined three exploration modes:
  - **Backward:** start from a disease and explore possible contributing factors and earlier conditions.
  - **Forward:** start from a disease or factor and explore reported subsequent conditions or outcomes.
  - **Both:** explore incoming and outgoing relationships around the selected concept.
- Agreed that a branching answer should explain each supported connection and provide its scientific source.
- Distinguished associations, temporal sequences, risk factors and supported causal findings. Graph connectivity alone was not accepted as evidence of causation in an individual patient.

## 2 Original papers reviewed

Reviewed the five PDFs initially supplied for the project:

| Source ID | Paper |
|---|---|
| S001 | Disease Trajectories from Healthcare Data: Methodologies, Key Results, and Future Perspectives |
| S002 | Trajectories network analysis of chronic diseases among middle-aged and older adults: evidence from CHARLS |
| S003 | Analysing disease trajectories in a cohort of 71,849 Patients: A visual analytics and statistical approach |
| S004 | Temporal trajectories of important diseases in the life course and premature mortality in the UK Biobank |
| S005 | Visualising disease trajectories from population-wide data |

Identified their contributions to trajectory methods, cohort analysis, diagnosis normalization, temporal relationships, visualization and interpretation of findings. Distinguished the disease counts reported for study datasets from the number of evidence records actually available for extraction.

## 3 Requirements specification and architecture documented

- Created an English Project Requirements Specification and revised it as the scope became clearer:
  - **Version 0.1, dated 2 November 2026:** initial project specification.
  - **Version 0.2, dated 4 November 2026:** scientific papers, knowledge base and disease trajectory architecture.
  - **Version 0.3, dated 8 November 2026:** broad disease coverage, backward and forward exploration, current corpus, evidence requirements, evaluation and development milestones.
- Saved the current specification at `docs/Project_Specification_v0_3_EN.docx`.
- Added a horizontal architecture diagram to Version 0.3.
- Documented Neo4j as the intended graph store and GraphRAG as the proposed approach for retrieving graph context and source passages for cited explanations.
- Recorded the proposed Python-based processing and lightweight interface approach, with implementation choices still subject to supervisor review.
- Documented the current scope in `docs/project_scope.md`.

## 4 PubMed exploration completed

- Used references from the original papers and targeted searches to select 12 additional PubMed-indexed papers.
- Checked identifiers and bibliographic metadata against NCBI PubMed records.
- Recorded each paper's connection to the original corpus, intended contribution and screening status.
- Created a reading shortlist, reference-manager citations and metadata records.
- Selected papers covering broad trajectory networks, age-dependent branching, cardiometabolic patterns, cancer, biomarkers, COPD, fatty liver disease, stroke and dementia, obesity, and cardiovascular intervention evidence.

The reading shortlist is saved at `docs/PubMed_Expansion_Shortlist.md`; the reference-manager file is `docs/PubMed_Expansion_References.ris`.

## 5 Additional PDFs downloaded and checked

- Downloaded 10 of the 12 shortlisted papers from publishers and publicly accessible repositories.
- Checked that the downloaded files were readable PDFs and matched the expected article title or DOI.
- Recorded download sources, page counts and file checksums.
- Organized the local corpus as 15 available PDFs: the five original papers and ten additional downloads.
- Recorded two shortlisted papers as pending full-text access:
  - [Hu et al., Precancer disease routes, PMID 30591553](https://pubmed.ncbi.nlm.nih.gov/30591553/).
  - [Yang et al., Dementia after stroke and transient ischemic attack, PMID 24603162](https://pubmed.ncbi.nlm.nih.gov/24603162/).

## 6 Jensen supplementary tables obtained

Followed the original papers' references to [Jensen et al., 2014, PMID 24959948](https://pubmed.ncbi.nlm.nih.gov/24959948/), then downloaded its supplementary files through Europe PMC. These tables were obtained during the literature expansion; they were not separate attachments in the five original PDFs.

| Material | Records | Content |
|---|---|---|
| Supplementary Data 1 | 4,014 | Directional diagnosis pairs with codes, names, patient counts, relative risks and significance statistics |
| Supplementary Data 2 | 1,171 | Four-diagnosis trajectories with patient counts and timing information |

- Inspected the workbook structure and verified the record counts after the source header section. The first data record is at Excel row 6 in each workbook.
- Preserved the original publisher filenames, `ncomms5022-s2.zip` and `ncomms5022-s3.zip`.
- Confirmed that these ZIP containers use the Excel workbook format.
- Created byte-identical `.xlsx` copies, preserving both originals:
  - `ressources/supplements/ncomms5022-s2.xlsx`
  - `ressources/supplements/ncomms5022-s3.xlsx`
- Selected these structured tables as the starting material for the first graph-building milestone.

## 7 Local project folder prepared

Created the Desktop project folder named **PFA Disease Knowledge Graph** and organized its materials. The existing, separately populated Desktop folder named **PFA** was left unchanged.

- Created folders for source materials, extracted data, reviewed evidence, extraction code, graph code, retrieval code, the interface, tests and documentation.
- Copied research materials without changing their original contents and verified file checksums.
- Created a source register with stable IDs and availability states for 17 papers.
- Added project documentation and a starter README.
- Organized papers under `ressources/` and supplementary tables under `ressources/supplements/`.
- Preserved earlier local copies under `data/papers/` and `data/supplements/`.

## 8 Git repository initialized and first version published

Repository: [YoussefElGharbaouiDevs/disease-pathway-graphrag](https://github.com/YoussefElGharbaouiDevs/disease-pathway-graphrag).

- Initialized Git in the local project folder and connected the `origin` remote.
- Added `.gitignore` and `.gitattributes` files.
- Added a repository README, source register, attribution document, research references, current requirements specification and starter folders.
- Committed and pushed the initial version to `main`.
- Initial commit: [`7af3362`](https://github.com/YoussefElGharbaouiDevs/disease-pathway-graphrag/commit/7af3362), **Set up project structure and scientific ressources**, dated 9 November 2026.
- Verified the remote contents: 33 files, including 14 PDFs and two original supplementary workbooks.
- Included publication attribution and license notices. The personal-use-only NEJM canakinumab PDF was retained locally and represented by a source link in the public repository.
- Kept local duplicate materials, generated-data locations and the restricted PDF outside version control.

The `.xlsx` convenience copies and this project log were created locally after the initial push and have not been committed or pushed as of this entry.

## 9 Jensen workbooks exported without changing the sources

Completed on **9 November 2026**:

- Added `src/extraction/extract_jensen.py`, a reusable Python 3.10+ script using only the standard library.
- Read the two `.xlsx` copies without modifying them or the original publisher `.zip` workbooks. Verified byte identity between each original and its `.xlsx` copy, and verified all four source SHA-256 checksums before and after extraction.
- Generated local files under `data/extracted/`:
  - `jensen_diagnosis_pairs.csv`: all **4,014** pair records.
  - `jensen_trajectories.csv`: all **1,171** trajectory records.
  - `jensen_extraction_manifest.json`: extraction timestamp, source/output checksums, original headers, column mappings and record counts.
- Flattened the stacked headers into descriptive CSV field names and cleaned whitespace. Preserved diagnosis codes, labels, source numeric precision, zero values, scientific notation and less-than p-value bounds. No records were filtered, deduplicated or merged.
- Attached the source ID `S006`, DOI, workbook path, sheet name and original Excel row number to every exported record.
- Preserved the ambiguous trajectory column P label (`1->...->3`, positioned after diagnosis 4) in the manifest and exported its values as `count_final_reported`, without silently correcting the source.
- Added `docs/jensen_extraction.md` with rerun instructions, field explanations, integrity checks and extraction limits. Updated the repository README to reflect the implemented extraction step.
- Checked required values, expected headers, numeric validity and exact row counts. Verified CSV read-back against the prepared records.
- Independently reconciled all **60,047 source data cells** against the exported fields using a separate read-only Excel parser (`openpyxl`). Verified provenance fields for every record.
- Ran the script again and confirmed that both CSVs were byte-identical between runs. Verified that invalid values and a changed source copy were rejected; the changed-copy check used temporary files rather than modifying the project sources.

The generated files remain local under the existing Git ignore rules. This extraction work, the `.xlsx` convenience copies and the project log have not been committed or pushed as of this entry.

## 10 Diagnosis and relationship tables prepared

Completed on **9 November 2026**:

- Added `src/extraction/prepare_jensen_graph_tables.py`, a standard-library Python script that reads the verified pair CSV and checks it against the first extraction manifest and source workbook checksums.
- Generated `data/extracted/diagnoses.csv` with **681 distinct diagnosis-code records**, including the study-reported name, ICD-10 coding system, three-character category level, source-qualified ID, source references and every original row mentioning the code. These are diagnosis categories, not necessarily 681 separate diseases.
- Used source-qualified IDs such as `S006:ICD10:E11` to avoid implicitly merging different studies or coding editions. Marked the exact coding version as `not_specified_in_table`; no current terminology mapping was claimed.
- Generated `data/extracted/relationships.csv` with all **4,014** directed pair-evidence records. Labelled each relationship `TEMPORALLY_ASSOCIATED_WITH` and retained patient counts, relative risk, significance statistics and complete workbook/row provenance without recalculation or aggregation.
- Assigned stable relationship IDs from the study, table and original row, such as `S006:SD1:22`.
- Generated `data/extracted/jensen_graph_tables_manifest.json` with input/output checksums, field lists, counts, validation results and interpretation limits.
- Confirmed there were no conflicting names for a code, no repeated directed pairs and no missing diagnosis endpoints in the actual pair table.
- Independently reconciled every relationship's statistics and source references against the input CSV, all diagnosis names against their original pair endpoints, and every diagnosis's source-row list against all its occurrences.
- Verified that both original workbook pairs, the extracted pair CSV, the trajectory CSV and the first extraction manifest remained unchanged.
- Added five focused tests covering reverse and repeated pair evidence, conflicting names, repeated source rows, unexpected code formats, source preservation, repeatable outputs and rejection of a modified input CSV. All five passed. Output writes and modified-input checks in the tests used temporary project copies.
- Updated `docs/jensen_extraction.md` with the new schemas, example, rerun instructions and test command, and updated the README to describe the completed step.

All diagnosis and relationship records remain `not_reviewed_for_graph`. The trajectory table was not converted into extra pair evidence. The new generated tables remain local under the existing Git ignore rules; no commit or push was performed for this step.

## 11 Complete trajectories preserved separately

Completed on **9 November 2026**:

- Added `src/extraction/prepare_jensen_trajectories.py`, a standard-library Python script that prepares complete sequences from the verified second-workbook export and references the existing diagnosis table.
- Generated `data/extracted/trajectories.csv` with all **1,171 four-diagnosis sequences**, preserving every original field: sequence identifier, cluster, starting age, ordered diagnosis codes/names, reported counts/timing, study ID, DOI, workbook, sheet and Excel row.
- Added stable source-row record IDs such as `S006:SD2:6`, four ordered diagnosis references, the evidence type `OBSERVED_DIAGNOSIS_TRAJECTORY` and review status `not_reviewed_for_graph`. Kept the original trajectory identifiers unchanged.
- Confirmed that all **140 diagnosis codes** appearing in the trajectories resolve to the existing diagnosis table, with matching names at all **4,684 diagnosis positions**.
- Preserved the literal cluster label `None`, source numeric precision and the neutral `count_final_reported` field for the ambiguous final source count column. Did not calculate new intervals, aggregate counts or infer probabilities.
- Generated `data/extracted/jensen_trajectories_manifest.json` with input/output checksums, field names, validation results, cluster counts and evidence limits.
- Independently compared all **25,762 original CSV field values** against the prepared trajectory records and verified every ordered diagnosis reference and source-row identity.
- Verified that the source workbooks, earlier extracted CSVs, diagnosis and relationship tables, and earlier manifests were unchanged. Kept the initial `jensen_trajectories.csv` export alongside the prepared `trajectories.csv` table.
- Added five trajectory tests covering complete-path and value retention, repeated sequences in distinct rows, source-row uniqueness, ordered identifiers, missing diagnosis references, conflicting labels, repeatable outputs and rejection of a modified trajectory CSV. All **10 implemented tests** passed, including the five existing pair-table tests. Tests used temporary copies for generated outputs and modified-input checks.
- Updated the extraction documentation and README to describe the completed trajectory step and its rerun command.

Trajectories remain separate from pairwise relationship evidence. Both tables retain study ID `S006`; no independent confirmation or additional pair evidence was counted from the trajectories. No database import, commit or push was performed. Generated files remain local under the existing Git ignore rules.

## 12 Extraction checked and first Neo4j graph imported

Completed on **9 November 2026**:

- Added `src/graph/review_jensen.py` and pinned its independent reader, `openpyxl==3.1.5`, in `requirements.txt`. Recompared all **60,047 original workbook data cells** with the exports and reconciled every prepared diagnosis, directed association and full trajectory.
- Prepared and inspected **20 side-by-side source/export examples**: ten diagnosis pairs spread across the first workbook and ten full trajectories spanning all six source cluster labels. Checked names, codes, direction/order, counts, relative risks, significance values and timing. All matched. Display differences in floating-point precision were distinguished from value changes.
- Recorded the comparison sheet, validation results and a clearly attributed **Codex assistant extraction spot-check**, including matching input hashes, under `data/reviewed/`. This was not human supervisor approval or clinical validation. Preserved the unresolved source column-P label under `count_final_reported`.
- Located the existing Java 21 runtime and downloaded **Neo4j Community 5.26.33** from its official distribution. Verified the archive against the publisher's SHA-256 checksum and extracted it under the project's ignored `.local/` folder.
- Configured project-local database storage, local-only HTTP/Bolt connectors, bounded memory and a generated password in the ignored `.env` file. No system-wide Neo4j installation or Windows service was created.
- Added a local setup/start/status helper, isolated local HTTP client, reviewed-data import gate, full import/read-back verification, bounded exploration CLI and five Browser example queries under `src/graph/`.
- Imported **681 Diagnosis nodes**, **4,014 TEMPORALLY_ASSOCIATED_WITH relationships**, **1,171 Trajectory nodes** and **one Study node**. Added **4,684 ordered trajectory-position connections** and **1,852 study-reference connections**. The complete local graph contains **1,853 nodes and 10,550 relationships**; structural links are not additional disease associations.
- Retained original CSV records exactly in `source_record_json`, original statistics/provenance, typed numeric values for queries, ordered trajectory positions and explicit extraction/clinical review states. Did not add trajectory counts to pair counts or claim independent evidence from the same study.
- Read back and verified every imported record property, all association directions, all four positions in every trajectory and study references. Saved the local import report.
- Repeated the import using stable IDs, uniqueness constraints and `MERGE`. Verified **zero additional nodes and zero additional relationships** were created.
- Tested backward and forward exploration around `N18`, recovered the known `E11 -> N18` pair with its original statistics, and retrieved `E11 -> A46 -> L97 -> E86` in its original four-position order. Saved the search examples locally. Confirmed all five Browser queries executed successfully.
- Added three import tests for exact numeric evidence retention, rejection of changed reviewed inputs and detection of Cypher errors inside HTTP-success responses. All **13 implemented tests** passed. Also verified the running database version and that Neo4j Browser returned HTTP 200.
- Added `docs/neo4j_setup.md`, `.env.example` and access/rerun/search instructions; updated the README and extraction documentation. Verified that credentials, runtime files and generated review reports are Git-ignored.

Neo4j Browser was available at `http://127.0.0.1:7474/browser/` at completion. Login credentials remain in the local `.env` and were not published. This step changed no source workbooks or extracted CSVs. No commit or push was performed.

## 13 Readable relationship captions added

Completed on **9 November 2026**:

- Adopted the user-facing caption **Associated with a later diagnosis of** for observed temporal associations.
- Added the caption as `display_label` on all **4,014** existing association relationships and in the importer so that it persists on future imports. Preserved the technical relationship type `TEMPORALLY_ASSOCIATED_WITH`, stable IDs, directions and source statistics.
- Read back and verified the full graph after the update; record properties, counts, trajectory positions and study references still matched the source tables.
- Set the open Neo4j Browser's relationship caption to `display_label` and visually verified the readable arrow text in the backward-search example.
- Added the reusable Browser style rule at `src/graph/browser_style.grass` and documented the display property and Browser configuration in `docs/neo4j_setup.md`.
- Reran the three focused import checks after the caption change; all passed.

The change affects wording and display metadata. Source CSVs, source workbooks and the evidence interpretation remain unchanged. No application was created and no commit or push was performed.

## 14 Guided Neo4j Browser walkthrough completed

Completed on **9 November 2026**:

- Opened the local Neo4j Browser and confirmed the user's successful connection to the project database.
- Displayed the single `E11 -> N18` relationship as a two-diagnosis example and explained diagnosis circles and the direction of the observed association.
- Demonstrated a forward search from `E11`, limited to five outgoing connections, and a backward search around `N18`, limited to five incoming connections. Connected the backward view to the project's `FINAL` search concept.
- Demonstrated selecting a diagnosis and reading its code, full name and source information in the details panel.
- Used fullscreen, graph fitting and the details-panel toggle to keep the examples readable. Left the guided graph tab open for the user.
- Clarified the difference between Neo4j's database workbench and the planned project interface, and between an observed temporal association and an established individual cause.
- Saved screenshots of the guided backward view and the updated readable relationship captions in the chat workspace's `outputs/neo4j_walkthrough/` folder.

The walkthrough used read-only graph queries. It did not add or remove evidence records.

## 15 Implementation published to GitHub

Completed on **9 November 2026**:

- Reviewed the 22 pending project files before publication and checked that no local credential values, database/runtime files, generated data or Excel lock files were included.
- Verified that both `.xlsx` convenience copies still matched their original published workbooks.
- Reran all **13 tests** successfully and passed the staged whitespace check.
- Committed the extraction scripts, Neo4j setup/import/search code, readable graph style, tests, documentation, project log and Excel convenience copies in [`b8a2a57`](https://github.com/YoussefElGharbaouiDevs/disease-pathway-graphrag/commit/b8a2a57), **Build Jensen extraction and local Neo4j research graph**.
- Successfully pushed that implementation commit to `origin/main` in [disease-pathway-graphrag](https://github.com/YoussefElGharbaouiDevs/disease-pathway-graphrag).

Credentials, the running database, downloaded runtime, generated CSVs and local review reports remain excluded through Git ignore rules. The source materials and scripts needed to regenerate the tables are in the repository.

## 16 Paper evidence and local cited retrieval implemented

Completed on **9 November 2026**:

- Added `src/extraction/extract_papers.py` and pinned `pypdfium2==5.14.0`. Extracted **165 physical PDF pages from 14 available papers**, with source IDs, DOI/title metadata, physical page numbers and original PDF/text checksums. Verified that the original PDFs remained unchanged. Skipped the two pending-access sources and the source registered as link-only.
- Updated source-register processing status and page counts for the processed papers. Retained acquisition information, licenses and existing source identifiers.
- Created `ressources/evidence/claims.json` with **27 assistant-checked seed statements from eight papers**: ten proposed mechanisms, three contributing-factor statements, three association-context statements, two discussions of conflicting findings, eight study limitations and one randomized-intervention result.
- Covered selected metabolic/obesity, lung/environmental exposure, hormonal/biomarker, liver/infection and cardiovascular topics, plus kidney-disease temporal context. Did not treat the user's earlier stress/depression examples as a required focus.
- Read the relevant source pages, rendered and inspected all **12 distinct supporting pages**, and checked the paraphrases and quotation boundaries. Distinguished physical PDF pages from printed article page numbers and retained qualifiers from the authors' discussions.
- Added `src/extraction/prepare_evidence.py` to resolve every statement to an exact quotation and normalized-text character range, check source PDF hashes, validate diagnosis references and reject nonexistent directed pair targets. Stored scope, source basis, reviewer and pending clinical-review status with each claim.
- Declared diagnosis context, backward explanation targets and forward explanation sources separately. Preserved required conflicting companion evidence rather than selecting only a proposed mechanism.
- Added `src/graph/import_evidence.py` and imported **165 Passage nodes**, **27 EvidenceClaim nodes**, **56 EvidenceConcept topic nodes**, and bibliographic metadata for **14 Study nodes**. Added source, quotation-support, diagnosis-context, topic and study-scope links. These evidence links did not create new causal disease relationships.
- Added Neo4j full-text indexes and verified every imported passage/claim property and supporting quotation, including exact page-to-study and claim-to-diagnosis references. Verified an unchanged re-import created zero duplicate nodes or links. Existing record-ID removal requires an explicit migration, and updates retire only stale managed evidence links.
- Added `src/retrieval/answer.py`, combining bounded graph paths, direction-scoped checked evidence, study limitations, required conflicting findings, separately observed trajectories and lexical full-text search leads. It produces Markdown or JSON with DOI/PDF-page citations and table-row citations.
- Implemented explicit coverage gaps. **Two existing pair relationships** currently have direct checked annotations: the shared-smoking interpretation of `I70 -> J44`, and conflicting literature qualifying `K30 -> K80`. General disease context is not presented as an explanation of every graph edge.
- Kept unreviewed search hits separate from accepted explanations, preserved population/study scope, did not convert relative risks to patient probabilities or multiply risks along paths, and labelled paths composed from pairs separately from observed full trajectories.
- Tested **seven live scenarios**: COPD, breast cancer, kidney disease, obesity forward, type 2 diabetes, gallstones and hypertension forward. Checked citations, direction, conflict retention and missing-evidence behaviour. In particular, the kidney-disease answer reports temporal context while explicitly identifying the absence of a checked targeted biological mechanism in the current selection.
- Added eight evidence tests, bringing the suite to **21 passing tests**. They cover exact source quotations, invalid quotations/pairs, ambiguous diagnoses, directional scope, distinction between related context and explanation, required conflicting evidence and honest coverage gaps.
- Reverified the original **681 diagnoses, 4,014 temporal associations and 1,171 complete trajectories**, including their properties and source references, after adding the evidence layer.
- Saved generated page/claim files, manifests, import verification and evaluation reports in the local extracted/reviewed data folders. Saved readable example answers and their evidence packets under the chat workspace's `outputs/paper_evidence_examples/` folder.
- Demonstrated a live query, **What could contribute to COPD?**, returning two graph paths, five checked statements and three source limitations. Opened its output in a local read-only HTML result viewer and expanded a supporting quotation with its paper/page citation. Saved the live Markdown/JSON output, HTML view and screenshot in `outputs/paper_evidence_examples/`. The viewer displays a completed CLI query result; it does not accept new questions.
- Added `docs/paper_evidence.md` and a curated-evidence README, and updated the main README and Neo4j documentation with the implemented scripts, schema, rerun commands, coverage and limits.

Answers are currently assembled locally from checked paraphrases and retrieved graph/text evidence. No language-model API, paid model or embedding model was called, and no web application was created. This is the GraphRAG retrieval foundation and a cited extractive prototype; clinical review and free-form LLM synthesis remain unimplemented. The new work is local and has not been committed or pushed.

## 17 Larger Neo4j graph view demonstrated

Completed on **10 November 2026**:

- Confirmed the existing local Neo4j instance was running and reopened its Browser workspace.
- Executed a read-only query selecting **80 diagnosis nodes and 250 observed directional associations** around `N18`, including diagnoses within two graph steps.
- Preserved a connecting path for each displayed diagnosis and independently verified that all 80 nodes belonged to the same connected view.
- Returned individual association records for graph display, expanded the result to fullscreen and fitted the network into view. Left the larger graph tab available to the user.
- Saved the reusable query as `outputs/neo4j_walkthrough/larger_view.cypher` and the screenshot as `outputs/neo4j_walkthrough/larger-view-80.png` in the chat workspace.

This demonstration queried the existing dataset without changing database records or source files. No commit or push was performed.

## 18 Current completed-work status

The project has a running local Neo4j research graph, preserved pair/full-trajectory evidence, readable association captions, a searchable paper-page corpus, checked and scoped seed explanations, and local graph-plus-paper retrieval producing cited extractive answers with explicit evidence gaps. A guided Browser walkthrough has been completed. Clinical review remains pending; observed temporal paths are not established individual causes. A project web application and LLM-generated explanations have not yet been implemented.


## 19 Final disease scope revised

On 12 November 2026, revised the English specification to v0.4 after supervisor feedback. Defined a backward-only search ending at FINAL, updated the architecture and added acceptance checks for downstream exclusion. Documented possible roles for BigQuery, MIMIC-IV v3.1, the KAUST drug-effects study and CauseNet. Updated the scope summary and README. This entry records a specification change.

## 20 Backward disease explorer and cited evidence

On 17 November 2026, connected a local disease-selection interface to the existing Neo4j and paper retriever. The answer CLI, web interface and Markdown export trace up to three incoming steps ending at the selected diagnosis. The retriever omits repeated nodes and selects observed four-diagnosis trajectories only when the last diagnosis matches FINAL and the depth permits three steps. The full published trajectories remain preserved in the database.

The interface opens on COPD. Selecting an arrow shows the Jensen workbook row, pair count, reported relative risk and available checked paper passage. Diagnosis-level evidence and conflicting findings are listed separately. The extractor and paper-based retrieval run locally. Free-form LLM synthesis and clinical review remain pending.

Ran all 21 project tests. Verified the live evidence endpoint for COPD, gallstones, chronic kidney disease and obesity at depths one, two and three, plus the Markdown citation export and invalid inputs. Opened the local explorer and verified that the I70 → J44 citation expands to the shared-smoking passage on physical PDF page 7, alongside the reference to Supplementary Data 1, row 2134.

## 21 Paper coverage audit

On 17 November 2026, reconciled the 17 registered sources against the extracted page index and checked-claim records. Documented all 17 plus the separately supplied KAUST preprint in [the paper coverage inventory](docs/paper_coverage.md). Six indexed papers currently contribute zero checked statements. The audit also identified the answer-stage filter that limits returned search hits to pages already associated with selected evidence.

## 22 Retrieval chunk comparison

On 17 November 2026, tested nine chunking strategies on all 165 indexed pages. Compared first-five retrieval results for 14 questions, verified the offsets of all 27 checked quotations and inspected the treatment of a PDF table, figure caption and bibliography. The 320-word sentence-aware windows with approximately 64 words of overlap matched whole pages on complete evidence for 7 of 14 questions while reducing median retrieved text from 3,757.5 to 1,404 words. Recorded the [benchmark and per-question results](docs/chunking_benchmark.md). The experiment used in-memory indexes.

## 23 Semantic, hierarchical and contextual chunking compared

Completed on **19 November 2026**:

- Reused the saved structured extraction for **16 available PDFs, covering 200 pages**, with the existing source corrections. The detailed visual audit remains deferred at the user's request.
- Implemented and tested **11 configurations**: cleaned pages, five structure-based sizes, two semantic thresholds, two-level child-to-parent retrieval, metadata contextualization and generated contextualization. Tables and linked captions retain the existing structural handling. Every source span remains traceable, and excluded reference/backmatter material stays outside searchable chunks.
- Compared BM25, dense vector retrieval and their reciprocal-rank fusion on the same **23 development questions**, with at most five returned passages and a **4,096-token budget**. Counted expanded hierarchical parents against the budget. Separately checked whether all 27 reviewed quotations remained intact within returnable chunks. Generated prefixes cannot satisfy source-evidence checks.
- Used local **all-MiniLM-L6-v2** embeddings and **Qwen2-0.5B-Instruct Q8_0** contextual generation through llama.cpp b12521. Generated and cached all **689** passage contexts. Long embedding inputs use token-weighted window pooling so their tails are retained. No external inference API was called.
- Found and fixed a semantic sentence-boundary bug that split author-year citations at `et al. 2021`. Added regression tests for citations, PDF line wraps, abbreviations and cross-element source offsets, then regenerated the semantic candidates and reran the comparison. Preliminary results were superseded by this corrected run.
- Final hybrid retrieval scores were **18/23 for semantic p90**, **17/23 for semantic p95, structure 240, structure 640 and hierarchical retrieval**, **16/23 for both contextual variants and structure 160**, and **15/23 for pages, structure 320 and structure 480**. Semantic p90 retained 25/27 quotations intact, semantic p95 retained 26/27, and structure 240/640 and hierarchical retrieval retained all 27. These strict quote-preservation checks are distinct from retrieval scores.
- Inspected a small sample of generated contexts. Some were generic, copied source wording or ended unfinished. All 689 were nonempty; 68 exceeded the requested soft limit of 45 words. Retained these outputs as generated for an honest evaluation of this small model. The recorded generation timer includes long laptop interruptions and is unsuitable for speed comparisons.
- Passed the **31 existing tests** and **three new regression tests**. Checked source offsets, excluded roles, unique final chunk IDs, hierarchical parent references, parent deduplication, budget accounting and rejection of generated-prefix-only evidence. Compiled the new Python modules and passed the Git whitespace check.
- Saved [the full comparison](docs/chunking_methods_comparison.md), including per-question outcomes, indexing token volume, model settings, limitations and stronger-machine rerun commands. Added optional dependencies in `requirements-experiments.txt`. Saved candidate data, context/embedding caches, source fingerprints and an evaluation manifest under `.local/chunking_comparison/`. Stopped the temporary inference server after generation.

The semantic p90 lead is one development question; this does not establish general superiority. Structure 240 provides a useful comparison baseline with 17/23 retrieval success, all 27 quotations intact and a median 1,250 returned tokens. A stronger context/embedding model and independent questions may change the ranking. This experiment did not replace the live retrieval index or modify Neo4j. Detailed source review and clinical validation remain pending. No commit or push was performed.

## 24 Panel saved and shared retrieval failures investigated

Investigated on **19 November** and finalized on **20 November 2026**:

- Saved the complete fictional [panel discussion](docs/panel_review_1.md), including the Maestro response, and a separate [what_to_do_1 plan](docs/what_to_do_1.md). Kept the proposed plan distinct from completed work.
- Investigated the four questions missed by every budgeted hybrid configuration. Reproduced saved result IDs and pass/fail outcomes for **132 question/configuration/retriever combinations**, and recorded gold-passage ranks, token sizes, query text and returned evidence.
- Rendered and visually checked five relevant source pages, covering the causality limitation, shared-condition explanation, Jensen study identification and trial group-size table. The full visual corpus audit remains deferred.
- Confirmed that all four expected evidence targets survive in returnable chunks in every configuration. Diagnosed separate ranking/candidate-pool, context-budget and evaluation-target issues. The causality query's lexical filter discards `cause`; retaining it alone moves the structure-240 passage from no BM25 result to rank 76, which does not solve retrieval. No production query-policy change was made from that single example.
- Clarified that the Jensen study-identification question can retrieve the correct primary article while failing the designated review-table test. Preserved the historical strict scores and documented why they must not be interpreted as general answer accuracy.
- Repaired the trial table's split `Canakin` / `umab` spanning heading using the rendered PDF. Added a hash-pinned correction that restores drug-to-dose labels while preserving sample sizes, every data row and footnotes. Original PDFs and parser caches remain unchanged.
- Evaluated this correction independently using structure-240 chunks. Exactly **one chunk** changed. Trial-table ranks improved from **32 to 25 for BM25**, **16 to 15 for dense**, and **22 to 19 for hybrid**; it still falls outside the top five. Overall hybrid success remains **17/23**. All 23 original-control outcomes reproduced for each retriever.
- Confirmed that the existing answer-selection code includes the Jensen causality limitation independently of full-text ranking. Added regression tests for that behavior and for the repaired table header/data mapping. **All 36 tests passed.**
- Added `src/retrieval/audit_retrieval_failures.py` and saved the [step-1 findings](docs/retrieval_failure_audit_1.md). Detailed diagnostics, controlled results, source fingerprints, the pre-repair correction-file snapshot and inspected page renders are in `.local/chunking_comparison/failure_audit/`.

Step 1 is complete as a failure investigation with one extraction repair. The remaining retrieval weaknesses are documented, not solved. The current correction is applied by the next structured-index build; the live paper index and Neo4j were not modified. Historical benchmark snapshots remain unchanged. Independent evaluation questions and subsequent retrieval selection remain later steps. No commit or push was performed.

## 25 Development and reserved evaluation sets prepared

Completed on **20 November 2026**:

- Created and froze **40 questions**, split into **20 development and 20 reserved final cases** in `evaluation/v1/`. Each split has **16 supported questions and four abstention/scope cases**. Neither new split has been run through retrieval or answer generation.
- Defined expected answer points, required qualifications, prohibited claims, acceptable uncertainty and supporting evidence for each case. Covered mechanisms, contributing factors, conflicting findings, study limitations, numerical/table interpretation, multi-passage support, missing information and backward-only graph scope.
- Anchored **45 evidence records across all 16 available papers** to exact source quotations and physical PDF pages. Preserved source PDF hashes and either existing reviewed-claim references or prepared-element IDs, hashes and text offsets. The development split contains 24 evidence records; the reserved split contains 21.
- Checked expected answers against saved passages and existing reviewed claims. Visually inspected **seven targeted PDF pages**, including table headings and numerical group mappings. This targeted check does not replace the deferred full visual corpus audit or clinical review.
- Added a frozen rubric separating corpus quote integrity, strict retrieved quote coverage, collective source-span coverage and human assessment of answer sufficiency/citations. Positive retrieval metrics use 16 cases per split; abstention and scope behavior are assessed separately. Kept the five-passage/4,096-token comparison budget with a fixed reference tokenizer.
- Supported alternative evidence locations with AND/OR evidence groups, including an explicit alternative passage in the blood-pressure development question. Marked questions requiring a particular table as designated-location cases. Defined a separate adjudication process for other scientifically adequate passages without silently changing historical strict scores.
- Recorded question-file, rubric and project-input hashes in a frozen manifest. Added `src/evaluation/validate_suite.py` to check split structure, duplicates, source availability, exact quotation spans, page references and hashes without running the questions.
- Added `src/evaluation/suite.py`, which returns questions and input fixtures without gold answers. It defaults to development; reserved loading requires a configuration explicitly locked to the suite manifest. This is an accidental-use guard, not filesystem access control. No final configuration has been released.
- Added five safeguard tests. **All 41 project tests passed**, and source-integrity validation passed for all 45 evidence records with **zero evaluation queries executed**. These are software/source checks, not retrieval or answer-quality scores.
- Saved the [evaluation protocol](evaluation/v1/README.md) and [readable development review sheet](docs/evaluation_development_v1.md), and linked them from the README.

This is a prospectively reserved question-level evaluation within a familiar corpus. The assistant authored both sets, some source contexts overlap, and supervisor review remains pending; it is not a blind external or clinical benchmark. Step 2 is complete as dataset and rubric preparation. An end-to-end scorer and development-only configuration comparison remain subsequent work. The live index and Neo4j were not changed, and no commit or push was performed.

## 26 Corpus reconciled and one shared paper retriever connected

Implemented on **20 November 2026** (revised step 1). Codex completed the verified backup of untracked data (611 files, all SHA-256 matches) and the local checkpoint commit `89b81b6`, and created the project `.venv`; the pinned dependencies were installed in it (Python 3.14.5, `torch 2.12.1+cpu`, `sentence-transformers 5.5.0`, `pip check` clean). The remaining work was implemented as follows.

- Copied every input pinned by evaluation v1 byte-for-byte to `evaluation/v1/pinned_inputs/` and verified all five hashes **before** any edit. Marked `/evaluation/v1/**` as `-text`, because the v1 hashes cover CRLF working files that Git previously stored as LF.
- Added one eligibility policy with explicit `local` / `public` profiles, used by both the page and structured pipelines. File existence no longer makes a source eligible; unknown statuses are rejected.
- Replaced the stale register `processing_status` with per-stage state derived from artifacts, and added a versioned corpus inventory. S016/S018 and the Jensen supplements now report their actual stages. No source identity field changed.
- Built the **provisional structure-240 index** (16 papers, 200 pages, 780 chunks) with current corrections, alongside the superseded 320-word index. All 28 `prepared_element` anchors resolve.
- Mapped all **27 reviewed claims** to index elements without editing them: 24 exact, 2 whitespace-normalized, 1 multi-element.
- Added the shared hybrid retriever (BM25 + pinned MiniLM, RRF k = 60, top 50 per ranker, 5 passages / 4,096 reference tokens) with an explicit lexical diagnostic mode and no silent fallback. Connected it to the answer path and explorer. Text search now covers every eligible paper; results appear only as labelled unreviewed candidate passages, never on arrows, and are deduplicated against reviewed claims.
- Added a development-only runner reporting retrieved, deterministically supplied and combined evidence separately.
- Created evaluation **v1.1** with an amendment record. Questions, evidence and rubric are identical to v1; it is not a fresh holdout. v1 validates from its snapshot and v1.1 from the corrected inputs, with zero queries executed.
- **63 tests passed** in a Linux Python 3.14 mirror (41 existing, 22 new), using a fake graph client and a stub dense encoder. The live Windows acceptance run followed:
  - **63/63 tests passed** in the project `.venv`. Neo4j started with no recovery messages, and a read-only check confirmed **681 diagnoses, 4,014 associations and 1,171 trajectories**.
  - The explorer loaded the pinned MiniLM once and ran in **hybrid** mode over 16 papers. For COPD it returned five labelled unreviewed candidate passages, including pages outside the claim-backed set (S015 p. 4 and 8, S004 p. 9, S012 p. 3), while the I70 → J44 arrow panel showed only the Jensen pair and the reviewed smoking claim.
  - **Development baseline** (provisional structure-240 hybrid, development split only, saved under `.local/evaluation_runs/development_20261120T232421Z/`): corpus quote integrity **23/24**; retrieved strict **7/16**; retrieved collective **7/16**; supplied by claim selection **3/16**; combined **11/16**; four boundary cases not scored. The one non-intact quote (DEV09, 936 characters) is longer than a 240-word window and is split across two chunks. These figures use a different question set and scorer from the historical 17/23 and are not comparable with it.

Found, not fixed: the explorer's question template pulls an "Author’s contributions" section, and backmatter detection misses the curly-apostrophe form. No tuning, reserved-split use, Neo4j change, new claim or LLM call was made. See [step 1](docs/step1_shared_retriever.md).

## 27 Product input decisions and product questions frozen

On **21 November 2026**, recorded the author's [product decisions](docs/product_decisions.md): exploration starts from a selected diagnosis, with a featured row chosen by evidence coverage; symptom or lay-language input leads to at most two clarifying rounds over a reviewed lookup table and ends with the user choosing a diagnosis, never a model diagnosis; red-flag terms show an urgent-care message first; every answer carries a medical disclaimer. Iterative questioning until the model "knows" the user's condition was considered and rejected as a diagnostic symptom checker.

Listed all [681 selectable diagnoses](scoped_diseases.md) with incoming/outgoing Jensen pair counts and reviewed-context counts; 14 diagnoses currently have reviewed paper context.

Froze **21 product development questions** in `evaluation/product_v1/` (hash-pinned) covering contributor questions, numbers, conflicting evidence, symptoms, urgent symptoms, clarification of lay terms and out-of-scope requests. They were drafted by the assistant from user scenarios before opening any passage for them and approved by the author. Evidence mapping is pending; no retrieval run has used them. A separate reserved product set is still required before any final product-level claim.

Evidence for the 21 product questions was then mapped in `evaluation/product_v1/evidence_map.json`, after the questions were frozen and pinned to their hash. Eleven answer-type cases have AND/OR support groups built from 18 reviewed claims, one index passage (S012's list of early pre-COPD conditions) and 8 Jensen graph facts; graph facts are reported separately from paper retrieval. The ten behaviour-only cases define required redirects, refusals and allowed topic codes, all present in the graph. Mapping exposed one scope trap: the fatty-liver paper mainly reports diseases *after* MAFLD, which the backward-only explorer must not display (P07). A test verifies every anchor against the claims, the index and the Jensen tables. **66 tests passed.**

## 28 Backmatter defect fixed and step 3 comparison run

On **21 November 2026**, fixed a confirmed extraction defect before tuning: 89 reviewed element-level role corrections remove publication backmatter and licence notices that the builder's heading pattern missed, while deliberately keeping S012's abstract and S015's results table found under the same headings. Rebuilt the baseline as structure-240 revision 2 (746 chunks); all 27 claim mappings and 29 evaluation anchors are unchanged. Recorded evaluation metadata v1.2 with an amendment; v1.1 keeps a snapshot of its previous input, and v1, v1.1 and v1.2 all validate.

Added a semantic-index builder and two retriever options (query policy, neighbour expansion) whose defaults reproduce the integrated baseline, plus a comparison runner. On development data only, with the pinned MiniLM and the same 5-passage / 4,096-token budget: structure-240 **7/16**, semantic p90 **5/16**, semantic p90 + neighbours **10/16** development cases (product paper evidence 2, 3 and 4 of 11). Expansion, not semantic boundaries, drove the gain, at about 1.75× the delivered tokens; the query policy changed no outcome. Structure-240 with neighbours remains untested, so **no configuration was selected** and the reserved split was not used. **69 tests passed.** See [step 3](docs/step3_retrieval_comparison.md).

On **24 November 2026**, ran the missing control D, structure-240 with neighbour expansion: **8/16** development cases and 2/11 product cases at a median 2,687.5 tokens. Expansion helps on both chunkings, and semantic boundaries add to it only in combination: semantic p90 + neighbours (C, 10/16, 4/11, median 2,366.5 tokens) leads on both question sets at lower context cost. No configuration is locked yet and the reserved split is unused.

Then **locked configuration C** (semantic p90 + neighbour expansion, hybrid, baseline query, 5 passages / 4,096 tokens) in `evaluation/v1_2/final_configuration.json`, with index and code hashes, the development results and the rationale, and made it the retriever's default for the explorer and runners. Remapped the 27 claims to the semantic index (all resolve). Added a one-shot reserved runner that refuses any mismatch with the lock or a second run, and reads gold only after retrieval. **76 tests passed.** The reserved split has not been run yet.

**Reserved split run once** with the locked configuration (development sanity check reproduced 10/16 first): **13/16** retrieved strict and collective, quote integrity 20/21, median 2,140 tokens. No sign of overfitting to development, within the limits of 16 assistant-authored cases over partly different papers. Step 3 is complete; this reserved set is now spent for retrieval tuning.

## 29 Step 4a schema and review workflow designed

On **24 November 2026**, wrote the [step 4a design proposal](docs/schema_design_step4.md): new node types (exposure, behaviour, body measure, biomarker, mechanism, intervention), typed links stored as nodes with one evidence record per study, link types with allowed and forbidden interface wording, a human review workflow with an acceptance checklist, a backward-only guarantee and an additive migration starting from the 27 claims and a COPD / obesity pilot. Principles were taken from S018 after reading it (causal semantics only on a marked subset of relations, temporal order as a hypothesis, alternative explanations attached, machine-proposed content reviewed). **Design only**: no graph change, import or extraction. Six questions await the supervisor, first of all who can accept links.

## 30 Step 5a: constrained, cited explanations

On **24 November 2026**, chose a free cloud provider (Groq, OpenAI-compatible; Gemini as fallback) because the laptop cannot run a strong model. Built a provider-agnostic client that reads its key from `.env`, and an explanation generator: the answer packet becomes labelled evidence items (paths, claims by type, coverage gaps, unreviewed passages), the model writes cited sentences in fixed sections, and code checks every sentence (existing citations, section-evidence agreement, unreviewed passages kept separate, no personal, predictive, certain or unnegated causal wording, required limitation and gap). One retry, then fallback to the reviewed evidence; the disclaimer is always added by code. Added an explorer button and an `--explain` CLI flag. **85 tests passed** with a fake model; the live provider has not been called yet. See [step 5a](docs/step5_explanations.md).

First live explanation on **24 November 2026**: Gemini was overloaded (503), so Groq `openai/gpt-oss-120b` became the provider. The COPD explanation passed all checks on its second attempt and was faithful on review, apart from two mildly unsupported paraphrases (overview detail, softened gap sentence). The first attempt had been cut off by the token limit after hidden reasoning; prompt v2 raises the budget, rejects truncated answers and tightens the gap and study-detail rules. **86 tests passed.**

Second live run: the model re-cited an unreviewed passage's claim to the registry paths and used "pathway leading to". Prompt v3 has code write the paths section, adds a grounding check (sentence content words must appear in the cited evidence, with a bounded tolerance) and refuses "lead(s) to"-type wording. Replaying the second run through v3 rejects both bad sentences and keeps all seven faithful ones. **86 tests passed.**

Third live run: all reviewed-evidence sentences faithful, but summaries of unreviewed passages mentioned conditions after COPD. Prompt v4 stops giving unreviewed passages to the model (they remain listed, raw, on the page) and rejects after-FINAL wording and evidence ids in text. **87 tests passed.**

Fourth live run (prompt v4): passed on the first attempt and was faithful sentence by sentence for COPD. Step 5a is complete; broader validation belongs to step 6.

Explorer test at depth 2 exposed a composed path described as "a sequence" and a missing composed-path warning in the code-written sentence. Prompt v5 restores the warning and rejects sequence wording for composed paths. **88 tests passed.**
