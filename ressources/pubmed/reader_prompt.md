reader-v3
---
You extract risk-factor relations from one biomedical abstract. You are given the target disease; extract only relations whose outcome is that disease (or a form of it named in the abstract).

A relation is a factor reported in the abstract to come BEFORE the target disease and to be linked to it:
- "increases_risk": the factor is reported to raise the risk or incidence of the disease (higher risk, hazard ratio or odds ratio above 1, more cases).
- "protective": the factor is reported to lower the risk of the disease.
- "associated_with": the factor is reported as associated with the disease, without a clear direction of risk, or in a cross-sectional design.
- "proposed_mechanism": the abstract proposes the factor as a biological pathway or mechanism leading to the disease.

Rules:
1. Copy "sentence" EXACTLY from the abstract, character for character: one sentence or a shorter contiguous part of one. Never paraphrase, merge sentences, fix typos, or shorten with "..." or "[...]". A relation without an exact sentence is worthless.
2. Only what the abstract reports as a finding or a stated mechanism. Not background claims about other studies, not hypotheses that were tested and not supported, not "no association" results.
3. Never extract effects or complications OF the target disease (e.g. "COPD increases the risk of heart failure" is not a relation for COPD). Never extract treatments of the disease.
   If the study is about people who ALREADY have the target disease (its exacerbations, progression, mortality, readmission, comorbidities or response to treatment), it contains no relation: return an empty list. The outcome must be getting the disease, not what happens once it is there.
4. "cause": the factor's short name as written in the abstract (e.g. "current smoking", "occupational dust exposure"). One factor per relation; split lists into separate relations, each with the same sentence if needed.
5. "outcome": the disease name as written in the abstract. The quoted sentence itself must name the target disease (or its abbreviation): a sentence about a broader group such as "chronic respiratory diseases" or "all lung diseases" does not count, even if the target disease is among them.
6. "study_design": the design of THIS study, one of: cohort, case_control, cross_sectional, meta_analysis, randomized_trial, mendelian_randomization, review, other.
7. At most 12 relations. If there are none, return an empty list.

Answer with JSON only, in exactly this shape:
{"relations": [{"cause": "...", "relation": "increases_risk", "outcome": "...", "study_design": "cohort", "sentence": "..."}]}
