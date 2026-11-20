# Curated paper evidence

`claims.json` contains 27 assistant-checked seed statements from eight of the project's open-licensed papers. Source IDs resolve to full bibliographic metadata, original PDF checksums and individual license notices in `../sources.json` and `../ATTRIBUTION.md`.

Each statement is an attributed paraphrase with exact quotation anchors and a physical PDF page. `prepare_evidence.py` resolves those anchors against the unchanged PDFs' extracted page text and saves the full quotation and offsets locally. Do not replace a failed anchor with a guessed quotation.

Mechanisms, contributing factors, observational context, conflicting findings, study limitations and intervention results remain distinct. Diagnosis context, backward explanation targets and forward explanation sources are declared separately. A temporal graph connection is not upgraded to a causal relationship.

The review records source-text agreement by Codex, not clinician or supervisor approval. Statements discussing prior research are labelled as such; a paper citing the Jensen cohort is not counted as independent replication. Unreviewed searchable page text is not automatically admitted as a supported claim.

See `../../docs/paper_evidence.md` for the schema, scripts, current coverage and test instructions.
