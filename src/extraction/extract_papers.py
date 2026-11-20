"""Extract immutable, page-addressable paper text; PDFs are never modified."""

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pypdfium2 as pdfium

ROOT = Path(__file__).resolve().parents[2]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalize(text):
    # PDFium exposes some discretionary line-break glyphs as U+FFFE.
    text = re.sub(r"[\u00ad\ufffe]\s*", "", text)
    text = re.sub(r"(?<=\w)-\s*\n\s*(?=\w)", "", text)
    return re.sub(r"\s+", " ", text).strip()


def extract(root=ROOT):
    register = json.loads((root / "ressources/sources.json").read_text(encoding="utf-8"))
    pages, included, skipped = [], [], []
    for source in register["sources"]:
        if source["status"] != "available" or not source.get("file"):
            skipped.append({"source_id": source["source_id"], "status": source["status"]})
            continue
        path = root / source["file"]
        digest = sha(path)
        if digest != source["sha256"]:
            raise ValueError(f"Changed PDF: {source['source_id']}")
        document = pdfium.PdfDocument(str(path))
        for number in range(len(document)):
            page = document[number]
            text_page = page.get_textpage()
            raw = text_page.get_text_range()
            text_page.close()
            page.close()
            text = normalize(raw)
            if not text:
                raise ValueError(f"Empty extracted page: {source['source_id']}:{number+1}; OCR review required")
            pages.append({
                "passage_id": f"{source['source_id']}:p{number+1:03}",
                "source_id": source["source_id"], "title": source["title"],
                "doi": source["doi"], "source_file": source["file"], "source_sha256": digest,
                "pdf_page": number + 1, "text": text,
                "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "review_status": "searchable_text_not_approved_claim",
            })
        page_count = len(document)
        document.close()
        if sha(path) != digest:
            raise RuntimeError("PDF changed during extraction")
        included.append({"source_id": source["source_id"], "file": source["file"],
                         "sha256": digest, "pages": page_count})
        source["processing_status"] = "page_text_extracted"
        source["extracted_pdf_pages"] = page_count
    destination = root / "data/extracted"
    path = destination / "paper_passages.jsonl"
    path.write_text("".join(json.dumps(page, ensure_ascii=False) + "\n" for page in pages), encoding="utf-8")
    report = {"extracted_at_utc": datetime.now(timezone.utc).isoformat(), "reader": "pypdfium2 5.14.0",
              "unit": "one physical PDF page; page numbers are 1-based", "source_pdfs_unchanged": True,
              "source_count": len(included), "passage_count": len(pages), "sources": included,
              "skipped_sources": skipped, "output_sha256": sha(path),
              "notes": ["Whitespace and discretionary hyphenation are normalized; original PDFs remain authoritative.",
                        "Searchable page text alone is not an approved explanation or a causal claim."]}
    (destination / "paper_extraction_manifest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (root / "ressources/sources.json").write_text(json.dumps(register, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Extracted {len(pages)} pages from {len(included)} papers; original checksums unchanged.")
    return report


if __name__ == "__main__":
    extract()
