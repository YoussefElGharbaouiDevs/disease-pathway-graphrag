"""Minimal OpenAI-compatible server (localhost only) for scoring a base model, with or without a LoRA
adapter, through the project's own pubmed_read.py and pubmed_testset.py.

    .venv/Scripts/python.exe finetune/lucid-2026-12-04/serve.py --name qwen3-4b-base
    .venv/Scripts/python.exe finetune/lucid-2026-12-04/serve.py --name qwen3-4b-ft \
        --adapter .local/finetune/adapters/qwen3-4b-reader-v3-qlora

Greedy decoding, thinking off, model loaded in 4-bit NF4 (same as training). One request at a time.
"""
import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

ROOT = Path(__file__).resolve().parents[2]
LOCK = threading.Lock()


def load(base, adapter):
    tok = AutoTokenizer.from_pretrained(base)
    model = AutoModelForCausalLM.from_pretrained(
        base, dtype=torch.bfloat16, device_map={"": 0},
        quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                               bnb_4bit_compute_dtype=torch.bfloat16, bnb_4bit_use_double_quant=True))
    if adapter:
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, adapter)
    model.eval()
    return tok, model


def make_handler(name, tok, model):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code, payload):
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.rstrip("/").endswith("/models"):
                return self.send(200, {"object": "list", "data": [{"id": name, "object": "model"}]})
            self.send(404, {"error": {"message": "not found"}})

        def do_POST(self):
            if not self.path.rstrip("/").endswith("/chat/completions"):
                return self.send(404, {"error": {"message": "not found"}})
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            max_new = int(req.get("max_tokens") or 2048)
            prompt = tok.apply_chat_template(req["messages"], tokenize=False, add_generation_prompt=True,
                                             enable_thinking=False)
            ids = tok(prompt, return_tensors="pt", add_special_tokens=False).to(model.device)
            with LOCK, torch.no_grad():
                out = model.generate(**ids, max_new_tokens=max_new, do_sample=False,
                                     pad_token_id=tok.pad_token_id)
            new = out[0, ids["input_ids"].shape[1]:]
            finished = len(new) and new[-1].item() in {tok.eos_token_id, tok.convert_tokens_to_ids("<|im_end|>")}
            text = tok.decode(new, skip_special_tokens=True).strip()
            if text.startswith("<think>"):
                text = text.split("</think>", 1)[-1].strip()
            self.send(200, {"model": name, "choices": [{"index": 0, "message": {"role": "assistant", "content": text},
                                                        "finish_reason": "stop" if finished else "length"}],
                            "usage": {"prompt_tokens": ids["input_ids"].shape[1], "completion_tokens": len(new)}})
    return Handler


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--base", default=str(ROOT / ".local" / "models" / "Qwen3-4B"))
    p.add_argument("--adapter")
    p.add_argument("--name", required=True)
    p.add_argument("--port", type=int, default=8001)
    a = p.parse_args()
    tok, model = load(a.base, a.adapter)
    server = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(a.name, tok, model))
    print(f"serving {a.name} on http://127.0.0.1:{a.port}/v1", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
