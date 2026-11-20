# Chunking method comparison

All 16 available PDFs (200 pages), using saved extraction and the existing 23 questions. The detailed visual PDF audit remains deferred. The same prepared source material, embedding model and query text are used across candidates.

The suite contains 14 questions with complete required quotations and 9 questions with required source elements and literal anchors. Every local paper is represented. These are development questions previously used during implementation. They are not a held-out clinical validation set.

## Models and comparison settings

- Embedding model or pinned local snapshot: `C:\Users\moham\.cache\huggingface\hub\models--sentence-transformers--all-MiniLM-L6-v2\snapshots\c9745ed1d9f207416be6d2e6f8de32d1f16199bf`.
- Context generator or pinned local snapshot: `C:\Users\moham\.cache\huggingface\hub\models--Qwen--Qwen2-0.5B-Instruct\snapshots\c540970f9e29518b1d8f06ab8b24cba66ad77b6d`.
- Context generation runtime: `llama.cpp b12521 Q8_0`.
- Device: cpu. Models can be changed in a fresh experiment directory.
- BM25, cosine vector search and equal-weight reciprocal rank fusion (RRF k=60, top 50 from each) were tested.
- Main metric: all required evidence in at most five returned source passages, with a 4,096-token budget. Token counts use the embedding tokenizer. Whole passages exceeding the remaining budget are skipped. Parent expansion is counted against the same budget. Each required quotation must be intact in one returned passage; fragments spread across passages do not pass this strict metric. The intact-quote column is a corpus coverage check, separate from retrieval success.
- Long chunks are encoded in non-overlapping windows within the encoder limit. Window embeddings are weighted by their content-token count, averaged and normalized. No passage tail is silently truncated. This pooling policy is itself a modeling choice.
- Generated prefixes affect retrieval only. Success is checked against the original source text, excluding those prefixes. Context generation receives no evaluation question or expected answer.

## Candidate definitions

- Page: one cleaned physical PDF page, including that page's table fragments.
- Structure 160/240/320/480/640: the existing section-aware, sentence-aware windows, about 20% overlap. Reviewed table continuations and linked captions stay together.
- Semantic p90/p95: adjacent sentence contexts (previous/current/next sentence) are embedded. Boundary rules protect parenthesized citations and common abbreviations; a single PDF line break alone is not a boundary. A boundary occurs above the section's 90th/95th distance percentile after at least 80 words. Prose has a 640-word ceiling and no overlap. Section and table boundaries remain respected. This is an explicit custom implementation of semantic splitting.
- Hierarchical: 160-word searchable children with approximately 32-word overlap inside the existing 640-word parents. The first retrieved child returns its whole parent, with parents deduplicated. Tables/captions remain intact. This is two-level parent retrieval, without auto-merging thresholds.
- Contextual metadata 320: the 320-word candidate with paper title, section and content-type prefix.
- Contextual LLM 320: the same chunks with a generated contextual sentence. Generation uses a 1600-token prompt ceiling, the title, section, bounded document-opening and section excerpts, and a target-passage excerpt. Maximum output is 72 tokens. This local bounded-context variant has different model and document-context conditions from Anthropic's published experiment.

## Results

| Method | Indexed units | Intact quotes in returned units | BM25 success /23 | Dense success /23 | Hybrid success /23 | Hybrid quote /14 | Hybrid layout /9 | Hybrid median tokens | Hybrid uncapped top-5 /23 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| page | 169 | 27/27 | 13 | 15 | 15 | 8 | 7 | 3996 | 18 |
| structure_160 | 960 | 25/27 | 14 | 13 | 16 | 9 | 7 | 896 | 16 |
| structure_240 | 780 | 27/27 | 15 | 14 | 17 | 10 | 7 | 1250 | 17 |
| structure_320 | 689 | 27/27 | 15 | 13 | 15 | 8 | 7 | 1553 | 15 |
| structure_480 | 624 | 27/27 | 15 | 15 | 15 | 8 | 7 | 1841 | 15 |
| structure_640 | 596 | 27/27 | 16 | 13 | 17 | 10 | 7 | 2039 | 17 |
| semantic_p90 | 799 | 25/27 | 16 | 17 | 18 | 11 | 7 | 1210 | 18 |
| semantic_p95 | 755 | 26/27 | 16 | 15 | 17 | 10 | 7 | 1359 | 17 |
| hierarchical_160_640 | 981 | 27/27 | 15 | 14 | 17 | 10 | 7 | 2069 | 17 |
| contextual_metadata_320 | 689 | 27/27 | 16 | 11 | 16 | 9 | 7 | 1461 | 16 |
| contextual_llm_320 | 689 | 27/27 | 13 | 14 | 16 | 9 | 7 | 1492 | 16 |

## Indexing cost

Token volume includes searchable prefixes and overlapping text. This measures indexed text, not embedding API charges, GPU memory or elapsed runtime. Hierarchical parent text is returned after retrieval; only children are embedded.

| Method | Indexed tokens |
|---|---:|
| page | 154,410 |
| structure_160 | 171,748 |
| structure_240 | 168,861 |
| structure_320 | 164,381 |
| structure_480 | 160,903 |
| structure_640 | 157,607 |
| semantic_p90 | 154,410 |
| semantic_p95 | 154,410 |
| hierarchical_160_640 | 175,213 |
| contextual_metadata_320 | 187,810 |
| contextual_llm_320 | 186,991 |

The generated-context candidate required 689 unique passage contexts. Empty outputs: 0. Outputs longer than the requested 45 words: 68. The 45-word instruction is a soft limit; generation has a hard 72-token ceiling. A small output sample included generic descriptions, copied text and an unfinished sentence. These prefixes were retained for the benchmark. Generated context has not undergone clinical review and is used only as a retrieval aid. This is a limitation of this local generation setup, not a conclusion about what a stronger context model could achieve.

