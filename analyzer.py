from __future__ import annotations

import json
import os
import re
from typing import Any

from dotenv import load_dotenv

load_dotenv()

REF_PATTERN = re.compile(r"\b(?:KMRL/[A-Z0-9/-]+|Circular\s*#?\s*\d+)\b", re.IGNORECASE)
SUPERSEDE_PATTERN = re.compile(
    r"\b(supersede[sd]?|in\s+supersession\s+of|cancel[l]?ed?|revok(?:e|ed)|replac(?:e|ed))\b",
    re.IGNORECASE,
)


def _resolve_api_key(api_key: str | None = None) -> str:
    key = (api_key or os.getenv("GEMINI_API_KEY") or "").strip()
    if not key or key == "your_api_key_here":
        return ""
    return key


def extract_circular_refs(text: str) -> list[str]:
    refs = {match.group(0).strip() for match in REF_PATTERN.finditer(text)}
    return sorted(refs)


def detect_supersedes(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deterministic check: find lines that cancel/replace older circulars."""
    findings: list[dict[str, Any]] = []
    for page in pages:
        pno = page["page_number"]
        for line in (page.get("text") or "").splitlines():
            if SUPERSEDE_PATTERN.search(line):
                refs = extract_circular_refs(line)
                findings.append(
                    {
                        "page": pno,
                        "line": line.strip(),
                        "referenced_ids": refs,
                    }
                )
    return findings


def _extract_circular_tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    for ref in extract_circular_refs(text):
        norm = ref.upper().strip()
        tokens.add(norm)
        tail = norm.split("/")[-1]
        if tail:
            tokens.add(tail)
    for m in re.finditer(
        r"(?:circular[_\s#-]*|ref[_\s#-]*|kmrl/[a-z]+/\d{4}/|v)(\d+)",
        text,
        re.IGNORECASE,
    ):
        tokens.add(m.group(1))
    return {t for t in tokens if len(t) >= 2 or t.isdigit()}


def detect_cross_doc_conflicts(analyses: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compare uploaded docs dynamically: if Doc B supersedes an ID present in Doc A, flag conflict."""
    doc_tokens: dict[str, set[str]] = {}
    for item in analyses:
        corpus = " ".join(
            [
                item.get("file_name", ""),
                item.get("circular_id", ""),
                " ".join(item.get("references_found", [])),
            ]
        )
        doc_tokens[item["file_name"]] = _extract_circular_tokens(corpus)

    conflicts: list[dict[str, Any]] = []
    seen: set[tuple[str, str, int | None, str]] = set()

    for item in analyses:
        newer_file = item["file_name"]

        for sig in item.get("supersede_signals", []):
            sig_line = sig.get("line", "")
            sig_refs = " ".join(sig.get("referenced_ids", []))
            target_tokens = _extract_circular_tokens(f"{sig_line} {sig_refs}")
            if not target_tokens:
                continue

            for older in analyses:
                older_file = older["file_name"]
                if older_file == newer_file:
                    continue
                overlap = sorted(target_tokens & doc_tokens.get(older_file, set()))
                if overlap:
                    key = (newer_file, older_file, sig.get("page"), ",".join(overlap))
                    if key in seen:
                        continue
                    seen.add(key)
                    conflicts.append(
                        {
                            "newer_file": newer_file,
                            "older_file": older_file,
                            "page": sig.get("page"),
                            "matched_ids": overlap,
                            "reason": f"Supersede signal detected ({', '.join(overlap)}): {sig_line}",
                        }
                    )

    return conflicts


def _fallback_analysis(ingested_doc: dict[str, Any]) -> dict[str, Any]:
    pages = ingested_doc.get("pages", [])
    full_text = "\n".join(f"[Page {p['page_number']}] {p['text']}" for p in pages)
    refs = extract_circular_refs(full_text)
    supersede_signals = detect_supersedes(pages)

    actions: list[dict[str, Any]] = []
    for p in pages:
        for line in (p.get("text") or "").splitlines():
            if any(k in line.lower() for k in ("every ", "before ", "penalty", "inspection", "checklist")):
                actions.append(
                    {
                        "department": "Electrical Maintenance & Safety",
                        "task": line.strip(),
                        "deadline": "Check circular clause",
                        "page_ref": p["page_number"],
                        "evidence_quote": line.strip()[:140],
                    }
                )

    return {
        "file_name": ingested_doc["file_name"],
        "circular_id": refs[0] if refs else "UNKNOWN",
        "mode": "deterministic_fallback",
        "summary_3_lines": [
            f"Extracted {ingested_doc['total_pages']} page(s) from {ingested_doc['file_name']}.",
            f"Detected {len(supersede_signals)} supersede/amendment signal(s).",
            f"Flagged pages needing human review: {ingested_doc.get('flagged_pages', [])}.",
        ],
        "action_ledger": actions[:6],
        "references_found": refs,
        "supersede_signals": supersede_signals,
        "needs_human_review": bool(ingested_doc.get("doc_needs_human_review")) or bool(supersede_signals),
        "review_reasons": (
            (["supersede_or_amendment_requires_signoff"] if supersede_signals else [])
            + (["low_text_or_scan_page_detected"] if ingested_doc.get("doc_needs_human_review") else [])
        ),
    }


def analyze_document(
    ingested_doc: dict[str, Any],
    model: str = "gemini-2.5-flash",
    api_key: str | None = None,
) -> dict[str, Any]:
    """Run strict JSON analysis via Gemini API if an API key is available; else fallback."""
    base = _fallback_analysis(ingested_doc)
    key = _resolve_api_key(api_key)
    if not key:
        return base

    try:
        from google import genai
        from google.genai import types
    except Exception:
        return base

    pages_payload = [
        {"page": p["page_number"], "flagged": p["needs_human_review"], "text": p["text"]}
        for p in ingested_doc.get("pages", [])
    ]

    schema = {
        "type": "OBJECT",
        "properties": {
            "circular_id": {"type": "STRING"},
            "summary_3_lines": {"type": "ARRAY", "items": {"type": "STRING"}},
            "action_ledger": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "department": {"type": "STRING"},
                        "task": {"type": "STRING"},
                        "deadline": {"type": "STRING"},
                        "page_ref": {"type": "INTEGER"},
                        "evidence_quote": {"type": "STRING"},
                    },
                    "required": ["department", "task", "deadline", "page_ref", "evidence_quote"],
                },
            },
            "needs_human_review": {"type": "BOOLEAN"},
            "review_reasons": {"type": "ARRAY", "items": {"type": "STRING"}},
        },
        "required": ["circular_id", "summary_3_lines", "action_ledger", "needs_human_review", "review_reasons"],
    }

    prompt = (
        "You are an audit-safe document analyst for Kochi Metro Rail Limited (KMRL).\n"
        "Use ONLY the provided page-indexed JSON. Never invent deadlines, fines, or page numbers.\n"
        "If any page is flagged or supersedes an earlier circular, set needs_human_review=true.\n"
        f"Document: {ingested_doc['file_name']}\n"
        f"Pages: {json.dumps(pages_payload, ensure_ascii=False)}"
    )

    try:
        client = genai.Client(api_key=key)
        response = client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=schema,
                temperature=0.1,
            ),
        )
        parsed = json.loads(response.text or "{}")
        if isinstance(parsed, dict):
            if parsed.get("circular_id"):
                base["circular_id"] = str(parsed["circular_id"]).strip()
            if isinstance(parsed.get("summary_3_lines"), list) and parsed["summary_3_lines"]:
                base["summary_3_lines"] = parsed["summary_3_lines"][:3]
            if isinstance(parsed.get("action_ledger"), list):
                base["action_ledger"] = parsed["action_ledger"]
            gemini_reasons = (
                parsed.get("review_reasons")
                if isinstance(parsed.get("review_reasons"), list)
                else []
            )
            base["review_reasons"] = list(dict.fromkeys(base["review_reasons"] + gemini_reasons))
            base["needs_human_review"] = (
                bool(parsed.get("needs_human_review"))
                or bool(ingested_doc.get("doc_needs_human_review"))
                or bool(base["supersede_signals"])
            )
        base["mode"] = f"gemini_strict_json ({model})"
        return base
    except Exception as exc:
        base["llm_error"] = str(exc)
        return base


