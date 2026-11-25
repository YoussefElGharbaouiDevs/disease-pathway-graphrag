# Step 5a — Constrained, cited explanations

Implemented 24 November 2026. Status: **built, tested offline, and run live on Groq (`openai/gpt-oss-120b`); prompt v4 passed a sentence-by-sentence review for COPD.** Scope: an explanation for a *selected diagnosis*. Free-text symptom input and clarification (product decisions §2–3) are step 5b.

## How it works

1. The answer path builds the usual packet: backward Jensen paths, reviewed claims and limitations, coverage, and unreviewed candidate passages from the locked retriever.
2. The packet becomes a list of **evidence items**, each with an id and a relation label: `P` paths ("recorded before … not a cause"), claim ids such as `C002` with their type (association, proposed mechanism, conflicting findings, trial result, limitation), `G1` coverage gaps, and `U` unreviewed search results. Nothing else reaches the model.
3. The model (Groq by default, OpenAI-compatible, temperature 0, JSON output) writes short sentences in fixed sections, each citing item ids.
4. **Code checks every sentence**: it must cite existing ids; each section must cite the matching evidence type (mechanisms cite proposed mechanisms, and so on); unreviewed passages may appear only in their own labelled section; and it refuses wording that addresses the reader, gives a percentage risk, predicts the future, overstates certainty or uses causal language without negation. A limitations sentence and a gaps sentence are required.
5. Failed checks go back to the model once. If it fails again, or the provider is unavailable, **no generated text is shown** and the page falls back to the reviewed evidence.
6. The medical disclaimer is added by code to every explanation, generated or not. Generated text is never stored as evidence.

## Use

```powershell
# .env (never committed)
LLM_PROVIDER=groq
GROQ_API_KEY=...

.\.venv\Scripts\python.exe src/generation/llm_client.py --models          # check the key and list models
.\.venv\Scripts\python.exe app/explorer.py                               # "Generate a cited explanation" button
.\.venv\Scripts\python.exe src/retrieval/answer.py "What could contribute to COPD?" --profile local --explain
```

The model is `openai/gpt-oss-120b` unless `LLM_MODEL` is set. Each explanation records the provider, model, prompt version and prompt hash.

## Limits

- The checks are pattern-based. They catch the forbidden wordings listed above, but not every unsupported paraphrase, so a citation proves which evidence a sentence used, not that the sentence is a faithful summary of it. The product questions and a human reading of answers (step 6) are needed for that.
- Free-tier rate limits and model availability can change. The model id is pinned in the output, and a change of model is a new configuration.
- Prompts contain paper passages and the selected diagnosis only, never patient data.

## First live run (24 November 2026, COPD, prompt v1)

Gemini's free Flash models returned 503 (overloaded) and older ones are closed to new accounts, so Groq became the provider. The COPD explanation passed every check on the second attempt, in about 6 seconds. Reading each sentence against its cited evidence: path counts and relative risks were exact and worded as "recorded before"; contributors, both proposed mechanisms, the hepatitis C conflict and the limitations were faithful and kept their hedges; no unreviewed passage was used. Two sentences were weaker than their evidence: the overview added detail not in the evidence ("first diagnosis", a study aimed at COPD), and the gap sentence dropped "missing evidence is not evidence against a relationship". The automatic checks cannot catch such paraphrase drift; human reading of answers remains part of step 6.

The run log showed the first attempt stopped at the 1,500-token limit after 1,053 hidden reasoning tokens, which cut off the gaps sentence. Fixes (prompt v2): a 6,000-token budget, truncated answers are now reported as errors instead of being checked, the prompt requires the gap sentence to keep G1's facts and forbids adding study details, and unreviewed passages are labelled as possibly describing conditions after FINAL, which must not be mentioned. The locked retriever code was not changed; the "locked configuration" label is applied at display time.

## Second live run and prompt v3 (24 November 2026)