## Per-question hybrid results

| Question | page | structure_160 | structure_240 | structure_320 | structure_480 | structure_640 | semantic_p90 | semantic_p95 | hierarchical_160_640 | contextual_metadata_320 | contextual_llm_320 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| What could connect atherosclerosis and COPD? | miss | miss | miss | miss | miss | 5 | 2 | 3 | miss | 4 | 4 |
| How could obesity contribute to type 2 diabetes? | miss | 3 | 2 | 1 | 2 | 2 | 1 | 1 | 2 | 1 | 2 |
| How might body fat influence breast cancer risk? | 1 | 2 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| What evidence links dyspepsia and gallstones? | 1 | 1 | 1 | 1 | 2 | 2 | 1 | 2 | 1 | 1 | 1 |
| What could connect fatty liver disease and infections? | 4 | 5 | 3 | miss | miss | 4 | 4 | miss | 5 | miss | miss |
| Where does chronic kidney disease appear in disease trajectories? | 5 | miss | miss | miss | miss | miss | miss | miss | miss | miss | miss |
| What happens to cardiovascular events when blood pressure is lowered? | 1 | miss | 5 | 4 | 4 | 4 | 4 | 5 | 5 | 3 | miss |
| Why is a diagnosis appearing earlier in the registry insufficient to infer a cause? | miss | miss | miss | miss | miss | miss | miss | miss | miss | miss | miss |
| What evidence supports and what could confound the hepatitis C and COPD link? | 1 | 3 | 3 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 2 |
| How might higher body weight contribute to carpal tunnel symptoms? | miss | 1 | 1 | 1 | 1 | 4 | 1 | 2 | 1 | 1 | 1 |
| Which missing measurements limited the analysis of obesity over follow-up? | 1 | 3 | 1 | 1 | 2 | 1 | 3 | 1 | 3 | 1 | 1 |
| How can broad disease categories affect comparisons in the CHARLS study? | miss | 1 | 1 | miss | miss | miss | 1 | 1 | 1 | 4 | 5 |
| How were age at diagnosis and baseline illness recorded in UK Biobank? | 3 | 3 | 5 | 4 | 4 | 4 | 3 | 3 | 3 | miss | 4 |
| Which shared conditions could explain cardiovascular disease in fatty liver patients? | miss | miss | miss | miss | miss | miss | miss | miss | miss | miss | miss |
| Which large disease trajectory study used 6.2 million Danish patients? | miss | miss | miss | miss | miss | miss | miss | miss | miss | miss | miss |
| What was the median time from arthritis to hypertension in the top CHARLS trajectory? | 2 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| How does trajectory analysis group patients and examine changes in health? | 2 | 1 | 1 | 2 | 1 | 1 | 1 | 2 | 1 | 2 | 2 |
| How can electronic healthcare records help identify risk factors and stratify patients? | 3 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| How many directional diagnosis pairs were in the Danish Disease Trajectory Browser? | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 2 | 2 |
| What were the female and male average path lengths in the multilayer comorbidity network? | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| How many multimorbidity patterns described the population in the cardiovascular mortality study? | 1 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 4 | 1 |
| What was the placebo group size and the canakinumab dose group size in the trial? | miss | miss | miss | miss | miss | miss | miss | miss | miss | miss | miss |
| What precision and recall did the causal LASSO of disjunctive cause method achieve? | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |

## Runtime and reproducibility

The saved context-generation elapsed timer includes long interruptions while the laptop was inactive. It is unsuitable for comparing inference speed or estimating runtime on another machine. The run uses local models and a local inference server. No external inference API was called.
Machine-readable inputs, model configuration, per-question results and generated contexts are in `C:/Users/moham/Desktop/PFA Disease Knowledge Graph/.local/chunking_comparison`.

Run stages with the same directory using `python src/retrieval/compare_chunking_methods.py --stage prepare|contexts|evaluate`. For another machine, provide `--embedding-model`, `--context-model`, `--device`, `--context-prompt-tokens` and a fresh `--directory`. The original PDFs, saved extraction and source correction file must also be available.

Example for a fresh experiment on a CUDA host (replace the model IDs):

```powershell
python src/retrieval/compare_chunking_methods.py --stage prepare --directory .local/comparison_gpu --embedding-model "EMBEDDING_MODEL_ID" --context-model "CONTEXT_MODEL_ID" --device cuda --context-prompt-tokens 4096
python src/retrieval/compare_chunking_methods.py --stage contexts --directory .local/comparison_gpu --context-batch-size 1
python src/retrieval/compare_chunking_methods.py --stage evaluate --directory .local/comparison_gpu
```

Model settings are saved during prepare and reused by subsequent stages. Optional benchmark dependencies are pinned in requirements-experiments.txt; exact local versions are recorded in config.json. CUDA support depends on the host's PyTorch installation. The encoder currently implements symmetric sentence embeddings. Models requiring query/document instructions, different pooling or specialized loaders need an adapter before a fair comparison. Increasing the prompt ceiling increases the bounded excerpts; it does not automatically supply the entire paper.

## Interpretation limits

The largest success count identifies a candidate under this exact model, question set and budget. A one-question difference is 4.35 percentage points here. Ranking may change with another embedding model, a more capable context generator, longer document context or new questions. Retrieval success does not establish clinical correctness or causal validity.

Method references: [LlamaIndex semantic and hierarchical parser documentation](https://developers.llamaindex.ai/python/framework/module_guides/loading/node_parsers/modules/) and [Anthropic Contextual Retrieval](https://www.anthropic.com/research/contextual-retrieval).
