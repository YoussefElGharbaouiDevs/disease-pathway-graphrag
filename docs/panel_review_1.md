# Simulated project panel review — 19 November 2026

Saved from the chat at the user's request. This is a fictional panel, not a recording of real people. The discussion is preserved below; the Maestro's complete response is saved separately in [what_to_do_1.md](what_to_do_1.md).

**Dr. Lina — Subject-Matter Expert, biomedical informatics and causal inference:**

“The project’s current purpose is to start with a selected disease, FINAL, and explore preceding conditions and possible contributors using scientific evidence. The central constraint is that an earlier diagnosis, a statistical association and an explanation of a mechanism are different findings. Our [project specification](project_scope.md) already recognizes that distinction.”

**Adam — Engineer:**

“We have a substantial foundation. The recorded graph contains 681 diagnoses, 4,014 directional associations and 1,171 complete trajectories. We preserved the Excel sources and provenance, built backward exploration, and added 27 checked paper statements. The latest experiment covered 16 PDFs and compared 11 chunking configurations.”

“My initial next-step proposal is to select semantic p90 because it scored highest, connect that index to the backward graph search, and add an LLM to explain the retrieved paths.”

**Nora — Devil’s Advocate:**

“I reject that draft. It assumes the winning retrieval score makes the system ready to explain paths. Our evidence inventory records only **two existing pair relationships with direct checked annotations**. If the LLM fills the remaining gaps using general disease passages, it could produce explanations that sound supported while the specific connection is unsupported. That would defeat the project’s main purpose.”

“Also, 18/23 versus 17/23 is one question. These are development questions we have reused. Selecting configurations against the same questions does not establish performance on new questions—a distinction also emphasized in [evaluation guidance](https://scikit-learn.org/stable/modules/cross_validation.html).”

**Sam — “The Stupid Customer,” deliberately literal end-user persona:**

“I reject it too. I type ‘What could have caused my disease?’ and receive a beautiful chain of arrows. Naturally, I read that as ‘Here is what happened to me.’ Apparently the arrows have a medical degree.”

“If the interface presents population findings as my personal explanation, the product fails even when every database query works correctly.”

**Dr. Lina — Expert:**

“Both objections matter. The existing system already has useful protections: it distinguishes evidence gaps, conflicting findings and composed paths. The new LLM must preserve those protections.”

“There is another limitation. The graph began with diagnoses because that is what the Jensen tables provide. Your intended explanation can also involve an exposure, a behavior, a biomarker or a biological mechanism. Those need explicit representation and supporting evidence. A diagnosis-only network cannot fully express your original idea.”

**Adam — Engineer:**

“I’ll revise the design. The answer will distinguish three things: documented possible contributors, preceding diagnoses observed in studies, and connections for which we lack an explanation.”

“I’ll also retain separate evidence records for each relationship, including its source, population, relationship type, quotation and limitations. Exposure and mechanism nodes can be added from reviewed paper evidence. An LLM-extracted relationship will enter a review queue before becoming accepted graph evidence.”

**Nora — Devil’s Advocate:**

“That addresses fabricated links, but we could still overstate a chain. Suppose one study supports W–Z and another supports Z–FINAL. Finding both does not establish that W explains FINAL in the same population. Keep the supporting studies separate and label the combined path.”

“Now look at the benchmark failures. **Every tested configuration missed the required evidence for the question about why an earlier diagnosis does not establish a cause.** That is central to this project. We should investigate that miss before celebrating the overall score.”

[Benchmark results](chunking_methods_comparison.md)

**Adam — Engineer:**

“Agreed. I’ll inspect shared failures before another broad parameter sweep. For each failure, we should establish whether the evidence was extracted incorrectly, split, ranked too low, excluded by the budget, or rejected by the scoring rule.”

“Study-wide limitations will also remain explicitly attached to their evidence. Their inclusion should not depend entirely on whether a general search ranks them highly.”

**Sam — Customer:**

“And please explain what ‘no evidence found’ means. Did science find no relationship, or did this application search sixteen papers and come up empty? Those are very different messages.”

**Adam — Engineer:**

“The interface will say ‘No supporting explanation found in the indexed corpus’ when that is what happened. It will show coverage and let users open the supporting passage. Scientific disagreement will be displayed separately from missing coverage.”

**Dr. Lina — Expert:**

“Now the chunking conclusion needs refinement. Semantic p90 preserved 25 of 27 checked quotations intact; structure-based 240-word chunks preserved all 27. But requiring a quotation to fit inside one chunk is only one measure. Two correctly retrieved adjacent chunks might jointly contain sufficient evidence.”

“Conversely, preserving a quotation verbatim does not guarantee that its interpretation, population and caveats are present. We need both source-preservation checks and evidence-sufficiency checks.”

**Adam — Engineer:**

“I’ll retain the current strict metric for comparability and add a separate assessment of whether the returned passages collectively support the answer, including its qualifications.”

“Structure-based 240 words stays the reference configuration. Semantic p90 remains a challenger. A semantic-plus-neighbor or parent-expansion variant is worth testing, but it will have to respect the same context budget.”

**Nora — Devil’s Advocate:**

“And don’t call these mutually exclusive technologies. Semantic splitting chooses boundaries. Hierarchical retrieval chooses the level of context returned. Contextual enrichment adds information to searchable chunks. They can be combined.”

“The contextual result also tests a small Qwen model with bounded excerpts. It does not settle contextual retrieval generally. [Anthropic’s published approach](https://www.anthropic.com/research/contextual-retrieval) uses document context to generate chunk-specific context; our local setup is a limited variant.”

**Dr. Lina — Expert:**

“A stronger model could improve that component, but could also generate more persuasive unsupported context. Preserve the distinction between generated search aids and original evidence. Evaluate the component changes separately so we know what produced any improvement.”

**Sam — Customer:**

“So the next milestone is an understandable answer with inspectable evidence—not another graph screenshot with more circles. Good. I should be able to see what supports a connection without learning Neo4j.”

**Adam — Engineer:**

“The next milestone will cover several disease areas, with backward-only answers, readable evidence labels and working source links. We’ll expand the corpus according to missing explanations rather than simply collecting more PDFs.”

“For evaluation, I propose 40 new questions split into 20 development questions and 20 reserved final-test questions. They should include direct contributors, multi-step paths, tables, contradictory findings and questions our corpus cannot answer. Expected evidence must be reviewed before scoring.”

**Nora — Devil’s Advocate:**

“That is a workable next stage. Keep the reserved questions out of configuration selection. And remember that 34 passing software tests establish particular implementation behaviors; they do not establish medical accuracy.”

**Dr. Lina — Expert:**

“The detailed PDF audit is still deferred at your request. We can plan around that, but final evidence acceptance must include checking the relevant source passages, especially tables, qualifiers and contradictions. The remaining uncertainty is explicit.”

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
