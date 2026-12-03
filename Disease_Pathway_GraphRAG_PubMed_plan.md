# Disease Pathway GraphRAG — PubMed plan

Nov 28, 2026

## Goal

The system reads a large body of PubMed literature for a few chosen diseases, stores what it learns as a graph of causes, and shows many paths leading to each disease, every link backed by the papers that state it.

This answers the supervisor's request: not a retrieval project over one registry table, but a system that has read enough to explain the causes of a disease, like a person who read every book on climate change and can then list its industrial, human and other causes. The model does the reading; the graph is its memory, which is the only form of knowledge that can be shown as nodes and paths with sources.

## Decisions already made

| Decision | Choice | Why |
| --- | --- | --- |
| Cost | Free tools only | No budget; free tiers cover a few diseases |
| Source of knowledge | PubMed, fetched through its API | The supervisor's request; free, about 36 million abstracts |
| Scope | A few diseases, covered deeply | A rich graph for 5–6 diseases beats a thin one for 681 |
| Reading | A large model extracts relations from abstracts; fine-tuning a small model is optional, later | Works from day one; no training data needed first |
| Quality | Fully automatic links, labelled with how many papers support them | No one can review thousands of links by hand |
| Accuracy number | A hand check of a random sample of about 100 links | Examiners will ask how accurate the extraction is |
| Jensen registry | Kept as a check, not as the source | Agreement between literature and 6.2 million patients is a strong result |
| Speed in the app | Papers are read in advance, in batches | Users never wait for the reading |

Proposed diseases, to confirm: COPD, type 2 diabetes, chronic ischaemic heart disease, stroke, breast cancer, heart failure. They continue the current featured set, so the old and new results can be compared.

## How it works

Reading happens once, in advance; answering a question takes seconds.

**In advance (batch, per disease):**

1. Fetch: search PubMed for the disease and download a few hundred abstracts with their identifiers (PMID).
2. Baseline: download the relations NCBI's PubTator already extracted for genes, chemicals and diseases.
3. Read: a large model extracts each cause relation from each abstract: what, how (increases risk, associated with, proposed mechanism, protective), towards which disease, and the exact sentence.
4. Check by code: the sentence must appear in the abstract; names are matched to graph nodes; duplicates merge into one link that counts its papers.
5. Store: the links go into the graph with their supporting papers, study types and a confidence level.

**When a user asks in the chat:**

| Step | What happens | Time |
| --- | --- | --- |
| Understand the question | Rules match the disease name, symptoms and red flags | Instant |
| Show the causes | The graph returns every path leading to the disease, with paper counts | Under 1 second |
| Explain | The model writes a short explanation citing the PubMed papers, checked by code | About 5–10 seconds |
| Disease not prepared | An honest message that it is not covered yet | Instant |

## Phases

Seven phases, each ending at a gate; phase 3 is the core, and phase 7 is optional.

1. **Setup.** Pick the diseases, get a free NCBI key, define the relation types to extract. Hand-label about 20 abstracts as a fixed test set for the reader.
   *Done when:* the test set and the relation list are agreed.
2. **Fetch.** Search PubMed per disease; store a few hundred abstracts with their PMIDs. Download PubTator's existing relations for the same diseases.
   *Done when:* abstracts and baseline are stored for every chosen disease.
3. **Read (the core).** A large model extracts cause relations with the exact sentence; code checks each one. Names are matched to graph nodes; unmatched names are logged, never guessed.
   *Done when:* the reader's accuracy on the test set is measured and accepted.
4. **Build the graph.** Merge duplicates into links that count distinct papers, with study type and confidence. Compare the links with Jensen's registry pairs and with PubTator's relations.
   *Done when:* the graph is loaded and the agreement scores are computed.
5. **App.** Explorer and chat read the new links; explanations cite PubMed identifiers. Diseases that were not prepared get an honest "not covered yet" message.
   *Done when:* the demo questions are answered in seconds.
6. **Validate.** Hand-check a random sample of about 100 links for type, direction and support. Report the accuracy, the Jensen agreement and the PubTator agreement.
   *Done when:* the accuracy number is in the report.
7. **Optional: fine-tune a small model.** Train a small model on the checked examples, free on Colab or Kaggle. Compare it with the large model on the same test set.
   *Done when:* the comparison table is in the report, or the phase is skipped by decision.

Dates follow once the defense deadline is known; phases 2 and 3 are limited by the free reading quota (about 1,200 abstracts a day across both providers).

## What carries over and what changes

Most of the current system stays; what changes is where the knowledge comes from and how links are reviewed.

