"""Build chat-format fine-tuning data from the checked reading runs.

Input: data/pubmed/training/<code>/<model>.jsonl (PMID -> checked relations) joined with
.local/pubmed/abstracts/<code>.jsonl. The prompt is built exactly as pubmed_read.py builds it
(reader prompt + user_message), and the target is the checked relations as reader JSON.
Test-set PMIDs (ressources/pubmed/testset/*_labels.jsonl) are always excluded.

Output (contains abstract text, so it stays under .local/):
    .local/finetune/data/train.jsonl, val.jsonl
and a summary without abstract text: finetune/lucid-2026-12-04/data_summary.json
"""
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src" / "pubmed"))
sys.path.insert(0, str(ROOT / "src" / "generation"))
import pubmed_common as pc
from pubmed_read import load_prompt, user_message

SOURCE_MODEL = "qwen3-8b-q4km-think"
CODES = ["J44", "C50", "I25"]
VAL_FRACTION = 0.06
SEED = 20261204
OUT = ROOT / ".local" / "finetune" / "data"
KEYS = ("cause", "relation", "outcome", "study_design", "sentence")


def test_pmids():
    pmids = set()
    for path in (pc.RES / "testset").glob("*_labels.jsonl"):
        pmids |= {str(row["pmid"]) for row in pc.read_jsonl(path)}
    return pmids


def main():
    version, system = load_prompt()
    excluded = test_pmids()
    examples, summary = [], {"source_model": SOURCE_MODEL, "prompt_version": version, "per_disease": {}}
    for code in CODES:
        entry = pc.disease(code)
        abstracts = {a["pmid"]: a for a in pc.read_jsonl(pc.abstracts_path(code))}
        rows = pc.read_jsonl(pc.DATA / "training" / code / f"{SOURCE_MODEL}.jsonl")
        stats = {"rows": len(rows), "test_set_excluded": 0, "no_abstract": 0, "used": 0, "with_relations": 0, "relations": 0}
        for row in rows:
            if str(row["pmid"]) in excluded:
                stats["test_set_excluded"] += 1
                continue
            abstract = abstracts.get(row["pmid"])
            if abstract is None:
                stats["no_abstract"] += 1
                continue
            relations = [{k: r[k] for k in KEYS} for r in row["relations"]]
            target = json.dumps({"relations": relations}, ensure_ascii=False)
            examples.append({"pmid": row["pmid"], "code": code, "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user_message(entry, abstract)},
                {"role": "assistant", "content": target}]})
            stats["used"] += 1
            stats["with_relations"] += bool(relations)
            stats["relations"] += len(relations)
        summary["per_disease"][code] = stats
    random.Random(SEED).shuffle(examples)
    n_val = max(1, round(len(examples) * VAL_FRACTION))
    val, train = examples[:n_val], examples[n_val:]
    OUT.mkdir(parents=True, exist_ok=True)
    pc.write_jsonl(OUT / "train.jsonl", train)
    pc.write_jsonl(OUT / "val.jsonl", val)
    summary.update({"train": len(train), "val": len(val), "seed": SEED, "test_set_pmids_excluded": len(excluded),
                    "val_pmids": sorted(e["pmid"] for e in val)})
    (HERE / "data_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "val_pmids"}, indent=2))


if __name__ == "__main__":
    main()