With prompt v2 the gap sentence was fixed, but two path sentences failed review. One restated a claim from an unreviewed passage ("many diagnoses converge on COPD"): the checks had rejected it with its unreviewed citation, and the model then re-cited it to the registry paths, which do not say that. The other said conditions "can be part of the disease pathway leading to COPD", a causal implication that the word list did not cover. The overview again added "first diagnosis".

Prompt v3 removes the opportunity rather than adding wording rules alone:

- **Paths are written by code**, with exact numbers and fixed wording ("a temporal association, not a cause"); the model may not write that section.
- **Grounding check**: content words of each generated sentence must appear in the evidence it cites, apart from neutral framing words and the selected diagnosis's names; at most 2 unsupported words, or 25% of the sentence's content words, are tolerated.
- "Lead(s) to", "result in" and "trigger" are refused as wording that implies one condition produces another.

Replaying the v2 output through the v3 checks rejects both bad path sentences and accepts all seven faithful sentences. Single-word drift within the tolerance (the overview's "first") still passes: the checks bound how far a sentence can stray from its evidence but do not prove faithfulness, so human reading of answers stays in step 6.

## Third live run and prompt v4 (24 November 2026)

With v3 every reviewed-evidence sentence was faithful: exact relative risks, code-written paths, hedged contributors and mechanisms, the conflict, all limitations, and a gap sentence keeping "missing evidence is not evidence against a relationship". The remaining failure was in the unreviewed-leads section: summarizing an unreviewed Jensen passage brought in conditions *after* COPD (respiratory failure, pneumonia, septicaemia), breaking the backward-only rule, and another summary drifted to treatment. Grounding could not catch this, because the words were in the passage.

Prompt v4 therefore **gives the model reviewed evidence and coverage facts only**. Unreviewed passages stay on the page, raw and labelled, but are no longer summarized. Two further checks reject wording about what follows the selected diagnosis (proceeding, subsequent, progression, outcome, mortality, death) and evidence ids written into sentence text. Replaying the v3 output: all ten reviewed-evidence sentences pass and the three unreviewed summaries are rejected.

## Fourth live run, prompt v4 (24 November 2026)

Passed all checks on the first attempt in about 4 seconds, with a third fewer prompt tokens than v3. Sentence-by-sentence review against the cited evidence: the overview, code-written paths, both contributors, both proposed mechanisms (kept as proposals), the hepatitis C conflict, both limitations and the gap sentence were faithful; nothing after COPD, no unreviewed content and no personal or causal wording appeared. One run on one diagnosis is not an evaluation: the product questions (step 6) test the remaining diagnoses and behaviours.

## Composed paths, prompt v5 (24 November 2026)

At depth 2 the explorer showed a path assembled from two registry pairs (diabetes → atherosclerosis → COPD). The code-written path sentence omitted the warning that such a chain was not observed in the same patients (a bug in step 5a), and the generated overview called it "a sequence". The path sentence now states that each step is a separate pair and the chain was not observed as one sequence, and any generated sentence citing a composed path is rejected if it calls it a sequence, trajectory or chain, or says one condition was followed by another.

## Retries and section rules, prompt v6 (24 November 2026)

A depth-2 COPD run in the explorer fell back after both attempts. A CLI rerun recorded why the first attempt failed: the overview called the composed path a sequence, and three contributors sentences retold registry paths and cited path items instead of contributing factors. The checks were right; the model was failing the first attempt too often. v6 states which evidence kinds each section may cite, refuses path citations outside the overview with an explicit error, treats "together with", "along with", "combined with" and "in turn" as sequence wording for composed paths, normalises Unicode hyphens before checking, and allows three attempts instead of two (the final attempt must still pass every check). Replaying the passing v5 output through v6 rejects its overview ("diabetes together with atherosclerosis"), which implied the two conditions were in the same patients.

## Composed paths are not cited by the model, prompt v7 (24 November 2026)

A v6 explorer run passed but its overview said "Non-insulin-dependent diabetes mellitus was recorded before COPD", citing the composed path diabetes → atherosclerosis → COPD. That path only shows diabetes before atherosclerosis and atherosclerosis before COPD as separate pairs; it does not show diabetes before COPD. The overview also had three path sentences although the prompt allows one. The model may no longer cite a composed path at all (only the code-written path sentence describes it), and code now rejects more than one sentence citing registry paths. 

## The coverage gap is stated by code, prompt v8 (24 November 2026)

The first v7 run passed with a correct one-sentence overview (no composed path), but its gaps sentence replaced G1's fact that two displayed connections have no reviewed explanation with "leaving many potential studies unexamined". This was the third consecutive run to misstate G1 (earlier: "many registry connections" for two, and "only sixteen" papers). G1 is a fixed fact computed by the application, so there is nothing for the model to explain: the gaps section is now written by code from G1 verbatim, like the paths section, and a model-written gaps sentence is rejected. The design rule this confirms: anything that is a computed project fact (paths, counts, coverage) is written by code; the model only rewrites reviewed paper claims, and its wording there remains a step 6 review item.

## The model no longer sees the coverage gap, prompt v9 (24 November 2026)

The first v8 run showed G1 correctly in the code-written gaps section, but the model moved its paraphrase into limitations ("only 16 indexed papers, leaving many studies unexamined", citing G1), which limitations were still allowed to cite. G1 is now withheld from the model entirely, citing it is rejected, and limitations must cite a paper limitation. The lesson: forbidding a section is not enough when the same fact can be cited elsewhere; a computed fact the model must not restate should not be given to the model at all.

## First batch run and prompt v10 (24 November 2026)

The step 6 runner (`src/evaluation/run_explanations.py`) ran v9 on the seven featured diagnoses (chosen in code by reviewed explanatory claims: I25, J44, I63, C50, E11, I50, K76) at depths 1-3. Of 17 completed runs, 11 were generated (4 on the first attempt) and 6 fell back; 4 hit Groq's free daily token limit and did not complete. The failed checks: 28 "evidence id in the text", 9 "too many path sentences", 6 "cites a composed path", 2 ungrounded words. The first was a bug in the check: the pattern for evidence ids also matched ICD codes, so "Malignant neoplasm of breast (C50)" was refused and every C50 run fell back. The next two came from the model writing the overview.

v10: the id check flags only ids that exist in the run's evidence; the overview is written by code from the last pair of each displayed path (a composed path contributes only its real final pair); registry paths are no longer sent to the model, which now writes only the paper-claim sections; each attempt's raw reply is saved for audit. The v9 batch results are kept but not reviewed, because v10 changes which sentences the model writes. The runner refuses to resume across prompt versions.

## Step 6 batch, prompt v10 (25 November 2026)

Run `20261125T121412Z`: 21 of 21 runs generated, all on the first attempt, no provider errors (v9: 11 of 17). The checks passing shows nothing forbidden got through, not that every sentence is faithful, so all 120 model-written sentences (75 distinct) were pre-checked against their cited evidence (`review_prechecked.csv`, not committed):

- 111 faithful.
- 3 with drift that no check catches: "rather than a causal relationship" where the evidence only says causation was not demonstrated (C002); an added inference "indicating a link to vascular disease risk" (C014); "co-occurrence" (C008, meaning kept).
- 6 not acceptable, all in K76 runs: claims C021 and C022 list K76 as both source and target, so the K76 explanation described what fatty liver leads to (cardiovascular disease, infection), which breaks the backward-only rule. The sentences were faithful; the claim metadata was wrong.

Fix: claim selection (`answer.select_claims`) and the featured ranking never use a claim that starts from the selected diagnosis. K76 therefore has no explanatory claims and leaves the featured row; a minimum of two reviewed explanatory claims is now required to be featured, so the row shows six diagnoses (I25, J44, I63, C50, E11, I50). The human review of the remaining sentences is the author's step 6 task.
