# LUCID_PC — instructions for a Claude Code session on this machine

You are a Claude Code session running on **LUCID_PC**, a contributor's machine with a GPU. It runs the GPU-heavy jobs of the project: reading PubMed abstracts with a local model, and, only if asked, fine-tuning a model. The project is developed on the owner's laptop. This machine runs jobs and sends results back on a branch.

Read this whole file, then `docs/pubmed_pipeline.md`. Then go to **Job C (§5b)**: the model was chosen in the last run, so only a short Step 0 is needed.

---

## 1. Project context

**Disease Pathway GraphRAG** is a final-year engineering project (EMSI, AI and Data Science). It answers one question: *what leads to a given disease?*

- **Backward only.** The user picks a final diagnosis. The system shows the factors and earlier conditions leading to it, never what the disease causes.
- **Knowledge comes from PubMed.** For each disease, abstracts are fetched, a model extracts cause relations, code checks them, and they are merged into links that count distinct supporting papers (PMIDs).
- **The Jensen 2014 registry** (trajectories from 6.2 million Danish patients) is kept as an independent check.
- **Diseases read:** COPD (J44), breast cancer (C50), chronic ischaemic heart disease (I25), heart attack (I21, from the I25 abstracts). **Prepared, not read:** type 2 diabetes (E11), stroke (I63), heart failure (I50), and the middle diseases of Job C: tuberculosis (A15), asthma (J45), high cholesterol (E78), high blood pressure (I10), Crohn’s disease (K50).

## 2. Current state (December 2026)

The pipeline is on `main`, in `src/pubmed/`:

| Step | Script | Output |
|---|---|---|
| 1. Fetch | `pubmed_fetch.py` | `.local/pubmed/abstracts/<code>.jsonl` (git-ignored: publisher text is not redistributed) |
| 2. Read | `pubmed_read.py` | `data/pubmed/read/<code>/<model>.jsonl` |
| 3–4. Check and merge | `pubmed_check.py` | `data/pubmed/checked/…`, `data/pubmed/training/…` |
| Test set | `pubmed_testset.py` | labels in `ressources/pubmed/testset/J44_labels.jsonl`, scores in `data/pubmed/scores/…` |

- Reader prompt: `ressources/pubmed/reader_prompt.md`, version `reader-v3`.
- Searches, synonyms and the disease list are data files in `ressources/pubmed/`.
- **COPD test set:** 35 abstracts, 25 gold relations. 20 were picked at random (16 have no relation, to measure false positives) and 15 were chosen by title as risk-factor studies (to measure recall).
- **Reference score to beat or match** (Groq `openai/gpt-oss-120b`, after the code checks): **precision 0.73, recall 1.00, F1 0.84**; F1 ignoring the relation type: 1.00.
- Your last run (branch `lucid/read-2026-12-04`) read J44, C50 and I25 with Qwen3-8B; it is merged into `main`. **Your current job is Job C (§5b).**

## 3. Hard rules

- **Never commit or push to `main`.** Push results only to a branch named `lucid/<job>-<YYYY-MM-DD>`.
- **Never commit:** `.env` or any key, model weights, caches, virtual environments, anything under `.local/` (abstract texts included), PDFs, or anything in `.gitignore`.
- **Do not edit project code, prompts, synonyms, labels or tests.** If something blocks the job, stop and report it. If a tiny fix is unavoidable to run (a path or an OS difference), make the smallest change, record it in `run_info.json`, and keep it out of the results commit unless asked.
- **Do not change** the locked retrieval configuration (`evaluation/v1_2/final_configuration.json`), `reserved_final.json`, the reviewed links or the explanation prompt.
- **No cloud keys are needed.** The model runs locally, and PubMed fetching needs no key. If a step seems to need a Groq or other key, stop and ask.
- **Ask before installing** anything system-wide: GPU drivers, CUDA, WSL, a model server. Python packages go in a virtual environment inside the repo.
- **Serve the model on localhost only**, never `0.0.0.0`. Use temperature 0 (the reader already sets it).