| Part | Today | In the new plan |
| --- | --- | --- |
| Source of causes | 16 PDFs chosen by hand, 27 hand-written claims | Hundreds of PubMed abstracts per disease, read by a model |
| Graph | Jensen pairs plus 15 reviewed links | Thousands of extracted links with paper counts; Jensen kept as a comparison layer |
| Link review | Each link reviewed by the author | Automatic, labelled as such, with a sampled accuracy check |
| Link types | Associated with, proposed mechanism, shared cause, trial result | Kept, plus protective factor; still never called proven causes |
| Explorer and chat | Built | Kept; they read the new links |
| Cited explanations and their checks | Built | Kept; citations become PubMed identifiers |
| Symptom table and red flags | Built | Kept unchanged |
| Retrieval index and evaluation | Locked configuration, 13/16 | Kept for the current corpus; a new evaluation is needed for the PubMed graph |

## Free tools and quotas

Everything fits in free tiers for 5–6 diseases at a few hundred abstracts each.

| Tool | Role | Free limit | Enough for |
| --- | --- | --- | --- |
| PubMed E-utilities | Search and download abstracts | 3 requests per second, 10 with a free NCBI key ([source](https://support.nlm.nih.gov/knowledgebase/article/KA-05317/en-us)) | Thousands of abstracts in minutes |
| PubTator 3 | Ready-made gene, chemical and disease relations | Free API and bulk download ([source](https://arxiv.org/pdf/2401.11048)) | Baseline and comparison |
| Groq (gpt-oss-120b) | Reading abstracts, explanations | Sample limits: 1,000 requests and 200,000 tokens a day ([source](https://benchlm.ai/md/free-tier/groq.md)) | About 200 abstracts a day |
| Cerebras | Bulk reading | About 1 million tokens a day on Llama 3.3 70B ([source](https://openrouter.ai/blog/tutorials/free-llm-apis-compared/)) | About 1,000 abstracts a day |
| Ollama, local Qwen | Fallback reader | Unlimited, slow on CPU | Small tests only |
| Google Colab or Kaggle | Optional fine-tuning of a small model | Free GPU time; quotas to confirm | A few hundred training examples |

Together AI and DigitalOcean, suggested by the supervisor, show no free credits on their home pages; the free route replaces them unless the school has credits.

## Risks

The hardest part is matching names, not reading.

| Risk | Handling |
| --- | --- |
| The same cause written many ways ("cigarette smoking", "tobacco use", "smokers") | Map names to one node with a synonym list and PubTator or MeSH identifiers; unmatched names are logged, never guessed |
| The model invents or overstates a relation | The exact sentence must appear in the abstract, or the link is dropped; types stay "associated with" or "proposed", never "causes" as fact |
| Abstracts report associations, not causes | Each link shows its type and study design; the sampled check measures how often the type is wrong |
| Free quotas run out mid-batch | Batches resume where they stopped; two providers share the load |
| One paper repeated across many links inflates confidence | Count distinct papers per link, not sentences |
| A disease has too few good abstracts | Filter by study type and recency, and say in the app when coverage is thin |
| Backward-only rule broken (effects shown as causes) | Keep the current checks: a link must end at the selected disease |

## Adding a disease later

A new disease is a new data entry and one repeatable run, not new code: about one day of waiting and 1–2 hours of work.

1. Declare it: name, ICD-10 code and its PubMed search (MeSH term plus words such as risk factors, etiology, cohort). About 5 minutes.
2. Fetch: the same download step collects its abstracts. Minutes.
3. Read: the same batch reader extracts its relations and resumes if a quota runs out. Under half a day on free quotas.
4. Match names: the run lists the cause names it could not match; the right ones are added to the synonym list. About an hour, the only real manual work.
5. Merge: links that already exist gain supporting papers; new links are added; nothing is overwritten.
6. Spot-check: about 20 random links of the new disease, added to the overall accuracy figures. About 30 minutes.
7. Publish: the explorer and the chat suggestions pick it up through the same coverage rule as today's featured diagnoses.

Design rule from the start: nothing is hard-coded for the first six diseases. Search terms, synonyms and codes live in data. With the optional fine-tuned small model (phase 7), step 3 no longer depends on a daily quota.

## Open questions for the supervisor

- [ ] Are these six diseases the right ones, or does she prefer one area (respiratory or cardiometabolic)?
- [ ] Is fine-tuning required, or is reading with a large model plus an optional fine-tuned small model enough?
- [ ] Is a fully automatic graph acceptable if every link shows its paper count and the sampled accuracy is reported?
- [ ] Does the school have credits on Together AI or DigitalOcean, or should everything stay on free tiers?
- [ ] Abstracts only, or full texts where PubMed Central has them?
- [ ] What is the deadline for the defense, so the phases can be dated?
