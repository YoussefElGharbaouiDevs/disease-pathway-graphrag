# Evaluation suite v1.2 — metadata revision

Created 21 November 2026 before the step 3 configuration comparison. Questions, gold evidence and rubric are the unchanged v1 files; **this is not a fresh holdout**.

The only changed input is the structure-correction file: 89 reviewed role corrections remove publication backmatter (author contributions, declarations, licence notices and similar) from search. See `amendment.json`. v1.1 keeps a byte snapshot of the previous correction file in `evaluation/v1_1/pinned_inputs/`, so v1, v1.1 and v1.2 all remain verifiable.

```powershell
python src/evaluation/validate_suite.py              # latest (v1.2)
python src/evaluation/validate_suite.py --version v1.1
python src/evaluation/validate_suite.py --version v1
```
