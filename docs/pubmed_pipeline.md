# PubMed pipeline

Builds the literature knowledge for a disease: fetch abstracts from PubMed, have a model read them, check every relation in code, and merge the result into links that count their supporting papers. The plan and its reasons are in `Disease_Pathway_GraphRAG_PubMed_plan.md`. The GPU machine's instructions are in `LUCID_PC.md`.

| Step | Script | Writes | In git |
|---|---|---|---|
| 1. Fetch | `src/pubmed/pubmed_fetch.py` | `.local/pubmed/abstracts/<code>.jsonl` | No: publisher text is not redistributed |
| 2. Read | `src/pubmed/pubmed_read.py` | `data/pubmed/read/<code>/<model>.jsonl` | Yes |
| 3–4. Check and merge | `src/pubmed/pubmed_check.py` | `data/pubmed/checked/<code>/<model>.json`, `data/pubmed/training/<code>/<model>.jsonl` | Yes |
| Test set | `src/pubmed/pubmed_testset.py` | `ressources/pubmed/testset/<code>_labels.jsonl`, `data/pubmed/scores/<code>/<model>.json` | Yes |

The configuration lives in data, not code:
- `ressources/pubmed/diseases.json`: diseases, MeSH searches and outcome terms.
- `ressources/pubmed/synonyms.json`: what extracted causes map to, plus the reviewed 4b nodes and the Jensen diagnoses.
- `ressources/pubmed/reader_prompt.md`: the reader prompt. Its first line is its version, recorded on every output line.

| 5. Links, graph and app | `src/pubmed/pubmed_links.py` | `data/pubmed/links/<code>.json`, then Neo4j | Yes |

## Step 5: links in the graph, the explorer and the chat

```powershell
python src/pubmed/pubmed_links.py build      # one link per cause, for every checked disease
python src/pubmed/pubmed_links.py import     # local Neo4j (Jensen graph imported first)
python app/explorer.py
```

- **One link per cause.** Papers are counted across relation types, because "raises the risk" and "associated with" are hard to tell apart even for a person. The types stay as detail, and the direction is the dominant one ("mixed" only when the minority direction has at least a quarter of the papers).
- **The model per disease** is the one whose checked output covers the most abstracts, unless `--model` is given.
- **Candidate-gene variants** are flagged and shown apart, folded under the other causes: they are many small, often unreplicated single-gene studies, grouped into one node.
- **Registry agreement:** a cause that is a Jensen diagnosis says whether the registry has the same pair (cause → disease).
- **Graph:** `(:PubMedLink)-[:FROM]->(cause)`, `(:PubMedLink)-[:TO]->(:Diagnosis)`, `(:PubMedArticle {pmid})-[:SUPPORTS {sentence}]->(:PubMedLink)`. A new import rebuilds the links of the diseases it contains; Jensen, evidence and the reviewed 4b links are untouched.
- **Explorer:** "What the literature links to …" panel, with paper counts, confidence, registry agreement, quoted sentences and PubMed links, labelled automatic and not reviewed by a person. Before the import it reads the built file, and says so.
- **Chat:** "what leads to it?" lists the best-supported factors; "what about smoking?" answers from the reviewed links and the literature links, each labelled.

## Setup

Optional, in `.env` (never committed):

```
NCBI_API_KEY=...          # free from your NCBI account; 10 requests/s instead of 3
NCBI_EMAIL=you@example.com
```

## Run it for one disease (laptop, Groq)

```powershell
python src/pubmed/pubmed_fetch.py --disease J44 --limit 300 --replace   # --replace only after a search change
python src/pubmed/pubmed_read.py  --disease J44 --limit 5            # smoke test: look at data/pubmed/read/J44/
python src/pubmed/pubmed_read.py  --disease J44                      # the rest; resumes where it stopped
python src/pubmed/pubmed_check.py --disease J44 --model openai/gpt-oss-120b
```

