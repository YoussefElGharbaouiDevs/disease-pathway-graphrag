# Structured paper retrieval benchmark

18 November 2026. All 16 local papers compete for every query. SQLite FTS5 BM25 uses the same query tokenizer, with no supplied diagnosis name, source filter, graph filter, embedding model or reranker. Prose windows prefer sentence boundaries, use approximately 20% overlap and respect detected sections. Linked table continuations and captions are kept intact at every size. The size is measured in whitespace-delimited words.

The first 14 prompts reuse the previous known quotations. Nine additional prompts test designated elements and literal anchors, including tables. They were fixed before the comparison. The combined suite has expected evidence across all 16 sources. It is a development evaluation. Clinician-authored held-out questions remain to be collected.

| Prose size | Chunks | Intact known quotes | Full quote evidence @5 | Layout evidence @5 | Median top-five words for quotation prompts |
|---|---:|---:|---:|---:|---:|
| 160 | 977 | 25/27 | 7/14 | 7/9 | 620.5 |
| 240 | 797 | 27/27 | 8/14 | 7/9 | 853 |
| 320 | 706 | 27/27 | 8/14 | 7/9 | 997.5 |
| 480 | 641 | 27/27 | 8/14 | 7/9 | 1175 |
| 640 | 613 | 27/27 | 9/14 | 7/9 | 1351 |

Ranks below identify where all designated evidence has arrived. A miss can occur even if another relevant passage is returned. Quote matching removes formatting, whitespace and punctuation, then requires the complete alphanumeric sequence. Layout prompts require the designated element and all named anchors. This checks retrieval of the source content. It does not measure a generated answer's correctness.

| Prompt | Required evidence | 160 | 240 | 320 | 480 | 640 |
|---|---|---:|---:|---:|---:|---:|
| What could connect atherosclerosis and COPD? | C002 | miss | miss | 5 | 5 | 4 |
| How could obesity contribute to type 2 diabetes? | C011 | miss | 4 | miss | 5 | 5 |
| How might body fat influence breast cancer risk? | C015 | 2 | 1 | 1 | 1 | 1 |
| What evidence links dyspepsia and gallstones? | C019 | 1 | 1 | 1 | 2 | 2 |
| What could connect fatty liver disease and infections? | C022 | 3 | 4 | miss | 5 | 3 |
| Where does chronic kidney disease appear in disease trajectories? | C026 | miss | miss | miss | miss | miss |
| What happens to cardiovascular events when blood pressure is lowered? | C024 | 3 | 3 | 2 | 4 | 2 |
| Why is a diagnosis appearing earlier in the registry insufficient to infer a cause? | C001 | miss | miss | miss | miss | miss |
| What evidence supports and what could confound the hepatitis C and COPD link? | C006, C007 | miss | miss | 2 | 2 | 2 |
| How might higher body weight contribute to carpal tunnel symptoms? | C017 | 1 | 2 | 3 | 3 | 4 |
| Which missing measurements limited the analysis of obesity over follow-up? | C013 | miss | miss | 3 | miss | 1 |
| How can broad disease categories affect comparisons in the CHARLS study? | C025 | 2 | 1 | 2 | miss | miss |
| How were age at diagnosis and baseline illness recorded in UK Biobank? | C027 | 4 | 5 | miss | miss | miss |
| Which shared conditions could explain cardiovascular disease in fatty liver patients? | C021 | miss | miss | miss | miss | miss |
| Which large disease trajectory study used 6.2 million Danish patients? | S001:p5.b4 | miss | miss | miss | miss | miss |
| What was the median time from arthritis to hypertension in the top CHARLS trajectory? | S002:p8.b5 | 1 | 1 | 1 | 1 | 1 |
| How does trajectory analysis group patients and examine changes in health? | S003:p1.b15 | 1 | 2 | 4 | 2 | 2 |
| How can electronic healthcare records help identify risk factors and stratify patients? | S005:p1.b21 | 1 | 1 | 1 | 1 | 1 |
| How many directional diagnosis pairs were in the Danish Disease Trajectory Browser? | S007:p3.b5 | 1 | 1 | 1 | 1 | 1 |
| What were the female and male average path lengths in the multilayer comorbidity network? | S008:p4.b5 | 1 | 1 | 1 | 1 | 1 |
| How many multimorbidity patterns described the population in the cardiovascular mortality study? | S009:p1.b10 | 1 | 1 | 1 | 1 | 1 |
| What was the placebo group size and the canakinumab dose group size in the trial? | S016:p4.b4 | miss | miss | miss | miss | miss |
| What precision and recall did the causal LASSO of disjunctive cause method achieve? | S018:p12.b5 | 1 | 1 | 1 | 1 | 1 |