## 4. Step 0 — The machine, the repo and the model (report, then wait)

1. **Repo.** `git pull` on `main`. For a fresh checkout, prepare public inputs with `python scripts/test_public.py --prepare-only` as described in docs/public_setup.md. Report the latest commit, and run `python -m unittest tests.test_pubmed_pipeline` (all must pass).
2. **Measure this machine's own resources:** OS, GPU model(s), total and free GPU memory, system RAM, free disk, CUDA version, Python version. Nothing about the hardware is assumed in this file.
3. **Look for models already on this machine:** `ollama list`, the Hugging Face cache, LM Studio, vLLM or llama.cpp folders, or anything the user points to. Prefer a model already present to a download.
4. **Shortlist the strongest instruction-tuned models that fit** in GPU memory, with room for a 4–8k context and batching. Choose the largest size and the best quantization that fit, not the smallest that works. Include at most one download candidate, and only if it is clearly stronger than what is installed.
5. **Choose the server** this setup handles best: a batched server (vLLM, SGLang) if it runs here, otherwise a single-request one (Ollama, llama.cpp). It must expose an OpenAI-compatible API on localhost.
6. **Report:** the hardware, the shortlist with sizes and expected speed, the proposed choice and why, and the disk space any download needs. **Wait for the user's OK.**

## 5. Job A — Read abstracts

Only after the user confirms Step 0. Below, `<base>` is the server URL (e.g. `http://127.0.0.1:8000/v1`) and `<model>` the model name the server reports.

1. **Fetch the COPD abstracts and the test-set abstracts** (no key needed):
   ```
   python src/pubmed/pubmed_fetch.py --disease J44 --limit 300
   python src/pubmed/pubmed_fetch.py --disease J44 --pmids-from ressources/pubmed/testset/J44_labels.jsonl
   ```
2. **Smoke test:** `python src/pubmed/pubmed_read.py --disease J44 --limit 5 --provider local --base-url <base> --model <model>`. Show one full output line. If the server rejects `response_format`, add `--no-json-mode`.
3. **Score each shortlisted candidate (at most 3) on the test set:**
   ```
   python src/pubmed/pubmed_read.py --disease J44 --pmids-from ressources/pubmed/testset/J44_labels.jsonl --provider local --base-url <base> --model <model> --concurrency <n>
   python src/pubmed/pubmed_testset.py score --disease J44 --model <model>
   ```
   Keep the candidate with the best **F1 after checks**. Prefer a faster one only if its F1 is within 0.02 of the best. Report a table: each candidate's scores next to the Groq reference (0.73 / 1.00 / 0.84). **Stop and report if the best F1 after checks is below 0.70.** The owner decides.
4. **Check the other diseases' searches before reading them.** For each of E11, I25, I63, C50 and I50:
   - fetch 300 (`--limit 300`);
   - report `matches_in_pubmed`;
   - list 15 random titles, and estimate how many are about what leads TO the disease rather than about people who already have it.

   If fewer than about half look relevant, report it and do not read that disease until the owner adjusts its search.
5. **Full run** with the chosen model, for every disease the user confirms:
   ```
   python src/pubmed/pubmed_read.py --disease <code> --provider local --base-url <base> --model <model> --concurrency <n>
   python src/pubmed/pubmed_check.py --disease <code> --model <model>
   ```
   - The reader resumes on restart. Use `--retry-errors` for failed lines.
   - Log progress to a file under `.local/`, and give a time estimate after the first 100 abstracts.
   - Report each disease's check summary: decisions, top links, unmapped names. Do not edit the synonyms yourself; the owner adds them.
6. **Never drop an abstract silently.** A malformed answer is retried, then recorded with `"error"`.

## 5b. Job C — Middle diseases (chains from papers) — CURRENT JOB

