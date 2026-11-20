# What to do 1 — Maestro Elias

Saved from the simulated panel review of 19 November 2026. This is the proposed plan, not a record of completed implementation. Execution findings are recorded separately in PROJECT_LOG.md and linked investigation reports.

**Maestro — Elias:**

**Build an evidence-backed explorer of possible contributors to a selected disease.** Its output should explain what the indexed research supports, identify the limits of each connection, and end every displayed path at FINAL.

Proceed in this order:

1. **Investigate the current retrieval failures.**
   Examine the questions missed by every method, starting with the causality limitation. Record the failure stage and fix confirmed defects. Success means each miss has a documented explanation; changing chunk size without identifying the problem is insufficient.

2. **Establish the next evaluation set before more tuning.**
   Prepare the proposed 40 questions, split into development and reserved test sets. Include several disease areas and unanswerable cases. Record supporting passages, required qualifications and acceptable uncertainty for each question. Keep quotation integrity and collective evidence sufficiency as separate measures.

3. **Choose the retrieval configuration through controlled comparisons.**
   Use structure-based 240-word chunks as the baseline. Compare semantic p90 and the proposed context-expansion variant under the same retrieval budget. When stronger hardware is available, change the embedding model and contextual generator separately. Select on evidence quality and resource cost, then evaluate once on the reserved set.

4. **Expand explanatory coverage around identified gaps.**
   Start with several disease areas already represented in the corpus. Add reviewed factor-to-disease and mechanism relationships where the papers support them. Preserve study-specific evidence and distinguish observed trajectories from paths assembled across studies. Report coverage through supported explanations and explicit gaps, alongside node counts.

5. **Connect retrieval to constrained answer generation.**
   Supply the LLM with backward paths, supporting passages, relationship labels, limitations and conflicting findings. Require citations for substantive explanations. Unsupported connections must remain visible gaps. Generated contextual prefixes may help search but cannot serve as supporting evidence.

6. **Validate the complete user experience.**
   A successful demonstration lets someone select a disease, understand possible contributors, inspect each citation and recognize uncertainty. Check that no downstream diseases appear after FINAL, no population association becomes a personal causal verdict, and “missing evidence” is clearly distinguished from “evidence against a relationship.”

The immediate priority is **understanding the benchmark failures and defining independent evaluation questions**. The existing graph and extraction work provide a useful foundation; the next deliverable must demonstrate that the evidence retrieved can support the explanations the interface presents.
