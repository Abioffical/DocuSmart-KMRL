from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from analyzer import analyze_document, answer_grounded_qa, detect_cross_doc_conflicts
from ingest import extract_pages_with_gate

st.set_page_config(
    page_title="DocuSmart — KMRL Audit Console",
    layout="wide",
)


def _get_gemini_api_key() -> str:
    try:
        secret_key = st.secrets.get("GEMINI_API_KEY", "")
        if secret_key:
            return str(secret_key).strip()
    except Exception:
        pass
    return ""


st.title("DocuSmart — KMRL Circular Intelligence & Audit Console")
st.caption("Human-in-the-loop ingestion, scan-gate checks, supersede conflict alerts, and cited Q&A.")

# --- Sidebar: Upload, Preload Samples, Filters ---
with st.sidebar:
    st.header("1. Circular Intake")
    uploaded_files = st.file_uploader(
        "Upload KMRL Circular PDFs",
        type=["pdf"],
        accept_multiple_files=True,
    )

    sample_dir = Path("samples")
    available_samples = sorted(sample_dir.glob("*.pdf")) if sample_dir.exists() else []
    use_samples = st.checkbox(
        "Include built-in samples/ PDFs",
        value=len(uploaded_files or []) == 0 and len(available_samples) > 0,
    )

    min_chars = st.slider("Scan-Gate min chars/page", min_value=10, max_value=150, value=40, step=5)
    model_name = st.text_input("Gemini model", value="gemini-3.5-flash-lite")

    st.divider()
    st.header("2. Audit Filters")
    only_review = st.checkbox("Needs Human Review only", value=False)
    only_conflicts = st.checkbox("Has Supersede Conflict only", value=False)


