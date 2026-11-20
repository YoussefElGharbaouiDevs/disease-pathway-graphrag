# Evaluation suite v1.1 — metadata revision of v1

Created 20 November 2026 during step 1. **No retrieval run is recorded against this manifest yet.**

v1.1 is not a new question set. Its questions, gold evidence and rubric are the v1 files themselves (`evaluation/v1/development.json`, `reserved_final.json`, `rubric.json`), byte-identical. Only the pinned project inputs changed, because step 1 corrected the source register and the index builder. Every v1 limitation still applies, and **this is not a fresh holdout**.

| File | Purpose |
|---|---|
| `manifest.json` | Successor manifest: question files, corrected project inputs, hash policy |
| `amendment.json` | Every changed input with old/new hashes, the fields changed and why |

## Hashing

v1 hashed raw bytes of CRLF working files while Git stored LF, so a fresh clone could not reproduce them. v1.1 hashes content after converting CRLF to LF, so it holds on any checkout. The register is pinned through its identity fields only (source ID, status, file, PDF hash, DOI, title), because its derived processing state changes whenever an index is built. `/evaluation/v1/**` is now marked `-text` so Git keeps the v1 files' exact bytes.

## Validation

```powershell
python src/evaluation/validate_suite.py --version v1            # v1 from its byte snapshot
python src/evaluation/validate_suite.py --version v1.1          # corrected inputs + source anchors
python src/evaluation/validate_suite.py --version v1.1 --hashes-only   # without the local PDF corpus
```

The reserved split stays locked exactly as in v1; see [the v1 protocol](../v1/README.md).
