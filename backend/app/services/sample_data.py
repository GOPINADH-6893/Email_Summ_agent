from __future__ import annotations

import io
from email.message import EmailMessage
from typing import Any

import pandas as pd
from docx import Document as DocxDocument
from pptx import Presentation
from sqlalchemy.orm import Session

from app.services.ingestion_service import ingest_bytes


def _make_draft_sales_xlsx() -> bytes:
    """Earlier v1 draft with preliminary numbers (should be superseded by v2 final)."""
    bio = io.BytesIO()
    sales_df = pd.DataFrame(
        [
            {"Period": "2026-09", "Province": "Shanghai", "Product": "CardioMax", "Sales Value (CNY)": 4450000, "Volume (Units)": 19400},
            {"Period": "2026-10", "Province": "Shanghai", "Product": "CardioMax", "Sales Value (CNY)": 4100000, "Volume (Units)": 17900},
        ]
    )
    with pd.ExcelWriter(bio, engine="openpyxl") as writer:
        sales_df.to_excel(writer, sheet_name="China_Monthly_Sales", index=False)
    return bio.getvalue()


def _make_sales_xlsx() -> bytes:
    bio = io.BytesIO()
    sales_df = pd.DataFrame(
        [
            {"Period": "2026-08", "Province": "Shanghai", "Product": "CardioMax", "Sales Value (CNY)": 4200000, "Volume (Units)": 18500},
            {"Period": "2026-08", "Province": "Beijing", "Product": "CardioMax", "Sales Value (CNY)": 3650000, "Volume (Units)": 15800},
            {"Period": "2026-08", "Province": "Guangzhou", "Product": "NeuroCare", "Sales Value (CNY)": 2900000, "Volume (Units)": 12400},
            {"Period": "2026-09", "Province": "Shanghai", "Product": "CardioMax", "Sales Value (CNY)": 4450000, "Volume (Units)": 19400},
            {"Period": "2026-09", "Province": "Beijing", "Product": "CardioMax", "Sales Value (CNY)": 3780000, "Volume (Units)": 16200},
            {"Period": "2026-09", "Province": "Guangzhou", "Product": "NeuroCare", "Sales Value (CNY)": 3020000, "Volume (Units)": 13000},
            {"Period": "2026-10", "Province": "Shanghai", "Product": "CardioMax", "Sales Value (CNY)": 3580000, "Volume (Units)": 16100},
            {"Period": "2026-10", "Province": "Beijing", "Product": "CardioMax", "Sales Value (CNY)": 3290000, "Volume (Units)": 14500},
            {"Period": "2026-10", "Province": "Guangzhou", "Product": "NeuroCare", "Sales Value (CNY)": 2650000, "Volume (Units)": 11800},
        ]
    )
    inv_df = pd.DataFrame(
        [
            {"Period": "2026-09", "Distributor": "Sinopharm East", "Inventory Units": 21000, "Days on Hand (DOH)": 42},
            {"Period": "2026-09", "Distributor": "CR Pharma North", "Inventory Units": 17500, "Days on Hand (DOH)": 39},
            {"Period": "2026-10", "Distributor": "Sinopharm East", "Inventory Units": 34800, "Days on Hand (DOH)": 71},
            {"Period": "2026-10", "Distributor": "CR Pharma North", "Inventory Units": 26400, "Days on Hand (DOH)": 64},
        ]
    )
    with pd.ExcelWriter(bio, engine="openpyxl") as writer:
        sales_df.to_excel(writer, sheet_name="China_Monthly_Sales", index=False)
        inv_df.to_excel(writer, sheet_name="China_Inventory_DOH", index=False)
    return bio.getvalue()


