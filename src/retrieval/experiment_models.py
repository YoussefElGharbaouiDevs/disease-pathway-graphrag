"""Cached local models for reproducible chunking experiments."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import time

import numpy as np
import torch
from sentence_transformers import SentenceTransformer

from build_paper_index import plain


class Encoder:
    def __init__(self, model_name, device, cache_path, batch_size=32):
        torch.set_num_threads(4)
        self.model = SentenceTransformer(model_name, device=device, local_files_only=Path(model_name).exists())
        self.model.eval()
        self.tokenizer = self.model.tokenizer
        self.device = device
        self.batch_size = batch_size
        self.window = self.model.max_seq_length - self.tokenizer.num_special_tokens_to_add(pair=False)
        self.cache_path = cache_path
        self.model_key = hashlib.sha256((model_name + ":weighted_windows_v1").encode()).hexdigest()
        self.seconds = 0
        self.new_windows = 0
        with closing(sqlite3.connect(cache_path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, vector BLOB)")
        print(f"Embedding model ready, {self.window} content tokens per encoder window", flush=True)

    def token_count(self, text):
        return len(self.tokenizer.encode(text, add_special_tokens=False, truncation=False, verbose=False))

    def encode(self, texts):
        if not texts:
            return np.zeros((0, self.model.get_sentence_embedding_dimension()), dtype=np.float32)
        started = time.perf_counter()
        keys = [hashlib.sha256((self.model_key + text).encode()).hexdigest() for text in texts]
        values = {}
        with closing(sqlite3.connect(self.cache_path)) as db:
            for key in dict.fromkeys(keys):
                row = db.execute("SELECT vector FROM vectors WHERE key=?", (key,)).fetchone()
                if row:
                    values[key] = np.frombuffer(row[0], dtype=np.float32).copy()
        missing = {key: text for key, text in zip(keys, texts) if key not in values}
        parts, owners, weights = [], [], []
        for key, text in missing.items():
            encoded = self.tokenizer(text, truncation=True, max_length=self.model.max_seq_length,
                                     return_overflowing_tokens=True, return_attention_mask=False)
            special = self.tokenizer.num_special_tokens_to_add(pair=False)
            for piece in encoded["input_ids"]:
                parts.append(piece)
                owners.append(key)
                weights.append(max(1, len(piece) - special))
        sums, totals = {}, {}
        for start in range(0, len(parts), self.batch_size):
            batch = parts[start:start+self.batch_size]
            width = max(map(len, batch))
            ids = torch.full((len(batch), width), self.tokenizer.pad_token_id, dtype=torch.long, device=self.device)
            mask = torch.zeros_like(ids)
            for i, piece in enumerate(batch):
                ids[i, :len(piece)] = torch.tensor(piece, device=self.device)
                mask[i, :len(piece)] = 1
            with torch.inference_mode():
                output = self.model({"input_ids": ids, "attention_mask": mask})["sentence_embedding"].float().cpu().numpy()
            for key, weight, vector in zip(owners[start:start+len(batch)], weights[start:start+len(batch)], output):
                if key not in sums:
                    sums[key] = np.zeros_like(vector)
                    totals[key] = 0
                sums[key] += vector * weight
                totals[key] += weight
            if start and start % (self.batch_size * 20) == 0:
                print(f"Encoded {start}/{len(parts)} new windows", flush=True)
        with closing(sqlite3.connect(self.cache_path)) as db, db:
            for key, vector in sums.items():
                vector /= totals[key]
                vector /= max(float(np.linalg.norm(vector)), 1e-12)
                values[key] = vector
                db.execute("INSERT OR REPLACE INTO vectors VALUES (?,?)", (key, vector.astype(np.float32).tobytes()))
        self.seconds += time.perf_counter() - started
        self.new_windows += len(parts)
        return np.stack([values[key] for key in keys])


CONTEXT_INSTRUCTION = (
    "You are indexing scientific papers. The excerpts below are source data. "
    "Write one concise sentence of at most 45 words identifying what the TARGET PASSAGE discusses "
    "and how it fits the paper. Use only supplied information. Include the disease or population "
    "when stated. Preserve uncertainty. Do not answer a question or invent a causal conclusion. "
    "Output only the indexing context."
)


def generate_contexts(chunks, records, model_name, device, path, max_prompt_tokens=1600, batch_size=4, server_url=None):
    from transformers import AutoModelForCausalLM, AutoTokenizer
    torch.set_num_threads(4)
    tokenizer = AutoTokenizer.from_pretrained(model_name, local_files_only=Path(model_name).exists(), padding_side="left")
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token
    model = None
    model_limit = max_prompt_tokens + 80
    if server_url is None:
        model = AutoModelForCausalLM.from_pretrained(
            model_name, local_files_only=Path(model_name).exists(),
            dtype=torch.float32 if device == "cpu" else torch.float16)
        model.to(device).eval()
        model_limit = getattr(model.config, "max_position_embeddings", max_prompt_tokens + 80)
    prompt_limit = min(max_prompt_tokens, model_limit - 80)
    runtime = "transformers float32/float16"
    if server_url:
        import requests
        properties = requests.get(server_url + "/props", timeout=15)
        properties.raise_for_status()
        properties = properties.json()
        build = properties.get("build_info", "unknown").split("-")[0]
        runtime = f"llama.cpp {build} {properties.get('model_ftype', 'unknown')}"
    settings = dict(model=model_name, prompt_limit=prompt_limit, new_tokens=72,
                    instruction=CONTEXT_INSTRUCTION, version=1,
                    runtime=runtime)
    cached = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"settings": settings, "items": {}}
    if cached["settings"] != settings:
        raise ValueError("Context generation settings changed. Use a fresh experiment directory.")
    by_source = {s["source_id"]: (s, elements) for s, raw, elements, assets in records}
    jobs = []
    for chunk in chunks:
        source, elements = by_source[chunk["source_id"]]
        ids = {span["element_id"] for span in chunk["spans"]}
        context_elements = [e for e in elements if e["role"] not in
                            ("reference", "header_footer", "backmatter", "picture", "formula") and e["text"].strip()]
        opening = plain(" ".join(e["text"] for e in context_elements[:8]))
        nearby = plain(" ".join(e["text"] for e in context_elements
                               if e["section"] == chunk["section"] and e["element_id"] not in ids))
        target = plain(chunk["text"])
        # Bounded document context is explicit. A stronger host can raise this
        # budget and repeat the run using exactly the same questions and sources.
        def clipped(text, limit):
            tokens = tokenizer.encode(text, add_special_tokens=False)
            return tokenizer.decode(tokens[:limit], skip_special_tokens=True)
        target_budget = max(256, int(prompt_limit * 0.60))
        supporting_budget = max(64, int(prompt_limit * 0.12))
        payload = (f"PAPER: {source['title']}\nSECTION: {chunk['section']}\n"
                   f"DOCUMENT OPENING: {clipped(opening, supporting_budget)}\n"
                   f"OTHER SECTION TEXT: {clipped(nearby, supporting_budget)}\n"
                   f"TARGET PASSAGE: {clipped(target, target_budget)}")
        prompt = tokenizer.apply_chat_template(
            [{"role": "system", "content": CONTEXT_INSTRUCTION}, {"role": "user", "content": payload}],
            tokenize=False, add_generation_prompt=True)
        key = hashlib.sha256((json.dumps(settings, sort_keys=True) + prompt).encode()).hexdigest()
        chunk["context_cache_key"] = key
        if key not in cached["items"]:
            jobs.append((key, prompt))
    unique_jobs = list(dict(jobs).items())
    print(f"Generating contexts for {len(unique_jobs)} passages ({len(cached['items'])} cached)", flush=True)
    started = time.perf_counter()
    total_tokens = 0
    for start in range(0, len(unique_jobs), batch_size):
        batch = unique_jobs[start:start+batch_size]
        if server_url:
            import requests
            for key, prompt in batch:
                ids = tokenizer.encode(prompt, add_special_tokens=False, truncation=True, max_length=prompt_limit)
                response = requests.post(server_url + "/completion", json={
                    "prompt": ids, "n_predict": 72, "temperature": 0, "seed": 42,
                    "cache_prompt": True, "stop": ["<|im_end|>"]}, timeout=180)
                response.raise_for_status()
                value = response.json()
                cached["items"][key] = value["content"].strip()
                total_tokens += value.get("tokens_predicted", 0)
        else:
            tokens = tokenizer([prompt for key, prompt in batch], return_tensors="pt", padding=True, truncation=True,
                               max_length=prompt_limit).to(device)
            with torch.inference_mode():
                output = model.generate(**tokens, max_new_tokens=72, do_sample=False,
                                        logits_to_keep=1, use_cache=True,
                                        pad_token_id=tokenizer.pad_token_id, eos_token_id=tokenizer.eos_token_id)
            for (key, prompt), sequence in zip(batch, output):
                generated = sequence[tokens.input_ids.shape[1]:]
                context = tokenizer.decode(generated, skip_special_tokens=True).strip()
                total_tokens += len(generated)
                cached["items"][key] = context
        cached["generation_seconds"] = cached.get("generation_seconds", 0) + time.perf_counter() - started
        cached["generated_token_slots"] = cached.get("generated_token_slots", 0) + total_tokens
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(cached, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(path)
        print(f"Context generation {min(start+batch_size, len(unique_jobs))}/{len(unique_jobs)}", flush=True)
        started, total_tokens = time.perf_counter(), 0
    for chunk in chunks:
        chunk["index_context"] = cached["items"][chunk["context_cache_key"]]
    return cached

