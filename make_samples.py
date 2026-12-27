from pathlib import Path
import pymupdf

samples_dir = Path("samples")
samples_dir.mkdir(exist_ok=True)


def create_pdf(filename: str, pages: list[str]) -> None:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_text((50, 72), text, fontsize=11)
    out_path = samples_dir / filename
    doc.save(out_path)
    doc.close()
    print(f"Created: {out_path}")


# 1) Old Circular (Ref #42)
circular_v1_pages = [
    (
        "KOCHI METRO RAIL LIMITED (KMRL)\n"
        "Circular Ref: KMRL/OPS/2026/42\n"
        "Date: 10 December 2026\n"
        "Department: Electrical Maintenance\n\n"
        "Subject: Track-Side Inspection Schedule\n\n"
        "1. All depot electrical teams must complete routine track-side\n"
        "insulator inspection once every 14 days.\n"
        "2. Submit signed checklist to the Depot Engineer before 5:00 PM\n"
        "on the 15th of every month.\n"
    ),
    (
        "Page 2 - Compliance & Penalty\n\n"
        "3. Non-compliance with inspection deadlines attracts a departmental\n"
        "review and a penalty of INR 25,000 per delayed section.\n"
        "4. Emergency shutdowns require oral approval from OCC.\n"
    ),
]

# 2) New Circular (Ref #58) - Supersedes Ref #42 + includes 1 low-text scan page
circular_v2_pages = [
    (
        "KOCHI METRO RAIL LIMITED (KMRL)\n"
        "Circular Ref: KMRL/OPS/2026/58\n"
        "Date: 24 December 2026\n"
        "Department: Electrical Maintenance & Safety\n\n"
        "Subject: Revised Track-Side Inspection Schedule\n"
        "NOTE: Issued in supersession of Circular KMRL/OPS/2026/42 dated 10 Dec 2026.\n\n"
        "1. Routine track-side insulator inspection must now be completed\n"
        "once every 7 days due to winter fog conditions.\n"
        "2. Mandatory submission deadline: Every Friday before 4:00 PM.\n"
    ),
    (
        "Signed Copy"  # Intentional low-text page (<40 chars) to trigger human review gate!
    ),
]

create_pdf("circular_42_v1.pdf", circular_v1_pages)
create_pdf("circular_58_v2_supersedes.pdf", circular_v2_pages)