def answer_grounded_qa(
    question: str,
    ingested_doc: dict[str, Any],
    model: str = "gemini-2.5-flash",
    api_key: str | None = None,
) -> dict[str, Any]:
    """Answer only from page-indexed text; return Not found in document if absent."""
    pages = ingested_doc.get("pages", [])
    q_terms = [w.lower() for w in re.findall(r"[a-zA-Z0-9]{3,}", question)]

    # Deterministic lexical evidence match (works even offline)
    best_page = None
    best_score = -1
    for p in pages:
        txt_l = (p.get("text") or "").lower()
        score = sum(1 for t in q_terms if t in txt_l)
        if score > best_score:
            best_score = score
            best_page = p

    key = _resolve_api_key(api_key)
    if key:
        try:
            from google import genai

            client = genai.Client(api_key=key)
            context = "\n\n".join(
                f"--- PAGE {p['page_number']} ---\n{p['text']}" for p in pages
            )
            prompt = (
                "Answer the question ONLY using the pages below. "
                "Include [Page X] citations and one exact short quote. "
                "If the answer is not explicitly present, reply exactly: Not found in document.\n\n"
                f"Question: {question}\n\n{context}"
            )
            resp = client.models.generate_content(model=model, contents=prompt)
            ans = (resp.text or "").strip()
            return {
                "answer": ans or "Not found in document",
                "matched_page": best_page["page_number"] if best_page else None,
                "mode": "gemini_grounded",
            }
        except Exception:
            pass

    if best_page and best_score > 0:
        snippet = " ".join((best_page.get("text") or "").splitlines()[:3])
        return {
            "answer": f"[Page {best_page['page_number']}] {snippet}",
            "matched_page": best_page["page_number"],
            "mode": "offline_evidence_match",
        }
    return {"answer": "Not found in document", "matched_page": None, "mode": "offline_evidence_match"}