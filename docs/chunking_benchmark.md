# Retrieval chunk benchmark

17 November 2026. Run from the project root with `python src/retrieval/benchmark_chunks.py`. The experiment builds temporary in-memory indexes from the existing normalized text. It makes no changes to Neo4j or the PDFs.

## What we measured

All 14 indexed PDFs (165 pages) competed for each query. Seven prompts came from the previous page audit. Seven additional prompts cover study limitations, confounding and mechanisms. The 14 prompts and required quote IDs were fixed before scoring. Their supporting quotations come from eight papers. This is a development benchmark built from existing reviewed annotations. It has no independently authored held-out questions.

Each strategy uses the same SQLite FTS5 BM25 ranker, project query tokenizer and top-five cutoff. Only the passage boundaries change. The benchmark searches body text directly without a graph filter, extra disease names, reranking or embeddings. The earlier seven-question pilot used Neo4j full-text search. Sizes are whitespace-delimited words. Fixed windows use the stated overlap. Sentence-aware windows prefer nearby punctuation for their start and end, with a hard size ceiling. This heuristic does not identify paragraphs, captions or sections. All chunks stay inside their original PDF page.

- **Intact quotes in index** counts how many of all 27 checked quotations can be recovered in full from at least one individual chunk, before retrieval.
- **Gold page @5** counts questions with the expected supporting page represented in the first five hits. A hit elsewhere on that page can satisfy this measure.
- **All gold quotes @1 / @5** counts questions for which every required quotation is present in full in the first one or five hits. For the hepatitis C prompt this requires both the proposed explanation and its conflicting evidence. Separate hits may supply the two passages.
- **Median words in top 5** measures how much retrieved text would be passed along if all five raw hits were used. It includes overlap. The per-question table gives the rank at which all required evidence has arrived.

## Results

| Chunk / overlap (words) | Chunks | Intact quotes in index | Gold page @5 | All gold quotes @1 | All gold quotes @5 | Median words in top 5 |
|---|---:|---:|---:|---:|---:|---:|
| Page | 165 | 27/27 | 7 | 2 | 7 | 3757.5 |
| 80 / 16 | 1761 | 16/27 | 6 | 2 | 4 | 400 |
| 160 / 32 | 897 | 25/27 | 7 | 2 | 6 | 800 |
| 320 / 64 | 475 | 27/27 | 7 | 3 | 7 | 1505.5 |
| 480 / 96 | 327 | 27/27 | 7 | 2 | 6 | 2110.5 |
| 160 / 0 | 772 | 19/27 | 6 | 1 | 3 | 800 |
| 320 / 0 | 426 | 26/27 | 7 | 4 | 7 | 1513 |
| 160 / 32 sentence | 963 | 26/27 | 5 | 3 | 5 | 742 |
| 320 / 64 sentence | 489 | 27/27 | 7 | 3 | 7 | 1404 |

| Prompt | Required claim(s) | Page | 80 / 16 | 160 / 32 | 320 / 64 | 480 / 96 | 160 / 0 | 320 / 0 | 160 / 32 sentence | 320 / 64 sentence |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| What could connect atherosclerosis and COPD? | C002 | miss | miss | miss | miss | miss | miss | miss | miss | miss |
| How could obesity contribute to type 2 diabetes? | C011 | miss | miss | miss | miss | miss | miss | miss | miss | miss |
| How might body fat influence breast cancer risk? | C015 | 1 | miss | miss | 1 | 2 | 1 | 1 | 1 | 1 |
| What evidence links dyspepsia and gallstones? | C019 | 3 | 3 | 2 | 2 | 2 | 3 | 1 | 2 | 2 |
| What could connect fatty liver disease and infections? | C022 | 4 | miss | 5 | miss | miss | miss | miss | miss | miss |
| Where does chronic kidney disease appear in disease trajectories? | C026 | miss | miss | miss | miss | miss | miss | miss | miss | miss |
| What happens to cardiovascular events when blood pressure is lowered? | C024 | 3 | 2 | 3 | 4 | 5 | 3 | 4 | 5 | 4 |
| Why is a diagnosis appearing earlier in the registry insufficient to infer a cause? | C001 | miss | miss | miss | miss | miss | miss | miss | miss | miss |
| What evidence supports and what could confound the hepatitis C and COPD link? | C006, C007 | 2 | miss | miss | 2 | 2 | miss | 2 | miss | 2 |
| How might higher body weight contribute to carpal tunnel symptoms? | C017 | 2 | 1 | 1 | 1 | 1 | miss | 1 | 1 | 1 |
| Which missing measurements limited the analysis of obesity over follow-up? | C013 | miss | miss | miss | 4 | miss | miss | 2 | miss | 3 |
| How can broad disease categories affect comparisons in the CHARLS study? | C025 | 1 | 1 | 1 | 1 | 1 | miss | 1 | 1 | 1 |
| How were age at diagnosis and baseline illness recorded in UK Biobank? | C027 | miss | miss | 5 | miss | miss | miss | miss | miss | miss |
| Which shared conditions could explain cardiovascular disease in fatty liver patients? | C021 | miss | miss | miss | miss | miss | miss | miss | miss | miss |

## Interpretation

The 320-word sentence-aware candidate with about 64 words of overlap matches the page baseline on complete evidence in the top five (7/14) at about 63% fewer median words. It retains all 27 known quotes. The 320-word fixed windows with 64 words of overlap also retain all 27 and score 7/14. Short fixed windows (80/16) lose 11 whole quotes at indexing time. The 320-word fixed windows with zero overlap have the strongest top-one score but split one of the 27 quotes. No strategy recovers the required evidence for the obesity-to-diabetes or chronic-kidney-disease prompts. The 320-word sentence-aware candidate gains the obesity study limitation and loses the fatty-liver/infection quote relative to pages.

Use 320/64 sentence-aware as a candidate for the next comparison. Keep the PDF page and character offsets for citation. Half the questions still miss the designated evidence and some other passages could also be relevant. Evaluate unseen questions and explicit table, caption and bibliography cases after structural extraction, then repeat with the intended embedding or hybrid retriever before adopting a production size.

## What the original extraction did with document structure

The PDF extractor reads the text layer of each physical page, normalizes whitespace and joins some hyphenated line breaks. The normalized page and its source hash support exact quote offsets. It does not persist coordinates, row/column cells, figure objects, caption links or bibliography boundaries.

- Jensen (S006), physical page 3: Figure 1, its legend, caption, Table 1 and its footnote are on a single page. The current index contains searchable caption text. The table's two column headers, two row labels and four counts become a flat sequence. The printed threshold contains a less-than sign and a negative exponent; those symbols are unreliable in the flattened text. A numerical search hit needs the original table for verification.
- Jensen, physical page 9: the References heading and first bibliography entry appear in the same indexed text as the preceding body. Titles can match a disease query even when the paper only cites an earlier study. The ingestion process does not resolve these entries or mark the cited publication as independently reviewed evidence.
- The Jensen Excel supplements use a separate row-based extraction. It preserves 4,014 directional associations and 1,171 four-diagnosis sequences with workbook, sheet and original row. Their source-to-export spot-check covers ten pairs and ten complete trajectories. These results apply to the two workbooks.

For the next test, represent PDF table values with their headers, units and footnotes, attach captions to the corresponding figure or table, and mark bibliography entries separately so they remain usable for citation lookup and can be excluded from evidence search. Add prompts with expected cells and captions and a query that matches a reference title only. The present retrieval scores measure the nominated paper quotations; they do not validate table reconstruction or chart interpretation.

