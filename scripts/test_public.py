"""Run the public suite with generated inputs in a disposable checkout."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PREPARE = [
    ["src/extraction/extract_jensen.py"],
    ["src/extraction/prepare_jensen_graph_tables.py"],
    ["src/extraction/prepare_jensen_trajectories.py"],
    ["src/graph/review_jensen.py"],
    ["src/extraction/extract_papers.py", "--profile", "public"],
    ["src/extraction/prepare_evidence.py"],
]
PUBLIC = [
    "test_chat", "test_chunking_methods", "test_evaluation_suite",
    "test_jensen_graph_tables", "test_jensen_trajectories", "test_paper_evidence",
    "test_paths", "test_pubmed_pipeline", "test_pubmed_links", "test_reviewed_links",
    "test_run_explanations", "test_symptom_lookup", "test_evidence_integrity",
    "test_corpus_policy.EvaluationVersionTests",
    "test_corpus_policy.EligibilityTests.test_public_profile_excludes_local_research",
    "test_corpus_policy.EligibilityTests.test_unknown_status_and_profile_are_rejected",
    "test_corpus_policy.EligibilityTests.test_file_existence_alone_does_not_make_a_source_eligible",
    "test_corpus_policy.EligibilityTests.test_eligible_source_with_missing_file_is_an_error",
    "test_product_questions.ProductQuestionTests.test_questions_match_frozen_manifest",
    "test_product_questions.ProductQuestionTests.test_every_case_has_a_known_expected_behaviour",
    "test_neo4j_import.ImportTests.test_original_numeric_evidence_survives_typed_properties",
]


def prepare(root):
    for name in ("extracted", "reviewed"):
        (root / "data" / name).mkdir(exist_ok=True)
    for args in PREPARE:
        subprocess.run([sys.executable, "-X", "utf8", *args], cwd=root, check=True)


def public_copy(root):
    for name in ("src", "app", "tests", "docs", "evaluation", "data/pubmed", "ressources"):
        shutil.copytree(ROOT / name, root / name, ignore=shutil.ignore_patterns("__pycache__", "*.pdf"))
    for p in ROOT.glob("*.md"):
        shutil.copy2(p, root / p.name)
    for source in json.loads((ROOT / "ressources/sources.json").read_text(encoding="utf-8"))["sources"]:
        if source["status"] == "available" and source.get("file", "").lower().endswith(".pdf"):
            shutil.copy2(ROOT / source["file"], root / source["file"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare-only", action="store_true", help="Generate inputs in a fresh checkout and exit")
    args = parser.parse_args()
    if args.prepare_only:
        for folder in ("data/extracted", "data/reviewed"):
            if any(p.name != ".gitkeep" for p in (ROOT / folder).glob("*")):
                parser.error(f"{folder} contains existing artifacts. Use a fresh checkout.")
        prepare(ROOT)
    else:
        with tempfile.TemporaryDirectory(prefix="graphrag-public-") as tmp:
            root = Path(tmp)
            public_copy(root)
            prepare(root)
            print("Running public tests. Full research checks require local papers, signoff and retrieval indexes.", flush=True)
            subprocess.run([sys.executable, "-X", "utf8", "-m", "unittest", *PUBLIC], cwd=root / "tests", check=True)