On Groq's free tier, keep `--concurrency 1`. The daily token quota allows roughly 100–200 abstracts a day with this reasoning model. When the quota runs out, the run records errors; rerun the next day with `--retry-errors`.

`pubmed_check.py` prints the top links and the **unmapped names**. Add the right ones to `synonyms.json` and run the check again. This needs no new model call.

### Checking a related disease without re-reading

Papers fetched for one disease often study a neighbour: most papers fetched for chronic ischaemic heart disease (I25) are about heart attacks (I21). Their relations are dropped as off-target for I25, but they can be checked against I21 from the same reading:

```powershell
python src/pubmed/pubmed_check.py --disease I21 --read-from I25 --model <model>
```

## Test set (do this before any big run)

```powershell
python src/pubmed/pubmed_read.py --disease J44 --limit 40
python src/pubmed/pubmed_testset.py pick  --disease J44 --n 20 --prefill openai/gpt-oss-120b
python src/pubmed/pubmed_testset.py sheet --disease J44     # .local/pubmed/testset/J44_sheet.md: abstracts + current labels
```

Correct each line of `ressources/pubmed/testset/J44_labels.jsonl` against the sheet:
- remove wrong relations, fix type or direction, add missed ones;
- copy each sentence exactly from the abstract;
- set `"status": "done"`.

Then score any model:

```powershell
python src/pubmed/pubmed_read.py     --disease J44 --pmids-from ressources/pubmed/testset/J44_labels.jsonl
python src/pubmed/pubmed_testset.py score --disease J44 --model openai/gpt-oss-120b
```

The COPD test set has 35 abstracts: 20 drawn at random (stratified by study type; 16 contain no relation and measure false positives) and 15 chosen by title as risk-factor studies (they measure recall). Labels were written by Claude (Opus) independently of the reader's answers, following the reader's own rules, and are to be spot-checked by the author; each empty line carries a note saying why it has no relation.

Scoring matches on mapped cause + relation type + on-target outcome (strict), and also reports a loose score that ignores the relation type. The score is reported twice: on the raw reader output, and after the code checks (what actually reaches the graph).

## On a GPU machine (local model)

The machine needs only the repo and an OpenAI-compatible model server on localhost. It fetches its own abstracts (fetching needs no key):

```bash
python src/pubmed/pubmed_fetch.py --disease J44 --limit 300 --replace   # --replace only after a search change
python src/pubmed/pubmed_fetch.py --disease J44 --pmids-from ressources/pubmed/testset/J44_labels.jsonl
python src/pubmed/pubmed_read.py --disease J44 --provider local --base-url http://127.0.0.1:8000/v1 \
       --model <name the server reports> --concurrency 8
python src/pubmed/pubmed_testset.py score --disease J44 --model <same name>
```

Use `--no-json-mode` if the server rejects `response_format`. The results to send back are `data/pubmed/read/` and `data/pubmed/scores/`. Checks can run on either machine.

## Check decisions

| Decision | Meaning |
|---|---|
| kept | passed every check; counted in a link |
| bad_relation | type is not increases_risk, associated_with, protective or proposed_mechanism |
| sentence_not_found | the quoted sentence is not in the title or abstract (after normalising case, quotes, dashes and spaces), or is under 15 characters |
| off_target | the outcome is not the target disease (`outcome_terms` in diseases.json) |
| sentence_off_target | the outcome field names the disease but the quoted sentence does not (e.g. it is about "chronic respiratory diseases") |
| self_loop | the cause is the target disease itself |
| unmapped_cause | no node matches; logged for the synonym list, never guessed |
| cause_not_in_sentence | the quoted sentence never names the cause (no alias of its node, after expanding abbreviations): the cause was attached to the wrong evidence |

Links count **distinct PMIDs**. Confidence: high = 5 or more papers including a cohort, meta-analysis, trial or Mendelian randomisation study; medium = 2 or more papers; low = 1. Every link is marked `"status": "automatic"`.