**Why.** Papers already link some diagnoses to the diseases read so far (tuberculosis and asthma → COPD; high cholesterol → heart disease…). Reading those *middle* diseases as targets tells us what leads to them, so the app can draw chains from papers alone: X → middle disease → final disease. The app joins the steps automatically once the middle disease has links; nothing else changes.

**The model is already chosen**: use the same model, quantization and server as the last run (Qwen3-8B, thinking on, llama.cpp, unless the user says otherwise). Do not re-score candidates. Do Step 0 items 1 and 2 only (pull `main`, run the pipeline tests, check the GPU is free), report in three lines, then start.

**Order** (most useful first): `A15` tuberculosis, `J45` asthma, `E78` high cholesterol, `I10` high blood pressure, `K50` Crohn’s disease. If time remains: `E11` type 2 diabetes.

For each code, in that order:

1. **Fetch and check the search** (no key needed):
   ```
   python src/pubmed/pubmed_fetch.py --disease <code> --limit 300 --replace
   ```
   Report `matches_in_pubmed` and 15 random titles with how many are about what leads TO the disease. **These searches have never been run.** If fewer than about half look relevant, skip that code, note it in `run_info.json`, and go to the next one; do not edit the search.
2. **Read and check:**
   ```
   python src/pubmed/pubmed_read.py --disease <code> --provider local --base-url <base> --model <model> --concurrency <n>
   python src/pubmed/pubmed_read.py --disease <code> --provider local --base-url <base> --model <model> --concurrency <n> --retry-errors
   python src/pubmed/pubmed_check.py --disease <code> --model <model>
   ```
3. **Commit and push after each disease** on the same branch `lucid/middle-<YYYY-MM-DD>` (see §7), so the owner gets results as they finish instead of all at the end. Update `run_info.json` each time.

Runs are long (roughly 8 hours per disease on the last setup): leave the machine on, log to `.local/`, and resume after any interruption (the reader skips PMIDs already read). Incomplete runs require explicit inspection before using --allow-partial. The rules in §3 hold: never push to `main`, never commit `.local/`.

## 6. Job B — Fine-tuning (only if the user explicitly asks)

Job A comes first: the training data comes out of the reading runs.

- **Goal:** a model smaller and faster than the reading model that still matches its F1, so reading no longer depends on large models or quotas.
- **Training data:** `data/pubmed/training/<code>/<model>.jsonl` (PMID → checked relations). Join it with the abstracts under `.local/pubmed/abstracts/` to build the inputs. Never train on the test-set PMIDs (`ressources/pubmed/testset/`): exclude them.
- **Method:** QLoRA (e.g. Unsloth or PEFT), or a full fine-tune if the machine can afford it.
- **Base model:** the largest instruction-tuned model this machine can train within its GPU memory at about 2k tokens of sequence length. Measure it: start from the strongest candidate, and step down only on out-of-memory errors.
- **Evaluate** on the COPD test set with the same scoring command. Report base vs fine-tuned vs reading model vs Groq.
- **Do not push model weights.** Push only the training config, metrics and evaluation outputs. Keep the adapter locally; the owner will ask how to transfer it.

## 7. Returning results

1. Create a branch: `git checkout -b lucid/read-<YYYY-MM-DD>` (or `lucid/finetune-<date>`).
2. Commit **only**:
   - `data/pubmed/read/`, `data/pubmed/checked/`, `data/pubmed/training/` and `data/pubmed/scores/` for this machine's model;
   - `run_info.json` at the repo root, containing:
     - the model, its quantization and the server;
     - the GPU;
     - start and end times;
     - abstracts read per disease, and errors with their reasons;
     - the candidate comparison table;
     - the search check per disease;
     - any code change made to run.
3. Check `git status` before committing: nothing else may be staged, and nothing from `.local/`.
4. Push: `git push -u origin lucid/read-<YYYY-MM-DD>`.
5. Tell the user the branch name and a short summary. Then stop the model server.

## 8. Who to ask

The user at this keyboard is a contributor running jobs for the project owner. When unsure about scope, data, or anything that would change the repo beyond the results branch, stop and ask. Do not guess.