def _make_pptx_deck() -> bytes:
    prs = Presentation()
    slide1 = prs.slides.add_slide(prs.slide_layouts[1])
    slide1.shapes.title.text = "[SYNTHETIC SAMPLE] China Monthly Business Review — Oct 2026"
    slide1.placeholders[1].text = (
        "Region: China (Shanghai, Beijing, Guangzhou)\n"
        "• October 2026 experienced temporary sell-in softness following Golden Week holiday scheduling.\n"
        "• Hospital tender price compression in East China impacted net realized sales value."
    )

    slide2 = prs.slides.add_slide(prs.slide_layouts[1])
    slide2.shapes.title.text = "China Channel Inventory & Market Opportunities"
    slide2.placeholders[1].text = (
        "• Tier-1 distributors (Sinopharm East, CR Pharma North) built buffer stock ahead of Q4 VBP renewals.\n"
        "• Opportunity: Tier-2 county hospital expansion in Guangdong showed +14% HCP adoption."
    )
    notes = slide2.notes_slide.notes_text_frame
    notes.text = "Regional leadership requests alignment on Q4 sell-out acceleration programs."

    bio = io.BytesIO()
    prs.save(bio)
    return bio.getvalue()


def _make_hcp_docx() -> bytes:
    doc = DocxDocument()
    doc.add_heading("[SYNTHETIC SAMPLE] China HCP Engagement & Medical Insights — Oct 2026", level=1)
    doc.add_paragraph(
        "Field medical teams conducted 412 HCP engagements across 38 Tier-3 hospitals in Shanghai, Beijing, and Guangzhou during October 2026."
    )
    doc.add_paragraph(
        "Key HCP Observations: Cardiologists in Shanghai expressed strong preference for CardioMax once-daily dosing, "
        "but flagged hospital formulary review delays extending new patient starts by 3-4 weeks."
    )
    doc.add_paragraph(
        "Regional Feedback: Beijing medical liaisons requested updated real-world outcomes data ahead of the November provincial medical symposium."
    )
    bio = io.BytesIO()
    doc.save(bio)
    return bio.getvalue()


def _make_eml_bytes(
    subject: str,
    sender: str,
    to: str,
    date_str: str,
    msg_id: str,
    body: str,
    in_reply_to: str | None = None,
    references: str | None = None,
    attachment: tuple[str, bytes, str] | None = None,
) -> bytes:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to
    msg["Date"] = date_str
    msg["Message-ID"] = msg_id
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
    if references:
        msg["References"] = references
    msg.set_content(body)
    if attachment:
        fname, data, maintype_subtype = attachment
        maintype, subtype = maintype_subtype.split("/", 1)
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=fname)
    return msg.as_bytes()


