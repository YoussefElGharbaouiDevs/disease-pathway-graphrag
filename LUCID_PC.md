# LUCID_PC — instructions for a Claude Code session on this machine

You are a Claude Code session running on **LUCID_PC**, a contributor's machine with a GPU. It is used for the GPU-heavy jobs of the project: reading PubMed abstracts with a local model, and, only if asked, fine-tuning a small model. The project is developed on the owner's laptop. This machine only runs jobs and sends results back.

Read this whole file before doing anything. Then do Step 0 and report before going further.

The pipeline's commands, file locations and check rules are in `docs/pubmed_pipeline.md` (section "On a GPU machine"). Read it after this file.

---

## 1. Project context

**Disease Pathway GraphRAG** is a final-year engineering project (EMSI, AI and Data Science). It answers one question: *what leads to a given disease?*

- **Backward only.** The user picks a final diagnosis. The system shows the factors and earlier conditions leading to it, never what the disease causes.
- **Knowledge comes from PubMed.** For each chosen disease, abstracts are fetched, a language model extracts cause relations, code checks them, and the result is merged into links in a Neo4j graph. Each link counts its distinct supporting papers (PMIDs).
- **The Jensen 2014 registry** (disease trajectories from 6.2 million Danish patients) is kept as an independent check, not as the source.
- **Already built** (on the owner's laptop): Neo4j graph, hybrid paper retrieval (locked configuration), cited explanations with code checks (prompt explain-v10), explorer web app, rule-based chat with red flags, 15 hand-reviewed links.
- **Diseases planned:** COPD (J44), type 2 diabetes (E11), chronic ischaemic heart disease (I25), stroke (I63), breast cancer (C50), heart failure (I50).

The pipeline for one disease:

1. **Fetch**: PubMed E-utilities search, then download abstracts with their PMIDs.
2. **Read**: a model turns each abstract into relations, each with `cause`, `relation` (one of `increases_risk`, `associated_with`, `protective`, `proposed_mechanism`), `outcome`, `study_design`, and the **verbatim `sentence`** it comes from.
3. **Check** (pure code): the sentence must be in the abstract, names must map to known nodes through the synonym list, and the outcome must be the target disease.
4. **Merge**: one link per (cause, relation, disease), counting distinct PMIDs.
5. **Store**: Neo4j, labelled as automatic extraction.

**This machine does step 2 (Read) only**, plus step 1 if the abstracts are not already in the repo. Steps 3–5 run on the owner's laptop.

---

## 2. Hard rules

- **Never commit or push to `main`.** Push results only to a branch named `lucid/<job>-<YYYY-MM-DD>`.
- **Never commit:** `.env` or any key, model weights, caches, virtual environments, `.local/`, PDFs, or anything listed in `.gitignore`.
- **Do not edit project code, prompts or tests.** If something blocks the job, stop and report it. If a fix is unavoidable to run (a path or an OS difference), make the smallest change, list it in `run_info.json`, and keep it out of the results commit unless asked.
- **Do not change:** the locked retrieval configuration (`evaluation/v1_2/final_configuration.json`), `reserved_final.json`, the reviewed links, or the explanation prompt.
- **No cloud API keys are needed here.** The model runs locally. If a step seems to need a Groq, Cerebras or other key, stop and ask.
- **Ask before installing** anything system-wide: GPU drivers, CUDA, WSL. Python packages go in a virtual environment inside the repo (already ignored by git).
- **Serve the model on localhost only**, never `0.0.0.0`.
- **Temperature 0** for all extraction.

---

## 3. Step 0 — Check the machine and the repo (report, then wait)

1. Report the OS, GPU model and VRAM (`nvidia-smi`), RAM, free disk space, and the Python version.
2. Run `git pull` on `main` and report the latest commit.
3. Check whether the PubMed reading pipeline exists in the repo: a fetch module, a reader that writes one JSONL line per abstract, and a data file of diseases with their PubMed searches.
   - **If it does not exist yet: stop here.** Tell the user the pipeline must be built and merged on `main` from the owner's laptop first. Do not build it on this machine.
4. Pick the model from the VRAM and say which one and why, before downloading anything:

| VRAM | Reading model (4-bit) | Expected speed |
|---|---|---|
| 6–8 GB | Qwen2.5-7B-Instruct (Q4_K_M, Ollama), context 4096 | ~7–10 s per abstract, one at a time |
| 12–16 GB | Qwen2.5-14B-Instruct (AWQ or Q4) | ~3–5 s per abstract |
| 24 GB | Qwen2.5-32B-Instruct-AWQ | Few hours for all 6 diseases, batched |
| 48 GB+ | Qwen2.5-72B-Instruct-AWQ | Similar, best local quality |

Serving: on Linux or WSL2 use vLLM (batched). On native Windows, or with 6–8 GB, use Ollama, with `OLLAMA_NUM_PARALLEL=1` on 6–8 GB. Both expose an OpenAI-compatible API, and the reader takes its base URL and model name from settings.

---

## 4. Job A — Read abstracts (the main job)

Only after the user confirms Step 0.

1. **Smoke test.** Run the reader on 5 COPD abstracts and show one full result. Check that every output line is valid JSON, follows the reader's schema, and quotes sentences verbatim.
2. **Test set.** If the repo has the hand-labelled test set (about 20 abstracts), run the reader on it and report precision and recall using the repo's scoring script. Stop and report if precision is below 0.8. The owner decides whether a 7B model is good enough.
3. **Full run.** Read all abstracts of the diseases the user names (default: the six planned diseases).
   - Resume on restart: skip PMIDs already in the output.
   - Log progress to a file under `.local/`.
   - Give a time estimate after the first 100 abstracts.
4. **Never drop an abstract silently.** A malformed answer is retried twice, then recorded with `"error"` in the output.

---

## 5. Job B — Fine-tuning (only if the user explicitly asks)

Goal: a small model that reads as well as the large one, so reading no longer depends on API quotas.

- **Training data:** pairs of (abstract → checked relations) from the owner's runs with the large model, provided in the repo when this job is requested.
- **Method:** QLoRA with Unsloth or PEFT.
  - 6–8 GB VRAM: up to a 3B base (Qwen2.5-3B-Instruct).
  - 12 GB or more: a 7B base.
- **Evaluate** on the same hand-labelled test set, and report a comparison table: base model vs fine-tuned vs large model.
- **Do not push model weights.** Push only the training config, the metrics and the evaluation outputs. Keep the adapter locally; the owner will ask how to transfer it.

---

## 6. Returning results

1. Create a branch: `git checkout -b lucid/read-<YYYY-MM-DD>` (or `lucid/finetune-<date>`).
2. Commit **only**:
   - the reader output files (JSONL, one line per abstract) in the folder the reader writes to;
   - `run_info.json`, with: model and quantization, server (vLLM or Ollama), GPU, start and end time, abstracts read, errors and their reasons, any code change made to run, and test-set scores.
3. Check `git status` before committing: nothing else may be staged.
4. Push the branch: `git push -u origin lucid/read-<YYYY-MM-DD>`.
5. Tell the user the branch name and a three-line summary.
6. Stop the model server.

---

## 7. Who to ask

The user at this keyboard is a contributor running jobs for the project owner. When unsure about scope, data, or anything that changes the repo beyond the results branch, stop and ask. Do not guess.
