from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pymupdf  # PyMuPDF


def extract_pages_with_gate(
    pdf_path: str | Path,
    min_chars_per_page: int = 40,
) -> dict[str, Any]:
    """Extract text page-by-page and flag low-text/scanned pages for human review."""
    path = Path(pdf_path)
    if not path.exists():
        raise FileNotFoundError(f"PDF not found: {path}")

    doc = pymupdf.open(path)
    if doc.is_encrypted:
        doc.close()
        raise ValueError(f"Encrypted PDF requires password: {path.name}")
    if len(doc) == 0:
        doc.close()
        raise ValueError(f"PDF has 0 pages: {path.name}")

    pages: list[dict[str, Any]] = []
    flagged_pages: list[int] = []

    try:
        for page_index in range(len(doc)):
            page_number = page_index + 1
            page = doc[page_index]

            raw_text = page.get_text("text") or ""
            cleaned_text = "\n".join(
                line.strip() for line in raw_text.splitlines() if line.strip()
            )
            char_count = len(cleaned_text)

            reasons: list[str] = []
            if char_count == 0:
                reasons.append("empty_selectable_text_likely_scanned")
            elif char_count < min_chars_per_page:
                reasons.append(f"low_text_density_under_{min_chars_per_page}_chars")

            needs_human_review = len(reasons) > 0
            if needs_human_review:
                flagged_pages.append(page_number)

            pages.append(
                {
                    "page_number": page_number,
                    "char_count": char_count,
                    "needs_human_review": needs_human_review,
                    "review_reasons": reasons,
                    "text": cleaned_text,
                }
            )

        metadata = doc.metadata or {}
        return {
            "file_name": path.name,
            "total_pages": len(doc),
            "title": metadata.get("title") or "",
            "flagged_page_count": len(flagged_pages),
            "flagged_pages": flagged_pages,
            "doc_needs_human_review": len(flagged_pages) > 0,
            "pages": pages,
        }
    finally:
        doc.close()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python ingest.py <path_to_pdf> [min_chars_per_page]")
        sys.exit(1)

    pdf_arg = sys.argv[1]
    try:
        threshold = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    except ValueError:
        print("Error: min_chars_per_page must be an integer.")
        sys.exit(1)

    result = extract_pages_with_gate(pdf_arg, min_chars_per_page=threshold)
    print(json.dumps(result, indent=2, ensure_ascii=False))