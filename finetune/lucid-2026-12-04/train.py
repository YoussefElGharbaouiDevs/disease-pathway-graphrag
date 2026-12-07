"""QLoRA fine-tune of the reader on the checked reading runs.

Loss is computed on the assistant answer only (the JSON), never on the prompt. The prompt uses the
model's chat template with thinking off, so the fine-tuned model answers directly.

    .venv/Scripts/python.exe finetune/lucid-2026-12-04/train.py
Adapter -> .local/finetune/adapters/<run_name>/ ; metrics -> finetune/lucid-2026-12-04/train_metrics.json
"""
import json
import math
import time
from pathlib import Path

import torch
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import (AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, Trainer, TrainerCallback,
                          TrainingArguments)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CONFIG = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
DATA = ROOT / ".local" / "finetune" / "data"


def load(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def encode(tok, example, max_len):
    prompt = tok.apply_chat_template(example["messages"][:2], tokenize=False, add_generation_prompt=True,
                                     enable_thinking=False)
    answer = example["messages"][2]["content"] + "<|im_end|>\n"
    p_ids = tok(prompt, add_special_tokens=False)["input_ids"]
    a_ids = tok(answer, add_special_tokens=False)["input_ids"]
    ids = p_ids + a_ids
    if len(ids) > max_len:
        return None
    return {"input_ids": ids, "labels": [-100] * len(p_ids) + a_ids}


def collate(batch, pad_id):
    width = max(len(b["input_ids"]) for b in batch)
    out = {"input_ids": [], "labels": [], "attention_mask": []}
    for b in batch:
        pad = width - len(b["input_ids"])
        out["input_ids"].append(b["input_ids"] + [pad_id] * pad)
        out["labels"].append(b["labels"] + [-100] * pad)
        out["attention_mask"].append([1] * len(b["input_ids"]) + [0] * pad)
    return {k: torch.tensor(v) for k, v in out.items()}


class Log(TrainerCallback):
    def __init__(self):
        self.history = []

    def on_log(self, args, state, control, logs=None, **kwargs):
        if logs:
            self.history.append({"step": state.global_step, **logs})
            print(json.dumps({"step": state.global_step, **logs}), flush=True)


def main():
    c = CONFIG
    base = str(ROOT / c["base_model_path"])
    tok = AutoTokenizer.from_pretrained(base)
    stats = {}
    datasets = {}
    for split in ("train", "val"):
        enc = [encode(tok, e, c["max_seq_len"]) for e in load(DATA / f"{split}.jsonl")]
        kept = [e for e in enc if e is not None]
        lengths = sorted(len(e["input_ids"]) for e in kept)
        stats[split] = {"examples": len(enc), "dropped_too_long": len(enc) - len(kept),
                        "max_tokens": lengths[-1], "median_tokens": lengths[len(lengths) // 2]}
        datasets[split] = kept
    print(json.dumps(stats), flush=True)

    model = AutoModelForCausalLM.from_pretrained(
        base, dtype=torch.bfloat16, device_map={"": 0},
        quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                               bnb_4bit_compute_dtype=torch.bfloat16, bnb_4bit_use_double_quant=True))
    model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
    model = get_peft_model(model, LoraConfig(r=c["lora_r"], lora_alpha=c["lora_alpha"], lora_dropout=c["lora_dropout"],
                                             target_modules=c["target_modules"], task_type="CAUSAL_LM"))
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)

    out_dir = ROOT / ".local" / "finetune" / "adapters" / c["run_name"]
    args = TrainingArguments(
        output_dir=str(out_dir / "checkpoints"), num_train_epochs=c["epochs"], learning_rate=c["learning_rate"],
        per_device_train_batch_size=c["batch_size"], per_device_eval_batch_size=c["batch_size"],
        gradient_accumulation_steps=c["grad_accum"], lr_scheduler_type="cosine", warmup_ratio=c["warmup_ratio"],
        weight_decay=0.0, bf16=True, logging_steps=10, eval_strategy="epoch", save_strategy="epoch",
        save_total_limit=1, load_best_model_at_end=True, metric_for_best_model="eval_loss",
        gradient_checkpointing=True, gradient_checkpointing_kwargs={"use_reentrant": False},
        optim="paged_adamw_8bit", report_to=[], seed=c["seed"], dataloader_num_workers=0)
    log = Log()
    trainer = Trainer(model=model, args=args, train_dataset=datasets["train"], eval_dataset=datasets["val"],
                      data_collator=lambda b: collate(b, tok.pad_token_id), callbacks=[log])
    started = time.time()
    result = trainer.train()
    final_eval = trainer.evaluate()
    model.save_pretrained(str(out_dir))
    tok.save_pretrained(str(out_dir))
    metrics = {"config": c, "data": stats, "trainable_parameters": trainable,
               "train_runtime_s": round(time.time() - started), "train_loss": result.training_loss,
               "best_eval_loss": final_eval["eval_loss"], "best_eval_perplexity": math.exp(final_eval["eval_loss"]),
               "peak_gpu_memory_gib": round(torch.cuda.max_memory_allocated() / 2**30, 2),
               "gpu": torch.cuda.get_device_name(0), "torch": torch.__version__, "history": log.history}
    (HERE / "train_metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print("adapter saved to", out_dir)


if __name__ == "__main__":
    main()
