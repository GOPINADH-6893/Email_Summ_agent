from __future__ import annotations

import argparse
import io
import os
import smtplib
import ssl
import time
from email.message import EmailMessage
from pathlib import Path

import pandas as pd
from docx import Document as DocxDocument
from pptx import Presentation

from app.services.export_samples import _make_simple_text_pdf
from app.services.sample_data import _make_draft_sales_xlsx, _make_sales_xlsx


def _make_hcp_engagement_xlsx() -> bytes:
    bio = io.BytesIO()
    df = pd.DataFrame(
        [
            {"Period": "2026-09", "City": "Shanghai", "Specialty": "Cardiology", "HCP_Engagements": 180, "Speaker_Programs": 12, "Formulary_Rate": 0.78},
            {"Period": "2026-10", "City": "Shanghai", "Specialty": "Cardiology", "HCP_Engagements": 165, "Speaker_Programs": 9, "Formulary_Rate": 0.71},
            {"Period": "2026-09", "City": "Beijing", "Specialty": "Neurology", "HCP_Engagements": 140, "Speaker_Programs": 10, "Formulary_Rate": 0.82},
            {"Period": "2026-10", "City": "Beijing", "Specialty": "Neurology", "HCP_Engagements": 132, "Speaker_Programs": 8, "Formulary_Rate": 0.80},
            {"Period": "2026-09", "City": "Guangzhou", "Specialty": "Cardiology", "HCP_Engagements": 110, "Speaker_Programs": 7, "Formulary_Rate": 0.74},
            {"Period": "2026-10", "City": "Guangzhou", "Specialty": "Cardiology", "HCP_Engagements": 126, "Speaker_Programs": 11, "Formulary_Rate": 0.79},
        ]
    )
    with pd.ExcelWriter(bio, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="China_HCP_Activity", index=False)
    return bio.getvalue()


def _make_regional_mbr_pptx() -> bytes:
    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[1])
    s1.shapes.title.text = "China Regional Business Review — October 2026"
    s1.placeholders[1].text = (
        "• Net sales value contracted -15.38% MoM (CNY 11.25M -> 9.52M) following Golden Week scheduling and East China tender compression.\n"
        "• Volume declined -12.76% (48.6k -> 42.4k units) as Tier-1 distributors paused reorders."
    )
    s2 = prs.slides.add_slide(prs.slide_layouts[1])
    s2.shapes.title.text = "Channel Inventory & South China HCP Expansion"
    s2.placeholders[1].text = (
        "• Sinopharm East reached 71 DOH (34.8k units); CR Pharma North reached 64 DOH (26.4k units).\n"
        "• Opportunity: Guangdong Tier-2 county hospitals grew +14.5% in HCP engagements."
    )
    bio = io.BytesIO()
    prs.save(bio)
    return bio.getvalue()


def _make_hcp_medical_docx() -> bytes:
    doc = DocxDocument()
    doc.add_heading("China Medical Affairs — HCP & KOL Field Insights (Oct 2026)", level=1)
    doc.add_paragraph(
        "Field MSLs completed 423 HCP engagements across 38 Tier-3 hospitals and 14 county hospitals in Shanghai, Beijing, and Guangzhou."
    )
    doc.add_paragraph(
        "Shanghai Cardiology Feedback: Hospital P&T committee formulary reviews slowed new patient starts by 3-4 weeks, though clinical preference for CardioMax once-daily dosing remains high."
    )
    doc.add_paragraph(
        "Beijing Neurology Feedback: Key KOLs requested updated 12-month real-world safety outcomes ahead of November's provincial symposium."
    )
    doc.add_paragraph(
        "Guangzhou & Tier-2 Opportunity: County hospital cardiology workshops drove +14.5% MoM engagement growth and improved formulary approval rate from 74% to 79%."
    )
    bio = io.BytesIO()
    doc.save(bio)
    return bio.getvalue()


