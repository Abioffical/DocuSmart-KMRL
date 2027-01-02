# DocuSmart-KMRL

Deterministic, human-in-the-loop circular intelligence and audit console for KMRL operational PDFs.

## Architecture
- **Ingestion (`ingest.py`)**: Extracts page-level text via PyMuPDF and applies a Scan-Gate (`<40` chars/page default) to flag low-density or scanned pages for supervisor review.
- **Hybrid Audit Engine (`analyzer.py`)**: Combines zero-latency regex supersede detection and dynamic cross-document conflict matching with Gemini 2.5 Flash strict-JSON analysis, falling back deterministically if API keys, quotas, or networks are unavailable.
- **Audit UI (`app.py`)**: Two-pane Streamlit dashboard with conflict and HITL banners, Action Ledger, page-indexed evidence viewer, cited Q&A, and JSON/CSV audit export.

## Quickstart
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python make_samples.py
streamlit run app.py --server.headless true
## Live Demo
- Streamlit App: https://docusmart-kmrl-aqkawhsfg9quqwnao3694t.streamlit.app
