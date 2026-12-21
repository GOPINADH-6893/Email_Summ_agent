from __future__ import annotations

from email.message import EmailMessage
from pathlib import Path

from app.services.sample_data import (
    _make_draft_sales_xlsx,
    _make_eml_bytes,
    _make_hcp_docx,
    _make_pptx_deck,
    _make_sales_xlsx,
)


def _make_simple_text_pdf(lines: list[str]) -> bytes:
    """Generate a valid single-page text PDF using pure Python (readable by pdfplumber)."""
    escaped_ops = ["BT", "/F1 11 Tf", "50 760 Td", "16 TL"]
    for idx, line in enumerate(lines):
        safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        if idx == 0:
            escaped_ops.append(f"({safe}) Tj")
        else:
            escaped_ops.append(f"T* ({safe}) Tj")
    escaped_ops.append("ET")
    stream_bytes = "\n".join(escaped_ops).encode("latin-1", errors="replace")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        f"4 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
        + stream_bytes
        + b"\nendstream\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj)

    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(pdf)


def export_sample_pack(target_dir: Path) -> list[Path]:
    """Write ready-to-send sample emails (.eml) and standalone attachments into target_dir."""
    target_dir.mkdir(parents=True, exist_ok=True)
    att_dir = target_dir / "attachments_to_email_yourself"
    att_dir.mkdir(parents=True, exist_ok=True)

    draft_xlsx = _make_draft_sales_xlsx()
    final_xlsx = _make_sales_xlsx()
    pptx_bytes = _make_pptx_deck()
    docx_bytes = _make_hcp_docx()
    pdf_bytes = _make_simple_text_pdf(
        [
            "[SYNTHETIC SAMPLE] China Regional Field Medical & Market Access PDF Report",
            "Region: China (Shanghai, Beijing, Guangzhou) | Period: 2026-10",
            "1. Key Opinion Leader (KOL) Feedback: 24 Tier-3 hospital chiefs reviewed CardioMax.",
            "2. Hospital Formulary Risk: East China tender cycles delayed new approvals by 3 weeks.",
            "3. Opportunity: Guangdong county-level hospital expansion drove +14% HCP reach.",
            "4. Channel Note: Sinopharm East buffer stock rose ahead of Q4 VBP bid submission.",
        ]
    )
    csv_bytes = (
        "Period,City,HCP_Tier,Engagements,Formulary_Approval_Rate\n"
        "2026-09,Shanghai,Tier-3,180,0.78\n"
        "2026-10,Shanghai,Tier-3,165,0.71\n"
        "2026-09,Beijing,Tier-3,140,0.82\n"
        "2026-10,Beijing,Tier-3,132,0.80\n"
    ).encode("utf-8")

    # Save standalone attachments so user can attach & email them to their Gmail inbox
    standalone_files = {
        "China_Sales_Inventory_Oct2026_v1_DRAFT.xlsx": draft_xlsx,
        "China_Sales_Inventory_Oct2026_v2_FINAL.xlsx": final_xlsx,
        "China_MBR_Oct2026_SAMPLE.pptx": pptx_bytes,
        "China_HCP_Insights_Oct2026_SAMPLE.docx": docx_bytes,
        "China_Market_Access_Oct2026_SAMPLE.pdf": pdf_bytes,
        "China_HCP_Metrics_Oct2026_SAMPLE.csv": csv_bytes,
    }
    written: list[Path] = []
    for name, data in standalone_files.items():
        p = att_dir / name
        p.write_bytes(data)
        written.append(p)

    # Save full .eml threads
    emails = {
        "01_China_Oct2026_Draft_Email.eml": _make_eml_bytes(
            subject="[SYNTHETIC SAMPLE] China October 2026 Performance - Preliminary Draft",
            sender="wei.chen@regional-china.example.com",
            to="apac-leadership@example.com",
            date_str="Mon, 02 Nov 2026 16:00:00 +0800",
            msg_id="<china-oct-001@example.com>",
            body="Sharing the preliminary draft workbook for China October 2026 sales.",
            attachment=("China_Sales_Inventory_Oct2026_v1_DRAFT.xlsx", draft_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ),
        "02_China_Oct2026_Final_Revised_Email.eml": _make_eml_bytes(
            subject="Re: [SYNTHETIC SAMPLE] China October 2026 Performance & Inventory Concerns",
            sender="wei.chen@regional-china.example.com",
            to="apac-leadership@example.com",
            date_str="Tue, 03 Nov 2026 09:30:00 +0800",
            msg_id="<china-oct-001b@example.com>",
            in_reply_to="<china-oct-001@example.com>",
            references="<china-oct-001@example.com>",
            body=(
                "Please ignore the previous draft workbook and use the attached final revised numbers.\n"
                "Sinopharm East and CR Pharma North paused late-October reorders due to >64 DOH.\n"
                "East China hospital tender pricing pressure also reduced realized CNY value."
            ),
            attachment=("China_Sales_Inventory_Oct2026_v2_FINAL.xlsx", final_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ),
        "03_China_HCP_Thread_Reply.eml": _make_eml_bytes(
            subject="Re: [SYNTHETIC SAMPLE] China October 2026 Performance & Inventory Concerns",
            sender="mei.lin@medical-china.example.com",
            to="wei.chen@regional-china.example.com, apac-leadership@example.com",
            date_str="Wed, 04 Nov 2026 14:15:00 +0800",
            msg_id="<china-oct-002@example.com>",
            in_reply_to="<china-oct-001b@example.com>",
            references="<china-oct-001@example.com> <china-oct-001b@example.com>",
            body="Adding China HCP perspective: Shanghai formulary reviews slowed new starts, while Guangdong Tier-2 hospitals grew +14%.",
            attachment=("China_HCP_Insights_Oct2026_SAMPLE.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        ),
        "04_China_MBR_Deck_Email.eml": _make_eml_bytes(
            subject="[SYNTHETIC SAMPLE] China Q4 VBP Risk & Commercial Action Plan",
            sender="david.zhang@strategy-china.example.com",
            to="apac-leadership@example.com",
            date_str="Fri, 06 Nov 2026 11:00:00 +0800",
            msg_id="<china-oct-003@example.com>",
            body="Sharing the China Monthly Business Review deck covering Q4 VBP risks and South China county expansion.",
            attachment=("China_MBR_Oct2026_SAMPLE.pptx", pptx_bytes, "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
        ),
        "05_China_Market_Access_PDF_Email.eml": _make_eml_bytes(
            subject="[SYNTHETIC SAMPLE] China Market Access & KOL Report - Oct 2026",
            sender="lin.zhao@marketaccess-china.example.com",
            to="apac-leadership@example.com",
            date_str="Sat, 07 Nov 2026 10:00:00 +0800",
            msg_id="<china-oct-004@example.com>",
            body="Attached is the October 2026 China Market Access & KOL PDF report ahead of next week's leadership review.",
            attachment=("China_Market_Access_Oct2026_SAMPLE.pdf", pdf_bytes, "application/pdf"),
        ),
    }
    for name, data in emails.items():
        p = target_dir / name
        p.write_bytes(data)
        written.append(p)

    return written


if __name__ == "__main__":
    out = Path(__file__).resolve().parents[3] / "sample_data" / "china_poc"
    files = export_sample_pack(out)
    print(f"Exported {len(files)} sample files to {out}")