def _build_msg(
    to_addr: str,
    from_label: str,
    subject: str,
    msg_id: str,
    body: str,
    in_reply_to: str | None = None,
    references: str | None = None,
    attachment: tuple[str, bytes, str] | None = None,
) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = from_label
    msg["To"] = to_addr
    msg["Message-ID"] = msg_id
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
    if references:
        msg["References"] = references
    msg.set_content(body)
    if attachment:
        fname, data, mime = attachment
        maintype, subtype = mime.split("/", 1)
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=fname)
    return msg


def build_16_test_emails(recipient_email: str, sender_email: str) -> list[tuple[str, EmailMessage]]:
    """Build 16 realistic China HCP, Sales, Inventory, and Market Access test emails."""
    draft_xlsx = _make_draft_sales_xlsx()
    final_xlsx = _make_sales_xlsx()
    hcp_xlsx = _make_hcp_engagement_xlsx()
    mbr_pptx = _make_regional_mbr_pptx()
    hcp_docx = _make_hcp_medical_docx()
    vbp_pdf = _make_simple_text_pdf(
        [
            "China Market Access & Q4 VBP Tender Briefing (Oct 2026)",
            "Region: China (East China / Shanghai, North / Beijing, South / Guangzhou)",
            "1. VBP Renewal Risk: East China provincial tender pricing compressed realized net ASP by ~6%.",
            "2. Formulary Delays: Shanghai Tier-3 P&T meetings shifted from Oct to mid-Nov.",
            "3. County Hospital Upside: Guangdong county-level reimbursement expansion unlocked 14 new sites.",
        ]
    )
    kol_pdf = _make_simple_text_pdf(
        [
            "China KOL Advisory Board Summary — CardioMax & NeuroCare (Oct 2026)",
            "Attendees: 18 Senior Cardiologists & Neurologists across Shanghai and Beijing.",
            "Key Takeaway 1: High satisfaction with CardioMax adherence vs twice-daily competitors.",
            "Key Takeaway 2: Doctors requested patient titration starter kits for outpatient clinics.",
        ]
    )

    specs = [
        ("01_china_sales_draft.eml", "Wei Chen <" + sender_email + ">", "[China Commercial] Oct 2026 Sales Workbook - Preliminary Draft", "<live-china-01@test.local>", None, None,
         "Hi Team,\n\nSharing the preliminary draft of October 2026 China sales while East China rebates are still being finalized.\n\nBest,\nWei Chen",
         ("China_Sales_Inventory_Oct2026_v1_DRAFT.xlsx", draft_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
        ("02_china_sales_final.eml", "Wei Chen <" + sender_email + ">", "Re: [China Commercial] Oct 2026 Sales Workbook - Final Revised Numbers", "<live-china-02@test.local>", "<live-china-01@test.local>", "<live-china-01@test.local>",
         "Team,\n\nPlease ignore the previous draft workbook and use the attached final revised October 2026 China Sales & Inventory workbook.\nKey update: Final CNY sales value closed at 9.52M (-15.38% MoM) due to East China tender pressure and distributor reorder pauses.\n\nBest,\nWei Chen",
         ("China_Sales_Inventory_Oct2026_v2_FINAL.xlsx", final_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
        ("03_china_inventory_alert.eml", "Supply Chain China <" + sender_email + ">", "[China Supply Chain] Distributor Inventory Alert - Sinopharm East & CR Pharma", "<live-china-03@test.local>", "<live-china-02@test.local>", "<live-china-01@test.local> <live-china-02@test.local>",
         "Adding channel inventory context: Sinopharm East ended October at 71 Days on Hand (34,800 units) and CR Pharma North at 64 DOH (26,400 units). Both paused late-October reorders after pre-holiday buffer stocking.",
         None),
        ("04_china_hcp_msl_report.eml", "Dr. Mei Lin <" + sender_email + ">", "[China Medical] October 2026 HCP Engagement & Field Insights", "<live-china-04@test.local>", None, None,
         "Hi All,\n\nAttached is our October 2026 China Medical Affairs HCP Insights report and tracking sheet.\nHighlights:\n- 423 total HCP engagements across Shanghai, Beijing, and Guangzhou.\n- Shanghai P&T formulary delays slowed new starts by 3-4 weeks.\n- Guangdong county Tier-2 hospitals grew +14.5% MoM.\n\nRegards,\nDr. Mei Lin",
         ("China_HCP_Insights_Oct2026.docx", hcp_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
        ("05_china_hcp_tracker_xlsx.eml", "Dr. Mei Lin <" + sender_email + ">", "Re: [China Medical] October 2026 HCP Engagement & Field Insights - Data Sheet", "<live-china-05@test.local>", "<live-china-04@test.local>", "<live-china-04@test.local>",
         "Attaching the city-by-city HCP engagement & formulary approval tracker workbook for China (Aug-Oct 2026).",
         ("China_HCP_Activity_Oct2026.xlsx", hcp_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
        ("06_china_kol_adboard.eml", "Medical Education <" + sender_email + ">", "[China HCP] CardioMax & NeuroCare KOL Advisory Board Notes", "<live-china-06@test.local>", None, None,
         "Sharing the summary PDF from our October KOL Advisory Board in Shanghai and Beijing. Cardiologists highlighted strong once-daily adherence and asked for titration starter kits.",
         ("China_KOL_AdBoard_Oct2026.pdf", kol_pdf, "application/pdf")),
        ("07_china_shanghai_hcp_feedback.eml", "Shanghai Field Lead <" + sender_email + ">", "[China Regional Feedback] Shanghai Tier-3 Hospital Formulary Bottlenecks", "<live-china-07@test.local>", None, None,
         "Team, field reps in Shanghai report that 6 major Tier-3 hospitals postponed formulary review committees until mid-November, directly delaying new CardioMax patient starts despite strong physician intent.",
         None),
        ("08_china_beijing_hcp_feedback.eml", "Beijing MSL <" + sender_email + ">", "[China Regional Feedback] Beijing Neurology KOL Data Request", "<live-china-08@test.local>", None, None,
         "Ahead of the November Beijing neurology symposium, department heads requested 12-month real-world safety slides for NeuroCare to support hospital listing renewals.",
         None),
        ("09_china_guangdong_opportunity.eml", "South China Lead <" + sender_email + ">", "[China Opportunities] Guangdong Tier-2 County Hospital Acceleration", "<live-china-09@test.local>", None, None,
         "Bright spot in South China: Guangdong county-level hospital HCP engagements rose from 110 to 126 (+14.5%) in October, with speaker programs up from 7 to 11. Recommend replicating this playbook in Jiangsu.",
         None),
        ("10_china_mbr_presentation.eml", "David Zhang <" + sender_email + ">", "[China Strategy] October 2026 Monthly Business Review Deck", "<live-china-10@test.local>", None, None,
         "Hi Leadership,\n\nAttached is the consolidated China Monthly Business Review deck for our upcoming regional call.\n\nBest,\nDavid Zhang",
         ("China_MBR_Oct2026.pptx", mbr_pptx, "application/vnd.openxmlformats-officedocument.presentationml.presentation")),
        ("11_china_vbp_market_access.eml", "Lin Zhao <" + sender_email + ">", "[China Market Access] Q4 VBP Tender & Pricing Risk Assessment", "<live-china-11@test.local>", None, None,
         "Attached is the Q4 Volume-Based Procurement (VBP) tender briefing PDF. East China tender price compression reduced net realized ASP by ~6% in October.",
         ("China_VBP_Market_Access_Oct2026.pdf", vbp_pdf, "application/pdf")),
        ("12_china_golden_week_impact.eml", "Commercial Ops <" + sender_email + ">", "[China Commercial] Golden Week Sell-In Seasonality Note", "<live-china-12@test.local>", None, None,
         "Note for historical trend context: Early October Golden Week holiday reduced hospital ordering days by 5 business days compared to September, amplifying the MoM sell-in dip.",
         None),
        ("13_china_sellout_action_plan.eml", "Wei Chen <" + sender_email + ">", "[China Action Plan] Q4 Distributor Destocking & Pull-Through Plan", "<live-china-13@test.local>", "<live-china-03@test.local>", "<live-china-03@test.local>",
         "To normalize Sinopharm East (71 DOH) and CR Pharma North (64 DOH) inventory back to 40-45 DOH by December, we propose targeted hospital pull-through promos and pausing November sell-in incentives.",
         None),
        ("14_china_competitor_update.eml", "Market Intel <" + sender_email + ">", "[China Market Updates] Competitor Pricing Move in East China", "<live-china-14@test.local>", None, None,
         "Competitor X lowered hospital tender bids by 8% in Zhejiang and Shanghai ahead of Q4 VBP rounds, increasing price pressure on CardioMax.",
         None),
        ("15_china_compliance_note.eml", "China Compliance <" + sender_email + ">", "[China Risks] Q4 HCP Speaker Program Compliance Guidelines", "<live-china-15@test.local>", None, None,
         "Reminder for South China expansion: all new Tier-2 county hospital speaker programs must be pre-approved 14 days in advance under updated local compliance rules.",
         None),
        ("16_china_pre_meeting_agenda.eml", "APAC Chief of Staff <" + sender_email + ">", "[China Meeting Prep] Key Questions for Regional Leadership Call", "<live-china-16@test.local>", None, None,
         "Ahead of our China meeting, leadership wants answers on: (1) How fast Sinopharm East DOH will normalize below 45 days, (2) East China VBP margin defense, and (3) Timeline for unblocking Shanghai formulary reviews.",
         None),
    ]

    return [
        (fname, _build_msg(recipient_email, from_lbl, subj, mid, body, irt, refs, att))
        for fname, from_lbl, subj, mid, irt, refs, body, att in specs
    ]


def export_16_pack(target_dir: Path, recipient_email: str) -> list[Path]:
    target_dir.mkdir(parents=True, exist_ok=True)
    msgs = build_16_test_emails(recipient_email=recipient_email, sender_email=recipient_email)
    out_paths: list[Path] = []
    for fname, msg in msgs:
        p = target_dir / fname
        p.write_bytes(msg.as_bytes())
        out_paths.append(p)
    return out_paths


def send_via_gmail_smtp(email_addr: str, app_password: str, delay_sec: float = 0.8) -> int:
    msgs = build_16_test_emails(recipient_email=email_addr, sender_email=email_addr)
    context = ssl.create_default_context()
    sent = 0
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=context) as server:
        server.login(email_addr, app_password.replace(" ", ""))
        for fname, msg in msgs:
            server.send_message(msg)
            sent += 1
            print(f"[{sent}/{len(msgs)}] Sent {fname}: {msg['Subject']}")
            time.sleep(delay_sec)
    return sent


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Export or SMTP-seed 16 China HCP & Business test emails into Gmail.")
    parser.add_argument("--email", default="bunnyyaga1999@gmail.com")
    parser.add_argument("--send", action="store_true", help="Actually send via smtp.gmail.com (requires --app-password or GMAIL_APP_PASSWORD env)")
    parser.add_argument("--app-password", default=os.getenv("GMAIL_APP_PASSWORD", ""))
    args = parser.parse_args()

    out_dir = Path(__file__).resolve().parents[3] / "sample_data" / "china_poc" / "live_test_pack_16"
    paths = export_16_pack(out_dir, args.email)
    print(f"Exported {len(paths)} .eml files to {out_dir}")

    if args.send:
        if not args.app_password:
            raise SystemExit("Provide --app-password or set GMAIL_APP_PASSWORD to send via Gmail SMTP.")
        count = send_via_gmail_smtp(args.email, args.app_password)
        print(f"Successfully sent {count} emails to {args.email}.")