def load_china_sample_dataset(db: Session) -> list[dict[str, Any]]:
    """Generate and ingest clearly labeled synthetic China-region POC documents & email threads."""
    draft_xlsx = _make_draft_sales_xlsx()
    sales_xlsx = _make_sales_xlsx()
    pptx_bytes = _make_pptx_deck()
    hcp_docx = _make_hcp_docx()

    csv_hcp = (
        "Period,City,HCP_Tier,Engagements,Formulary_Approval_Rate\n"
        "2026-09,Shanghai,Tier-3,180,0.78\n"
        "2026-10,Shanghai,Tier-3,165,0.71\n"
        "2026-09,Beijing,Tier-3,140,0.82\n"
        "2026-10,Beijing,Tier-3,132,0.80\n"
    ).encode("utf-8")

    email_1_draft = _make_eml_bytes(
        subject="[SYNTHETIC SAMPLE] China October 2026 Performance — Preliminary Draft",
        sender="wei.chen@regional-china.example.com",
        to="apac-leadership@example.com",
        date_str="Mon, 02 Nov 2026 16:00:00 +0800",
        msg_id="<china-oct-001@example.com>",
        body=(
            "Hi Team,\n\n"
            "Sharing the preliminary draft workbook for China October 2026 sales while finance reconciles East China rebates.\n\n"
            "Best,\nWei Chen"
        ),
        attachment=("China_Sales_Inventory_Oct2026_v1_DRAFT.xlsx", draft_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    )

    email_1 = _make_eml_bytes(
        subject="Re: [SYNTHETIC SAMPLE] China October 2026 Performance & Distributor Inventory Concerns",
        sender="wei.chen@regional-china.example.com",
        to="apac-leadership@example.com",
        date_str="Tue, 03 Nov 2026 09:30:00 +0800",
        msg_id="<china-oct-001b@example.com>",
        in_reply_to="<china-oct-001@example.com>",
        references="<china-oct-001@example.com>",
        body=(
            "Hi Team,\n\n"
            "Please ignore the previous draft workbook and use the attached final revised October 2026 China Monthly Sales & Inventory workbook.\n"
            "Two key items to highlight ahead of our upcoming China regional meeting:\n"
            "1. Distributors Sinopharm East and CR Pharma North paused late-October reorders due to elevated Days on Hand (>64 days) after pre-holiday stocking.\n"
            "2. East China hospital tender pricing pressure reduced realized CNY value in Shanghai.\n\n"
            "Best,\nWei Chen (China Commercial Lead)"
        ),
        attachment=("China_Sales_Inventory_Oct2026_v2_FINAL.xlsx", sales_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    )

    email_2 = _make_eml_bytes(
        subject="Re: [SYNTHETIC SAMPLE] China October 2026 Performance & Distributor Inventory Concerns",
        sender="mei.lin@medical-china.example.com",
        to="wei.chen@regional-china.example.com, apac-leadership@example.com",
        date_str="Wed, 04 Nov 2026 14:15:00 +0800",
        msg_id="<china-oct-002@example.com>",
        in_reply_to="<china-oct-001b@example.com>",
        references="<china-oct-001@example.com> <china-oct-001b@example.com>",
        body=(
            "Thanks Wei.\n\n"
            "Adding medical & HCP perspective from our field team: Shanghai hospital formulary reviews slowed new patient starts in October, "
            "though county-level Tier-2 hospitals in Guangdong remain a bright spot with growing HCP adoption.\n"
            "Attached is the China HCP Engagement summary.\n\n"
            "Regards,\nDr. Mei Lin (China Medical Affairs)"
        ),
        attachment=("China_HCP_Insights_Oct2026_SAMPLE.docx", hcp_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    )

    email_3 = _make_eml_bytes(
        subject="[SYNTHETIC SAMPLE] China Q4 VBP Risk & Commercial Action Plan",
        sender="david.zhang@strategy-china.example.com",
        to="apac-leadership@example.com",
        date_str="Fri, 06 Nov 2026 11:00:00 +0800",
        msg_id="<china-oct-003@example.com>",
        body=(
            "Team,\n\n"
            "Sharing the China Monthly Business Review deck for next week's call. "
            "Key risks: VBP price erosion in Q4 and high channel inventory in East China. "
            "Key opportunity: County hospital expansion in South China.\n\n"
            "Best,\nDavid Zhang"
        ),
        attachment=("China_MBR_Oct2026_SAMPLE.pptx", pptx_bytes, "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
    )

    files = [
        ("China_Oct2026_Thread_0_Draft.eml", email_1_draft),
        ("China_Oct2026_Thread_1.eml", email_1),
        ("China_Oct2026_Thread_2_Reply.eml", email_2),
        ("China_Oct2026_VBP_ActionPlan.eml", email_3),
        ("China_HCP_Metrics_Oct2026_SAMPLE.csv", csv_hcp),
    ]

    ingested = []
    from app.db.models import Document

    for fname, raw in files:
        existing_sample = (
            db.query(Document)
            .filter(Document.filename == fname, Document.is_sample.is_(True))
            .first()
        )
        if existing_sample:
            ingested.append(
                {
                    "id": existing_sample.id,
                    "filename": existing_sample.filename,
                    "region": existing_sample.region,
                    "status": existing_sample.status,
                }
            )
            continue
        doc = ingest_bytes(
            db=db,
            content_bytes=raw,
            filename=fname,
            source_type="manual_upload",
            is_sample=True,
            use_llm_classifier=False,
        )
        ingested.append({"id": doc.id, "filename": doc.filename, "region": doc.region, "status": doc.status})
    return ingested