@st.cache_data(show_spinner=False)
def _run_pipeline_from_bytes(
    items: list[tuple[str, bytes]],
    threshold: int,
    model: str,
    api_key: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    ingested_list: list[dict[str, Any]] = []
    analyses: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        for name, raw_bytes in items:
            safe_name = Path(name).name or "circular.pdf"
            pdf_path = tmp_path / safe_name
            pdf_path.write_bytes(raw_bytes)
            ingested = extract_pages_with_gate(pdf_path, min_chars_per_page=threshold)
            ingested["file_name"] = name
            analysis = analyze_document(ingested, model=model, api_key=api_key or None)
            ingested_list.append(ingested)
            analyses.append(analysis)

    conflicts = detect_cross_doc_conflicts(analyses)
    return ingested_list, analyses, conflicts


payload_items: list[tuple[str, bytes]] = []
seen_names: set[str] = set()

if use_samples:
    for p in available_samples:
        if p.name not in seen_names:
            payload_items.append((p.name, p.read_bytes()))
            seen_names.add(p.name)

for uf in uploaded_files or []:
    if uf.name in seen_names:
        payload_items.append((f"upload_{uf.name}", uf.getvalue()))
    else:
        payload_items.append((uf.name, uf.getvalue()))
        seen_names.add(uf.name)

if not payload_items:
    st.info("Upload at least one PDF circular in the sidebar, or enable **Include built-in samples/ PDFs**.")
    st.stop()

api_key = _get_gemini_api_key()

with st.spinner("Running Scan-Gate ingestion and hybrid conflict analysis..."):
    try:
        ingested_docs, analyses, conflicts = _run_pipeline_from_bytes(
            payload_items,
            min_chars,
            model_name,
            api_key,
        )
    except ValueError as exc:
        st.error(f"PDF ingestion blocked: {exc}")
        st.stop()

conflict_files = {c["newer_file"] for c in conflicts} | {c["older_file"] for c in conflicts}

# --- Top Risk & Conflict Banners ---
if conflicts:
    for c in conflicts:
        st.error(
            f"CONFLICT DETECTED: **{c['newer_file']}** (Page {c['page']}) supersedes "
            f"**{c['older_file']}** — {c['reason']}"
        )

flagged_docs = [a["file_name"] for a in analyses if a.get("needs_human_review")]
if flagged_docs:
    st.warning(f"HUMAN-IN-THE-LOOP GATE: Supervisor review required for {', '.join(flagged_docs)}.")

# --- Filter Documents ---
doc_map = {a["file_name"]: (d, a) for d, a in zip(ingested_docs, analyses)}
filtered_names: list[str] = []
for name, (_, analysis) in doc_map.items():
    if only_review and not analysis.get("needs_human_review"):
        continue
    if only_conflicts and name not in conflict_files:
        continue
    filtered_names.append(name)

if not filtered_names:
    st.info("No circulars match the active sidebar filters.")
    st.stop()

# --- Two-Pane Workspace ---
left_col, right_col = st.columns([1, 2.2], gap="large")

with left_col:
    st.subheader("Circular Queue")
    selected_name = st.radio(
        "Select circular to inspect",
        options=filtered_names,
        format_func=lambda n: (
            f"{'⚠️ ' if doc_map[n][1].get('needs_human_review') else '✅ '}"
            f"{'⚔️ ' if n in conflict_files else ''}{n}"
        ),
    )

selected_ingested, selected_analysis = doc_map[selected_name]

with right_col:
    st.subheader(selected_name)
    circular_id = selected_analysis.get("circular_id", "UNKNOWN")
    engine_mode = selected_analysis.get("mode", "fallback").split(" ")[0]

    m1, m2, m3, m4 = st.columns(4)
    m1.caption("Circular ID")
    m1.markdown(f"<div style='font-weight:700; word-break:break-word;'>{circular_id}</div>", unsafe_allow_html=True)
    m2.metric("Total Pages", selected_ingested.get("total_pages", 0))
    m3.metric("Flagged Pages", len(selected_ingested.get("flagged_pages", [])))
    m4.caption("Engine Mode")
    m4.markdown(f"<div style='font-weight:700; word-break:break-word;'>{engine_mode}</div>", unsafe_allow_html=True)

    if selected_analysis.get("llm_error"):
        st.caption(f"Fallback active (Gemini note): {selected_analysis['llm_error'][:160]}")

    st.markdown("**Summary**")
    for line in selected_analysis.get("summary_3_lines", []):
        st.write(f"- {line}")

    if selected_analysis.get("review_reasons"):
        st.caption("Review reasons: " + ", ".join(selected_analysis["review_reasons"]))

    # Action Ledger
    st.markdown("**Action Ledger**")
    ledger = selected_analysis.get("action_ledger", [])
    if ledger:
        st.dataframe(pd.DataFrame(ledger), use_container_width=True, hide_index=True)
    else:
        st.caption("No action clauses extracted.")

    # Page-Indexed Evidence Viewer
    with st.expander(
        "Page-Indexed Evidence & Scan-Gate Log",
        expanded=bool(selected_ingested.get("flagged_pages")),
    ):
        for page in selected_ingested.get("pages", []):
            badge = "FLAGGED FOR REVIEW" if page["needs_human_review"] else "OK"
            st.markdown(
                f"**Page {page['page_number']}** — `{badge}` ({page['char_count']} chars)"
                + (f" — *{', '.join(page['review_reasons'])}*" if page["review_reasons"] else "")
            )
            st.code(page["text"] or "[EMPTY TEXT]", language="text")

    # Grounded Q&A
    st.markdown("**Grounded Q&A (Page-Cited)**")
    question = st.text_input(
        "Ask a compliance question about this circular",
        placeholder="What is the inspection frequency and penalty?",
    )
    if st.button("Ask Circular") and question.strip():
        qa_result = answer_grounded_qa(
            question.strip(),
            selected_ingested,
            model=model_name,
            api_key=api_key or None,
        )
        st.write(qa_result["answer"])
        st.caption(f"Matched page: {qa_result.get('matched_page')} | Mode: {qa_result.get('mode')}")

    # Export Controls
    st.divider()
    exp1, exp2 = st.columns(2)
    audit_bundle = {
        "document": selected_analysis,
        "ingestion": {
            "flagged_pages": selected_ingested.get("flagged_pages", []),
            "doc_needs_human_review": selected_ingested.get("doc_needs_human_review", False),
        },
        "conflicts": [
            c for c in conflicts if c["newer_file"] == selected_name or c["older_file"] == selected_name
        ],
    }
    exp1.download_button(
        "Download Audit JSON",
        data=json.dumps(audit_bundle, indent=2, ensure_ascii=False),
        file_name=f"{Path(selected_name).stem}_audit.json",
        mime="application/json",
    )
    if ledger:
        exp2.download_button(
            "Download Action Ledger CSV",
            data=pd.DataFrame(ledger).to_csv(index=False),
            file_name=f"{Path(selected_name).stem}_actions.csv",
            mime="text/csv",
        )