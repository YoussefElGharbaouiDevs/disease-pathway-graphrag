# Disease Pathway GraphRAG

An academic PFA project for exploring disease relationships through a scientific knowledge graph and evidence-grounded explanations.

Users select a final disease and trace possible contributors backwards. Each displayed path ends at the selected diagnosis. An explanation identifies the evidence and its limitations for each link.

Every displayed connection should retain its supporting publication and evidence location. Associations, temporal sequences and reviewed causal findings are represented distinctly.

## Project structure

```text
ressources/          Scientific papers, attribution and source register
  supplements/       Original published relationship tables
data/
  extracted/         Jensen CSVs, candidate graph tables and manifests (local)
  reviewed/          Extraction review, paper claims and verification reports (local)
src/
  extraction/        Workbook/PDF extraction and checked-evidence preparation
  graph/             Local Neo4j setup, graph/evidence import and bounded searches
  retrieval/         Graph-plus-paper retrieval and local cited answers
  evaluation/        Frozen-question loading and source-integrity checks
evaluation/v1/       Development/reserved questions, evidence and scoring rubric
app/                 Local browser interface for the final-disease search
tests/               Evidence-preservation and input-integrity checks
docs/                Project requirements, scope and reading list
```

## Research corpus

The source register contains 18 papers: five original project references, twelve PubMed additions and the supervisor-supplied KAUST preprint (S018). This public repository includes 14 open-licensed PDFs. Two local research copies (S016 and S018) are used on the research machine only and are not redistributed; two papers await full-text access. The [corpus inventory](ressources/corpus_inventory.json) records which papers each index contains. See [ressources](ressources/README.md) and [attribution](ressources/ATTRIBUTION.md).

Two Jensen supplementary workbooks provide 4,014 published directional diagnosis pairs and 1,171 four-diagnosis trajectories. They have been checked against the sources and imported into the local prototype graph. Extraction accuracy has been reviewed; clinical and causal interpretations remain unreviewed.

## Prototype progress

1. Defined study-specific diagnosis, pair-evidence and full-trajectory records.
2. Checked source values, inspected twenty examples and recorded assistant extraction review.
3. Imported the dataset and source references into a local Neo4j instance.
4. Tested bounded backward, forward and combined searches.
5. Indexed 165 pages from 14 papers and added 27 checked evidence statements from eight papers. Local retrieval now returns graph paths and cited extractive answers, with explicit evidence gaps. LLM synthesis remains unconnected.

## Documentation

- [PubMed pipeline](docs/pubmed_pipeline.md): fetch abstracts, read them with a model, check and merge into links; test set and scoring.
- [Current scope](docs/project_scope.md)
- [Project Requirements Specification v0.4](docs/Project_Specification_v0_4_EN.docx)
- [PubMed reading shortlist](docs/PubMed_Expansion_Shortlist.md)
- [Reference manager citations](docs/PubMed_Expansion_References.ris)
- [Jensen extraction and rerun instructions](docs/jensen_extraction.md)
- [Local Neo4j setup, review and search instructions](docs/neo4j_setup.md)
- [Paper evidence and cited retrieval](docs/paper_evidence.md)
- [Chunking-method comparison across 16 available papers](docs/chunking_methods_comparison.md)
- [Simulated project panel review](docs/panel_review_1.md)
- [Maestro's implementation plan — what_to_do_1](docs/what_to_do_1.md)
- [Step 1 — Retrieval failure investigation](docs/retrieval_failure_audit_1.md)
- [Step 2 — Evaluation protocol and frozen question sets](evaluation/v1/README.md)
- [Development questions and expected answers](docs/evaluation_development_v1.md)
- [Revised step 1 — Corpus reconciliation and the shared paper retriever](docs/step1_shared_retriever.md)
- [Evaluation v1.1 — metadata revision of the frozen suite](evaluation/v1_1/README.md)
- [Product decisions — user input, symptoms and safety](docs/product_decisions.md)
- [Step 3 — Controlled retrieval comparison](docs/step3_retrieval_comparison.md)
- [Step 4a — Schema and review workflow for factors and mechanisms (design proposal)](docs/schema_design_step4.md)
- [Step 5a — Constrained, cited explanations](docs/step5_explanations.md)
- [Scoped diseases — the 681 selectable diagnoses](scoped_diseases.md)
- [Completed project work](PROJECT_LOG.md)

## Development status

The local prototype graph retains 681 diagnosis nodes, 4,014 temporal associations and 1,171 complete trajectories, now accompanied by paper-page and checked-claim evidence. Source checks, graph read-back, repeat-import verification and bounded searches passed. The retrieval CLI produces cited answers using checked paraphrases, retaining conflicting evidence and reporting missing explanations. Two pair connections currently have direct annotations; general disease context does not explain the remaining connections automatically. The web explorer displays incoming paths and cited evidence per connection. Since step 1, the explorer and the evaluation runner share one paper retriever (since step 3, the locked semantic-p90 hybrid configuration with neighbour expansion) that searches all eligible indexed papers; its results are shown separately as unreviewed candidate passages, never as explanations. Clinical review and LLM synthesis remain pending. See the linked instructions for commands. Credentials, runtime files and generated data remain outside version control.

## Open the disease explorer

From the project directory:

~~~powershell
.\.venv\Scripts\python.exe src/graph/local_neo4j.py start
.\.venv\Scripts\python.exe app/explorer.py
~~~

The explorer loads the pinned MiniLM model once at startup and stops if it is unavailable (`--mode bm25_diagnostic` runs lexical search only, labelled as such). `--profile local` is the default on this machine; use `--profile public` for anything shared.

Open [the local explorer](http://127.0.0.1:8765/). It opens on COPD (J44). Select a disease and depth, then click an arrow to inspect the Jensen pair and any checked paper passage. Export the cited answer from the results. The local retrieval API at `/evidence.json?disease=J44&depth=2` returns the same evidence for future answer generation.
