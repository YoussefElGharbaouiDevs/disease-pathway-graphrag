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
