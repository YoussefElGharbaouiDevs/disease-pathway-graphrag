# Evaluation suite v1

Created 20 November 2026 for step 2 of [Elias's plan](../../docs/what_to_do_1.md). **No retrieval or answer-generation run has been performed on this suite.**

## Files and intended use

| File | Purpose |
|---|---|
| `development.json` | 20 questions with expected evidence, answer requirements and limitations, available for future tuning |
| `reserved_final.json` | 20 reserved questions with gold evidence; do not use these to select models, prompts or retrieval settings |
| `rubric.json` | Frozen scoring definitions, budget, alternatives policy and final-run protocol |
| `manifest.json` | File hashes, pinned inputs, coverage and review limitations |
| [Development review sheet](../../docs/evaluation_development_v1.md) | Readable development questions and expected answers for supervisor discussion |

Each split contains **16 supported cases and four abstention/scope cases**. Positive retrieval metrics therefore have a denominator of 16 per split, not 20. Abstention and workflow behavior can be scored only when the answerer is connected; an ordinary retriever returning passages is not by itself an abstention failure.

## What the questions cover

The suite includes proposed mechanisms, contributing factors, conflicting findings, methodological limitations, quantitative/tabular evidence, multiple supporting passages, synthetic graph reasoning, missing individual data, unavailable sources and backward-only scope. It spans metabolic, cardiovascular, oncology, renal, liver, neurological and respiratory topics. Methodology questions test the handling of the research corpus and are separate from patient-facing contributor questions.

The questions are newly written, but the sources and development evidence are familiar from earlier project work. This is a **prospectively reserved question-level test within the existing corpus**, not an independent clinical benchmark, unseen-source test or blind external review. The assistant authored both splits. Some study contexts and broad capabilities occur in both; a family label and exact-duplicate checks cannot prove semantic independence. No claim of clinical validation follows from a passing score.

## Evidence representation

Every supported question includes a bank of exact source quotations and physical PDF page references. `reviewed_claim` records refer to the existing checked claim artifact. `prepared_element` records specify offsets in `plain(element.text)`, a hash of that exact normalized element, the original source element ID and PDF hash. These offsets must not be interpreted as raw PDF coordinates or old page-extraction offsets.

`support_groups` combine with **AND**. Within a group, `any_of` lists acceptable alternatives combined with **OR**. Multiple groups can require separate passages, including a qualification or conflicting result. The blood-pressure development case includes a reviewed alternative passage, so the schema is not restricted to one source location per answer.

For `answer_support` cases, an exact source quote is a reproducible automatic target, not the only possible scientifically adequate answer. Record and adjudicate other valid supporting passages under the rubric, separately from strict-target results. `designated_location` cases explicitly request a table and deliberately retain a location requirement.

Unsupported questions are deliberately constructed around missing inputs, unavailable sources or synthetic graph restrictions. They are **not assertions that no scientific evidence exists anywhere**. Their fixtures state the information available to the system. The graph examples use synthetic symbols and do not create new medical relationships.

## Keep three assessments distinct

1. **Quote integrity** — whether the corpus retains each expected quote intact in a returnable passage.
2. **Retrieved coverage** — whether returned source spans cover all required evidence, either as intact quotations or collectively across passages. Report these two coverage variants separately.
3. **Answer sufficiency** — whether the actual response is supported, appropriately qualified and correctly cited. This requires semantic review and is not proved by a substring test.

Use the same five-passage/4,096-token budget and reference tokenizer for every compared system. Count parent expansion and any text actually supplied to the answerer. A future runner must implement and record this contract; the current step prepares the dataset, rubric and integrity checks, not an end-to-end scorer.

## Validation and accidental-use guard

From the project root:

```powershell
python src/evaluation/validate_suite.py
python -m unittest discover -s tests -p test_evaluation_suite.py -v
```

Validation reads both splits to check structure and source integrity. It does not execute their questions, tune a model or produce retrieval scores. Its output contains counts and source IDs rather than reserved prompts or answers.

`src/evaluation/suite.py` provides `load_questions()`, defaulting to development. It returns only case IDs, questions and supplied input fixtures, so gold answers and expected evidence do not enter model prompts. Loading `reserved_final` requires a final-configuration JSON containing:

- `locked: true`;
- `suite_manifest_sha256` matching the frozen manifest;
- a nonempty `retrieval_configuration` describing the selected extraction/chunking version, embedding model and revision, rankers, fusion, expansion, budget, answer model/prompt if applicable, and code version.

No final configuration has been released. This guard is an accidental-use safeguard, not encryption or access control; the local reserved file is readable. Do not index either evaluation JSON, the review sheet, or gold answers into the RAG corpus. Keep the existing allowlist of source PDFs.

After final evaluation, any configuration change informed by the final errors requires a new reserved version for a fresh evaluation claim. The present file hashes make later edits detectable; deliberate revisions must be documented rather than concealed by silently regenerating hashes.

## Review limits

Expected answers were checked against saved source passages and existing reviewed claims. Seven additional targeted PDF pages were visually inspected during authoring. This was not a complete corpus audit. Source paraphrase review is distinct from clinical review, and some sources discuss hypotheses or preclinical findings. Supervisor review of the questions and scoring criteria remains pending. The reserved examples should not be used to repair or tune retrieval in the meantime.
